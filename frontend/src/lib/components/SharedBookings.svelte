<script lang="ts">
  import { onMount, tick } from "svelte";
  import { act, actGet, ignoreFailure } from "$lib/act";
  import type { Person, Segment, SharedOnPhone, Trip } from "$lib/api-types";
  import { refreshState } from "$lib/app.svelte";
  import { bodyOf, type Confirming, confirming, fingerprint, handDraft, missingIn, readings, suggestedDraft } from "$lib/booking-draft";
  import KindTile from "$lib/components/KindTile.svelte";
  import SharedBooking from "$lib/components/SharedBooking.svelte";
  import SharedMail from "$lib/components/SharedMail.svelte";
  import { Button } from "$lib/components/ui/button";
  import { DiscardDialog } from "$lib/components/ui/discard-dialog";
  import { apiCall } from "$lib/contract";
  import { draftGuard } from "$lib/drafts.svelte";
  import { viewport } from "$lib/phone.svelte";
  import { holdOn, whenLeft } from "$lib/sharing";
  import { cardFacts, dayLabel, headline } from "$lib/trips";
  import { toast } from "svelte-sonner";

  type Props = { found: SharedOnPhone; bookings: number; onagain: () => void; ondecided?: (all: boolean) => void };
  let { found, bookings, onagain, ondecided }: Props = $props();

  const IN_PARTS = "It’s a long email, so check that nothing is left out or listed twice.";
  // svelte-ignore state_referenced_locally
  const { suggestions, says, left_out: leftOut, try_again: mayRetry, segments: touched, item_id: item, in_parts: inParts, matches, email } = found;
  const NO_GUESS = "";
  const hold = holdOn(item, suggestions.length);
  const lost = leftOut === 1 ? "One booking in this email couldn’t be read." : leftOut ? `${leftOut} bookings in this email couldn’t be read.` : "";
  const said = [says, lost].filter(Boolean).join(" ");
  const some = (n: number) => (n === 1 ? "1 booking" : `${n} bookings`);
  const inTrips = (n: number, only = false) => !bookings ? `This email is about ${n === 1 ? "a booking" : some(n)} you already have` : n === 1 ? `${only ? "This email’s booking" : "1 booking from this email"} is now in your trips` : `${some(n)} from this email are now in your trips`;

  const held = readings(suggestions);
  const read = held.length;
  let cards = $state<Confirming[]>(held.map(({ main, other }) => confirming(suggestedDraft(NO_GUESS, main.s, main.pick), other && suggestedDraft(NO_GUESS, other.s, other.pick))));
  let people: Promise<Person[]> | null = null;
  let trips = $state<Trip[] | null>(null);
  let saving = $state(false);
  let waits = $state(item !== null && !read);
  const unread = !read && !!said;
  const unsettled = !read && !said && item !== null;
  const asks = unsettled ? matches > 0 : null;
  const nothing = !read && !said && item === null && !touched.length;
  let emailOpen = $state(unread || unsettled || nothing);
  let list = $state<HTMLElement | null>(null);
  let footer = $state<HTMLElement | null>(null);

  onMount(() => {
    void everyone().catch(ignoreFailure);
    if (touched.length) void act(async () => { trips = (await apiCall<"GET /api/trips">("/api/trips")).trips; });
  });

  const already = $derived((trips ?? []).flatMap((trip) => trip.segments.filter((s) => touched.includes(s.id)).map((s) => ({ s, trip }))));
  const open = $derived(cards.filter((c) => c.state === "open"));
  const lacks = (c: Confirming) => Object.keys(missingIn(c.draft)).length > 0;
  const ready = $derived(open.filter((c) => !lacks(c) && !c.same));
  const added = $derived(cards.filter((c) => c.state === "added"));
  $effect(() => ondecided?.(!open.length && !saving && !waits));
  const bulk = $derived(ready.length > 1 && !open.some((c) => c.editing));
  const warning = [read ? said : "", inParts && read ? IN_PARTS : ""].filter(Boolean).join(" ");
  const changed = (c: Confirming) => fingerprint(c.draft) !== c.draft.base || (!!c.draft.other && fingerprint(c.draft.other) !== c.draft.other.base);

  const heading = $derived.by(() => {
    if (!cards.length) return "";
    if (!open.length && read && matches) return `${added.length ? "What you added is in your trips. Another" : "Another"} booking in this email fits more than one you already have. Choose which one in Review.`;
    if (!open.length) return added.length ? "All done. What you added is in your trips." : read ? "All done. You skipped everything in this email." : "";
    if (!read) return "";
    const what = touched.length ? `${inTrips(touched.length)}, and Waypoint found ${read} more` : `Waypoint found ${some(read)}`;
    if (open.some((c) => c.draft.suggested && lacks(c))) return read === 1 ? `${what}, but not every detail. Fill in what’s missing, then add it.` : `${what}, but not every detail. Check them against the email and fill in what’s missing.`;
    return read === 1 ? `${what}. Check it against the email, then add it.` : `${what}. Check them against the email, then add them.`;
  });

  const letGo = () => cards.forEach((c) => { c.draft.base = fingerprint(c.draft); if (c.draft.other) c.draft.other.base = fingerprint(c.draft.other); });
  const guard = draftGuard({ dirty: () => open.some(changed), saving: () => saving, discard: letGo });

  const picksOf = (c: Confirming): number[] => [c.draft.pick, c.draft.other?.pick ?? 0].filter(Boolean);

  async function takeOff(leaving = false) {
    const undecided = cards.some((c) => picksOf(c).length && (c.state === "open" || (c.state === "skipped" && !leaving)));
    const made = cards.flatMap((c) => c.segmentId ?? []);
    if (undecided) await hold.drop(cards.filter((c) => c.state === "added" || (c.state === "skipped" && leaving)).flatMap(picksOf), made);
    else await hold.finish(made);
    waits &&= hold.id() !== null;
    await refreshState();
  }

  const leaveSkips = whenLeft(async () => {
    if (hold.id() === null || !cards.some((c) => c.state === "skipped")) return;
    await act(() => takeOff(true), { onError: (m) => toast.error(`Couldn’t take what you skipped off Review: ${m}`) });
  });
  $effect(() => leaveSkips);

  function everyone(): Promise<Person[]> {
    const asked = people ?? apiCall<"GET /api/people">("/api/people").then((reply) => reply.people);
    people = asked;
    asked.catch(() => { if (people === asked) people = null; });
    return asked;
  }

  async function add(card: Confirming, how: "ask" | "join" | "apart"): Promise<void> {
    card.error = "";
    const asked = hold.id();
    const saved = await actGet(async () => {
      const body = bodyOf(card.draft, await everyone());
      if (typeof body === "string") throw new Error(body);
      if (how === "ask" && asked !== null) {
        card.same = (await apiCall<"POST /api/review/{id}/same">(`/api/review/${asked}/same`, { method: "POST", body })).booking;
        if (card.same) return null;
      }
      if (how === "join" && asked !== null && card.same) return { id: (await apiCall<"POST /api/review/{id}/attach">(`/api/review/${asked}/attach`, { method: "POST", body })).segment_id, trip_id: card.same.trip_id };
      return await apiCall<"POST /api/segments">("/api/segments", { method: "POST", body });
    }, { busy: (on) => { card.busy = on; saving = on; }, onError: (m) => { card.error = m; card.same = null; } });
    if (!saved) return;
    Object.assign(card, { state: "added", editing: false, joined: how === "join", segmentId: saved.id, tripId: saved.trip_id, same: null });
    await act(() => takeOff(), { busy: (on) => (saving = on), onError: (m) => toast.error(`Added, but couldn’t take it off Review: ${m}`) });
  }

  async function addAll() {
    for (const card of ready) await add(card, "ask");
    await tick();
    if (!open.length) footer?.querySelector<HTMLElement>("a, button")?.focus();
  }

  function skip(card: Confirming) {
    if (!card.draft.suggested) { cards = cards.filter((c) => c !== card); return; }
    Object.assign(card, { state: "skipped", editing: false });
  }

  const undo = (card: Confirming) => Object.assign(card, { state: "open" });

  function swap(card: Confirming) {
    const { other, ...draft } = card.draft;
    if (other) card.draft = { ...other, other: draft };
  }

  async function byHand() {
    const last = cards.at(-1)?.draft;
    const made = confirming({ ...handDraft(NO_GUESS), ...(last && { kind: last.kind, provider: last.provider, confirmation: last.confirmation, origin: last.kind === "flight" ? last.destination : "" }) });
    cards.push({ ...made, editing: true });
    await tick();
    list?.querySelector<HTMLElement>("li:last-of-type form select")?.focus();
  }
</script>

{#snippet alreadyAdded(s: Segment, trip: Trip)}
  <li class="rounded-booking bg-card px-4 pb-4 text-card-foreground" data-testid="already-added">
    <div class="flex min-h-16 items-center gap-3 py-2">
      <KindTile kind={s.kind} outline />
      <div class="flex min-w-0 flex-1 flex-col">
        <h2 class="break-words text-[17px] font-bold">{headline(s)}</h2>
        <p class="break-words text-sm text-muted-foreground">{dayLabel(s.start_local)}{#if s.status === "cancelled"}{" · "}<span class="font-semibold text-destructive">Cancelled</span>{/if}{` · in ${trip.name}`}</p>
      </div>
    </div>
    <div class="mb-3 h-px bg-border"></div>
    <dl class="grid grid-cols-3 gap-2.5">
      {#each cardFacts(s) as [label, value], i (label)}
        <div class={`min-w-0 ${i === 1 ? "text-center" : i === 2 ? "text-right" : ""}`}><dt class="eyebrow whitespace-nowrap">{label}</dt><dd class="mt-[3px] break-words text-[17px] font-bold tabular-nums">{value}</dd></div>
      {/each}
    </dl>
    <Button class="mt-4 w-full" variant={already.length > 1 || item !== null ? "outline" : "default"} href={`#trip/${trip.id}`} aria-label={`Open trip: ${trip.name}`}>Open trip</Button>
  </li>
{/snippet}

{#snippet another()}<Button variant="outline" size="sm" disabled={saving} onclick={byHand}>Add another leg or booking</Button>{/snippet}

<div class={`flex flex-col gap-4 ${cards.length ? "" : "max-w-3xl"}`}>
  <div class="flex max-w-3xl flex-col gap-1.5" role="status">
    {#if unread && !cards.length}
      <p class="text-lg">{said}</p>
      <p class="text-muted-foreground">{mayRetry ? "Try again, or add" : "Add"} the booking yourself from the email below. If you leave, a reminder waits in Review.</p>
    {:else if nothing && !cards.length}
      <p class="text-lg">Waypoint found no booking in this email.</p>
      <p class="text-muted-foreground">If there is one, add it yourself from the email below. Nothing was added, and nothing waits in Review.</p>
    {:else if asks && !cards.length}
      <p class="text-lg">{touched.length ? `${inTrips(touched.length)}. Another fits` : "The booking in this email fits"} more than one you already have.</p>
      <p class="text-muted-foreground">Choose which one in Review. The email won’t be there, so look at it here first.</p>
    {:else if asks === false && !cards.length}
      <p class="text-lg">{touched.length ? `${inTrips(touched.length)}, but Waypoint couldn’t read everything in it.` : "Waypoint couldn’t read the booking in this email."}</p>
      <p class="text-muted-foreground">{touched.length ? "Check the email for anything left out, and add it here." : "Add it yourself from the email below."} If you leave, a reminder waits in Review.</p>
    {:else if touched.length && !read}
      <p class="text-lg">{inTrips(touched.length, true)}.</p>
      {#if bookings}<p class="text-muted-foreground">{touched.length === 1 ? "It" : "They"} had every detail, so you weren’t asked first. Open the trip to check or change {touched.length === 1 ? "it" : "them"}.</p>{/if}
    {:else if heading}<p class="text-lg">{heading}</p>
    {:else}<p class="text-lg">Fill in the booking from the email, then add it.</p>{/if}
  </div>
  {#if warning && open.length}<p class="max-w-3xl rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="note" data-testid="shared-warning">{warning}</p>{/if}
  {#if (unread || nothing || asks !== null) && !cards.length}
    <div class="flex flex-wrap gap-2">
      {#if unread && mayRetry}<Button onclick={onagain}>Try again</Button>{/if}
      {#if asks}<Button href="#review">Open Review</Button>
      {:else}<Button variant={unread && mayRetry ? "outline" : "default"} onclick={byHand}>Add by hand</Button>{/if}
    </div>
  {/if}
  {#if already.length}
    <ul class="flex flex-col gap-3" aria-label="Already in your trips">{#each already as { s, trip } (s.id)}{@render alreadyAdded(s, trip)}{/each}</ul>
  {:else if touched.length && trips}<div><Button variant="outline" href="#trips">Open Trips</Button></div>{/if}
  {#if touched.length && !unsettled && !cards.length}<div>{@render another()}</div>{/if}
  <div class={cards.length ? "review-split" : "flex flex-col gap-4"}>
    <div class={cards.length ? "review-email-col" : ""}><SharedMail {email} always={viewport.split && cards.length > 0} bind:open={emailOpen} /></div>
    {#if cards.length}
      <div class="flex min-w-0 flex-col gap-4">
        <ul bind:this={list} class="flex flex-col gap-3" aria-label="Bookings in this email">
          {#each cards as card, n (card.key)}
            <SharedBooking bind:booking={() => cards[n] ?? card, (v) => (cards[n] = v)} {saving} prominent={!bulk} onadd={(how) => add(card, how)} onskip={() => skip(card)} onundo={() => undo(card)} onswap={() => swap(card)} />
          {/each}
        </ul>
        {#if bulk}<Button size="lg" class="w-full" disabled={saving} onclick={addAll}>{saving ? "Adding…" : ready.length === open.length ? `Add all ${ready.length}` : `Add the ${ready.length} with every detail`}</Button>{/if}
        <div>{@render another()}</div>
        <div bind:this={footer} class="flex flex-col items-start gap-3 border-t border-border pt-4">
          {#if !open.length && read && matches}<Button href="#review">Open Review</Button>
          {:else if !open.length}<Button href="#upcoming">Done</Button>
          {:else if open.some((c) => c.draft.pick)}
            <p class="text-sm text-muted-foreground">Not sure yet? You can leave this page. Anything you haven’t added or skipped waits in Review.</p>
            <Button variant="outline" disabled={saving} href="#review">Decide later</Button>
          {:else if waits}
            <p class="text-sm text-muted-foreground">Not sure yet? You can leave this page. A reminder of this email waits in Review.</p>
            <Button variant="outline" disabled={saving} href="#review">Decide later</Button>
          {:else}
            <p class="text-sm text-muted-foreground">Anything you haven’t added is gone once you leave this page.</p>
            <Button variant="outline" disabled={saving} href="#upcoming" onclick={letGo}>Leave without adding</Button>
          {/if}
        </div>
      </div>
    {/if}
  </div>
</div>

<DiscardDialog {guard} />
