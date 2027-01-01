<script lang="ts" module>
  import type { ReviewItem } from "$lib/api-types";

  export const REASONS: Record<ReviewItem["reason"], string> = {
    no_markup: "No booking details found",
    incomplete: "Some details missing",
    broken: "Couldn’t be opened",
    generic: "Read from the email",
  };

  export { providerFrom } from "$lib/booking-draft";
</script>

<script lang="ts">
  import { flushSync, tick } from "svelte";
  import { SvelteSet } from "svelte/reactivity";
  import { act, errMsg, ignoreFailure } from "$lib/act";
  import type { Person, Review, ReviewCandidate, ReviewMatch, SegmentBody, WhoIsThis } from "$lib/api-types";
  import { refreshState, route, setQuery } from "$lib/app.svelte";
  import { Alert, AlertDescription } from "$lib/components/ui/alert";
  import { Badge } from "$lib/components/ui/badge";
  import { Button } from "$lib/components/ui/button";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import ActionMenu from "$lib/components/ActionMenu.svelte";
  import MessageView from "$lib/components/MessageView.svelte";
  import BookingFields from "$lib/components/BookingFields.svelte";
  import { Input } from "$lib/components/ui/input";
  import { DiscardDialog } from "$lib/components/ui/discard-dialog";
  import { draftGuard, leave } from "$lib/drafts.svelte";
  import { viewport } from "$lib/phone.svelte";
  import { Sheet } from "$lib/components/ui/sheet";
  import { bodyOf, type BookingDraft, clearedFor, daysWithoutTimes, fingerprint, handDraft as byHand, readings as readingsOf, suggestedDraft as suggestedFrom } from "$lib/booking-draft";
  import { apiCall } from "$lib/contract";
  import { skipsSettled } from "$lib/sharing";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import { toast } from "svelte-sonner";

  let review = $state<Review | null>(null);
  let people = $state<Person[]>([]);
  let loadError = $state("");

  let loadSeq = 0;
  const deleted = new Map<number, number>();
  async function load() {
    const seq = ++loadSeq;
    loadError = "";
    const leaving = skipsSettled();
    if (leaving) await leaving;
    try {
      const [r, p] = await Promise.all([apiCall<"GET /api/review">("/api/review"), apiCall<"GET /api/people">("/api/people")]);
      if (seq !== loadSeq) return;
      review = r; people = p.people;
      for (const [id, at] of [...deleted]) if (at < seq) { deleted.delete(id); hidden.delete(id); }
    } catch (err) { if (seq !== loadSeq) return; review = null; loadError = errMsg(err); }
  }
  $effect(() => { void load(); });

  const settle = async () => {
    await load();
    await refreshState().catch(ignoreFailure);
  };

  const selectClass = "border-input bg-secondary w-full rounded-xl border px-3 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] md:text-sm";

  const only = $derived.by(() => {
    const q = new URLSearchParams(route.query);
    const from = q.get("sender");
    return from ? { sender: from, mailbox: q.get("mailbox") } : null;
  });
  const hidden = new SvelteSet<number>();
  const items = $derived(review ? review.items.filter((i) => !hidden.has(i.id)) : []);
  const shown = $derived(only ? items.filter((i) => i.sender_domain === only.sender && (!only.mailbox || i.address === only.mailbox)) : items);

  const sender = (i: ReviewItem) => i.sender_domain || "Unknown sender";
  const subject = (i: ReviewItem) => i.subject || `Mail from ${sender(i).toLowerCase() === "unknown sender" ? "an unknown sender" : sender(i)}${i.received ? ` on ${i.received}` : ""}`;

  type Draft = BookingDraft & { item: ReviewItem; other?: Draft };
  const suggestedDraft = (item: ReviewItem, s: ReviewItem["suggestions"][number], pick: number): Draft => ({ item, ...suggestedFrom(item.sender_domain, s, pick) });
  const readings = (item: ReviewItem) => readingsOf(item.suggestions);
  const handDraft = (item: ReviewItem): Draft => ({ item, ...byHand(item.sender_domain) });
  let drafts = $state<Draft[]>([]);
  let joining = $state<{ legs: Draft[]; bodies: SegmentBody[]; found: (ReviewCandidate | null)[] } | null>(null);
  const draft = $derived(drafts[0] ?? null);
  let formError = $state("");
  let saving = $state(false);
  let emailOpen = $state(true);
  let pane = $state<"email" | "booking">("email");
  const showEmail = $derived(viewport.phone ? pane === "email" : viewport.split || emailOpen);
  const showFields = $derived(!viewport.phone || pane === "booking");
  let baseline = "";
  let addedIds: number[] = [];
  let addedPicks: number[] = [];
  const fingerprints = () => JSON.stringify(drafts.map(fingerprint));
  const dirty = $derived(drafts.length > 0 && fingerprints() !== baseline);
  const startAdd = (item: ReviewItem, use = false) => {
    if (draft && draft.item.id !== item.id) delete peeks[draft.item.id];
    emailOpen = true;
    pane = use && item.suggestions.length ? "booking" : "email";
    addedIds = [];
    addedPicks = [];
    joining = null;
    drafts = use && item.suggestions.length ? readings(item).map(({ main, other }) => {
      const made = suggestedDraft(item, main.s, main.pick);
      if (other) made.other = suggestedDraft(item, other.s, other.pick);
      return made;
    }) : [handDraft(item)];
    baseline = fingerprints();
    formError = "";
    void peek(item);
  };
  const revealFields = () => {
    if (showFields) return;
    pane = "booking";
    flushSync();
  };
  const useReading = (leg: Draft) => {
    const other = leg.other;
    const at = drafts.indexOf(leg);
    if (!other || at < 0) return;
    other.other = leg;
    drafts[at] = other;
    leg.other = undefined;
  };
  const dropLeg = (leg: Draft) => { drafts = drafts.filter((d) => d !== leg); };
  const addedLegs = new WeakSet<Draft>();
  const addLeg = async () => {
    const last = drafts.at(-1);
    if (!last) return;
    drafts = [...drafts, { ...handDraft(last.item), kind: last.kind, provider: last.provider, confirmation: last.confirmation, origin: last.kind === "flight" ? last.destination : "" }];
    const made = drafts.at(-1);
    if (made) addedLegs.add(made);
    await tick();
    document.querySelector<HTMLElement>("[data-slot='sheet'] fieldset[data-testid='leg']:last-of-type select")?.focus();
  };
  const kindChanged = (leg: Draft, kind: string) => {
    if (!addedLegs.has(leg) || kind === leg.kind) return;
    Object.assign(leg, clearedFor(kind));
  };
  const plural = (n: number, ds: Draft[]) => (ds.every((d) => d.kind === "flight") ? `${n} flights` : `${n} bookings`);
  const legTitle = (leg: Draft, n: number) => `${leg.kind === "flight" ? "Flight" : "Booking"} ${n + 1} of ${drafts.length}${leg.origin && leg.destination ? `: ${leg.origin.toUpperCase()} → ${leg.destination.toUpperCase()}` : ""}`;
  type Peek = { state: "loading" } | { state: "ready"; subject: string | null; text: string; html: string | null; truncated: boolean; original: boolean; images: number } | { state: "error"; message: string };
  let peeks = $state<Record<number, Peek>>({});
  let viewing = $state<number | null>(null);
  const toggleView = (item: ReviewItem) => {
    if (viewing === item.id) { viewing = null; return; }
    viewing = item.id;
    void peek(item);
  };
  async function peek(item: ReviewItem) {
    if (peeks[item.id] && peeks[item.id]?.state !== "error") return;
    peeks[item.id] = { state: "loading" };
    try {
      const r = await apiCall<"GET /api/review/{id}/preview">(`/api/review/${item.id}/preview`);
      peeks[item.id] = { state: "ready", subject: r.subject ?? null, text: r.text, html: r.html ?? null, truncated: r.truncated, original: r.original, images: r.images };
    } catch (err) { peeks[item.id] = { state: "error", message: errMsg(err) }; }
  }

  const suggested = $derived(shown.filter((i) => i.suggestions.length > 0));
  const missing = $derived(shown.filter((i) => i.suggestions.length === 0));

  const closeForm = () => {
    const open = draft;
    const picks = [...addedPicks].sort((x, y) => x - y);
    const made = addedIds;
    addedPicks = [];
    addedIds = [];
    if (open && viewing !== open.item.id) delete peeks[open.item.id];
    drafts = [];
    joining = null;
    if (open && made.length) void act(async () => {
      const query = [...picks.map((n) => `suggestion=${n}`), ...made.map((id) => `segment=${id}`), ...(picks.length ? [] : ["keep=1"])];
      await apiCall<"DELETE /api/review/{id}">(`/api/review/${open.item.id}?${query.join("&")}`, { method: "DELETE" });
      await settle();
    });
  };
  const guard = draftGuard({ dirty: () => dirty, saving: () => saving, discard: () => closeForm() });
  const requestClose = () => { leave(closeForm, [guard]); };
  const focusSheet = (e: Event) => {
    e.preventDefault();
    const sheet = document.querySelector<HTMLElement>("[data-slot='sheet']");
    const target = draft?.suggested || !showFields ? "[data-dialog-title]" : "form[data-editor] select";
    sheet?.querySelector<HTMLElement>(target)?.focus({ preventScroll: true });
  };

  async function add(e: SubmitEvent) {
    e.preventDefault();
    const legs = [...drafts];
    const first = legs[0];
    if (!first) return;
    const bodies: SegmentBody[] = [];
    for (const leg of legs) {
      const built = bodyOf(leg, people);
      if (typeof built === "string") { formError = built; return; }
      bodies.push(built);
    }
    const found: (ReviewCandidate | null)[] = [];
    const checked = await act(async () => {
      for (const body of bodies) found.push((await apiCall<"POST /api/review/{id}/same">(`/api/review/${first.item.id}/same`, { method: "POST", body })).booking);
    }, { busy: (on) => (saving = on), onError: (m) => (formError = m) });
    if (!checked) return;
    if (found.some(Boolean)) { formError = ""; joining = { legs, bodies, found }; return; }
    await save(legs, bodies, found, false);
  }

  const joinSame = (attach: boolean) => {
    const open = joining;
    if (open) void save(open.legs, open.bodies, open.found, attach);
  };


  async function save(legs: Draft[], bodies: SegmentBody[], found: (ReviewCandidate | null)[], attach: boolean) {
    const first = legs[0];
    if (!first) return;
    const added = addedIds;
    const before = added.length;
    let listed = false;
    let attached = 0;
    const ok = await act(async () => {
      for (const [n, body] of bodies.entries()) {
        const same = found[n];
        if (attach && same) {
          const joined = await apiCall<"POST /api/review/{id}/attach">(`/api/review/${first.item.id}/attach`, { method: "POST", body });
          added.push(joined.segment_id);
          attached++;
        } else {
          const made = await apiCall<"POST /api/segments">("/api/segments", { method: "POST", body });
          added.push(made.id);
        }
        const leg = legs[n];
        if (leg?.pick) addedPicks.push(leg.pick);
        if (leg?.other?.pick) addedPicks.push(leg.other.pick);
        if (n < bodies.length - 1) drafts = drafts.filter((d) => d !== leg);
      }
      listed = true;
      await apiCall<"DELETE /api/review/{id}">(`/api/review/${first.item.id}?${[...added.map((id) => `segment=${id}`), "keep_matches=1"].join("&")}`, { method: "DELETE" });
    }, { busy: (on) => (saving = on), onError: (m) => {
      if (listed) toast.error(`Added, but couldn’t take it off this list: ${m}`);
      else formError = added.length ? `Added ${added.length} of ${before + bodies.length}, but couldn’t add the rest: ${m}` : m;
    } });
    if (!ok) { joining = null; if (listed) { closeForm(); await settle(); } else if (added.length) await settle(); return; }
    addedPicks = [];
    addedIds = [];
    closeForm();
    toast.success(attached === bodies.length ? (attached > 1 ? "Added the email to your existing bookings" : "Added the email to your existing booking") : added.length > 1 ? `Added ${plural(added.length, legs)} to your trips` : "Added to your trips");
    await settle();
  }

  let menuButtons = $state<Record<number, HTMLElement | null>>({});
  const groups = $derived([
    { id: "group-suggestions", title: "Check suggestions", count: suggested.length },
    { id: "group-missing", title: "Add missing details", count: missing.length },
    { id: "group-matches", title: "Match bookings", count: review?.matches.length ?? 0 },
    { id: "group-people", title: "Match people", count: review?.who.length ?? 0 },
  ].filter((g) => g.count > 0));
  const jump = (id: string) => {
    const heading = document.getElementById(id);
    if (!heading) return;
    const calm = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
    heading.scrollIntoView?.({ block: "start", behavior: calm ? "auto" : "smooth" });
    heading.focus({ preventScroll: true });
  };

  const dismiss = async (i: ReviewItem) => {
    const order = [...suggested, ...missing];
    const at = order.findIndex((x) => x.id === i.id);
    const next = order[at + 1] ?? order[at - 1];
    hidden.add(i.id);
    const sent = act(async () => {
      await apiCall<"DELETE /api/review/{id}">(`/api/review/${i.id}`, { method: "DELETE" });
      deleted.set(i.id, loadSeq);
      await settle();
    });
    await tick();
    if (next) menuButtons[next.id]?.focus();
    if (!(await sent) && !deleted.has(i.id)) hidden.delete(i.id);
  };

  let ignoring = $state<ReviewItem | null>(null);
  let asking = $state(false);
  const goingCount = $derived(ignoring && review ? items.filter((i) => i.address === ignoring?.address && i.sender_domain === ignoring?.sender_domain && !i.holds_bookings).reduce((n, i) => n + i.count, 0) : 0);
  const UNDO_MS = 8000;
  const undoIgnore = (mailboxId: number, domain: string) => act(async () => {
    await apiCall<"POST /api/mailboxes/{id}/unignore">(`/api/mailboxes/${mailboxId}/unignore`, { method: "POST", body: { domain }, failed: "Couldn’t undo that" });
    toast.success(`Reading again what was skipped from ${domain}`);
    await settle();
  });
  const ignore = (i: ReviewItem) => act(async () => {
    const r = await apiCall<"POST /api/review/{id}/ignore">(`/api/review/${i.id}/ignore`, { method: "POST" });
    toast.success(`Ignoring ${r.domain}`, {
      description: "You can undo this in Settings → Mail & review → Gmail",
      duration: UNDO_MS,
      action: { label: "Undo", onClick: () => { void undoIgnore(r.mailbox_id, r.domain); } },
    });
    await settle();
  });

  let chosen = $state<Record<number, string>>({});
  let guestName = $state<Record<number, string>>({});
  let matching = $state<number | null>(null);
  const what = (w: Pick<WhoIsThis, "kind" | "origin" | "destination" | "start_local" | "provider">) => `${w.kind === "hotel" ? "Stay" : w.kind === "parking" ? "Parking" : w.kind === "car" ? "Rental" : w.kind === "train" ? "Train" : w.kind === "cruise" ? "Cruise" : "Flight"}${w.origin ? ` ${w.origin}${w.destination ? ` → ${w.destination}` : ""}` : ""} on ${w.start_local.slice(0, 10)}${w.provider ? ` (${w.provider})` : ""}`;

  let settling = $state<string | null>(null);
  const matchKey = (m: ReviewMatch) => `${m.item_id}-${m.entry}`;
  const settleMatch = (m: ReviewMatch, segmentId: number | null) => act(async () => {
    await apiCall<"POST /api/review/{id}/match">(`/api/review/${m.item_id}/match`, { method: "POST", body: { entry: m.entry, segment_id: segmentId } });
    toast.success(segmentId === null ? "Added to your trips" : "Filled in");
    await settle();
  }, { busy: (on) => (settling = on ? matchKey(m) : null) });
  const dismissMatch = (m: ReviewMatch) => act(async () => {
    await apiCall<"DELETE /api/review/{id}">(`/api/review/${m.item_id}?entry=${m.entry}`, { method: "DELETE" });
    toast.success("Dismissed");
    await settle();
  }, { busy: (on) => (settling = on ? matchKey(m) : null) });

  async function match(w: WhoIsThis) {
    const pick = chosen[w.id];
    if (!pick) return;
    const body = pick === "new" ? { new_guest: guestName[w.id] ?? "" } : { person_id: Number(pick) };
    const ok = await act(async () => {
      const r = await apiCall<"POST /api/review/who/{id}">(`/api/review/who/${w.id}`, { method: "POST", body });
      toast.success(r.matched > 1 ? `Matched on ${r.matched} bookings` : "Matched");
    }, { busy: (on) => (matching = on ? w.id : null) });
    if (ok) await settle();
  }
</script>

<h1 class="mb-6 text-display">Review</h1>

{#snippet addForm()}
  {@const lead = drafts[0]}
  {@const many = drafts.length > 1}
  <form class="flex w-full flex-col gap-4" data-editor onsubmit={add} aria-label={lead?.suggested ? (many ? "Check these suggestions" : "Check this suggestion") : "Add this booking by hand"}>
    <div class="flex flex-col gap-4" hidden={!showFields} data-testid="booking-fields">
    {#if many}
      {#each drafts as leg, n (leg)}
        <fieldset class="flex min-w-0 flex-col gap-4 rounded-xl border border-border p-3" data-testid="leg">
          <legend class="px-1 text-sm font-medium">{legTitle(leg, n)}</legend>
          <BookingFields bind:draft={() => leg, (v) => (drafts[n] = v)} {saving} other={!!leg.other} onswap={() => useReading(leg)} onkind={(kind) => kindChanged(leg, kind)} missing={daysWithoutTimes(leg)} />
          <div><Button type="button" variant="outline" size="sm" disabled={saving} onclick={() => dropLeg(leg)} aria-label={`Dismiss this ${leg.kind === "flight" ? "flight" : "booking"}: ${legTitle(leg, n)}`}>Dismiss this {leg.kind === "flight" ? "flight" : "booking"}</Button></div>
        </fieldset>
      {/each}
    {:else if lead}
      <BookingFields bind:draft={() => lead, (v) => (drafts[0] = v)} {saving} other={!!lead.other} onswap={() => useReading(lead)} onkind={(kind) => kindChanged(lead, kind)} missing={daysWithoutTimes(lead)} />
    {/if}
    {#if !joining}
      <div><Button type="button" variant="outline" size="sm" disabled={saving} onclick={addLeg}>Add another leg or booking</Button></div>
    {/if}
    </div>
    {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
    {#if joining}
      {@const matches = joining.found.filter((f): f is ReviewCandidate => f !== null)}
      <div class="flex flex-col gap-3 rounded-xl border border-primary p-3" role="group" aria-label="This looks like a booking you already have" data-testid="same-booking">
        <p class="text-sm font-medium">{matches.length > 1 ? "These look like bookings you already have" : "This looks like a booking you already have"}</p>
        <ul class="list-disc space-y-1 pl-5 text-sm">
          {#each matches as m (m.segment_id)}<li>{what(m)}{m.trip_name ? `, in ${m.trip_name}` : ""}</li>{/each}
        </ul>
        <p class="text-sm text-muted-foreground">The same confirmation code on the same kind of booking, around the same dates. Add this email to {matches.length > 1 ? "them" : "it"} instead of making another booking? Nothing already there is changed, only what’s missing is filled in.</p>
        <div class="flex flex-wrap gap-2">
          <Button type="button" disabled={saving} onclick={() => joinSame(true)}>{saving ? "Adding…" : matches.length > 1 ? "Add the email to those bookings" : "Add the email to that booking"}</Button>
          <Button type="button" variant="outline" disabled={saving} onclick={() => joinSame(false)}>Add as a separate booking</Button>
          <Button type="button" variant="ghost" disabled={saving} onclick={() => (joining = null)}>Go back</Button>
        </div>
      </div>
    {:else}
      <div class="review-actions flex flex-wrap gap-2" data-testid="form-actions">
        <Button type="submit" disabled={saving} onclick={revealFields}>{saving ? "Adding…" : many ? `Add ${plural(drafts.length, drafts)}` : "Add to my trips"}</Button>
        <Button type="button" variant="outline" disabled={saving} onclick={requestClose}>Cancel</Button>
      </div>
    {/if}
  </form>
{/snippet}

{#snippet messagePeek(item: ReviewItem)}
  {@const p = peeks[item.id]}
  <div class="w-full min-w-0 space-y-2" aria-label={`The message from ${sender(item)}`} role="region">
    {#if p.state === "loading"}<p class="text-sm text-muted-foreground" role="status">Fetching the message from Gmail…</p>
    {:else if p.state === "error"}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{p.message}</p>
    {:else}
      <MessageView subject={p.subject} text={p.text} html={p.html} truncated={p.truncated} original={p.original} images={p.images} imagesAt={`/api/review/${item.id}/images/`} />
    {/if}
  </div>
{/snippet}

{#snippet itemRow(item: ReviewItem)}
  <li class="row items-start" data-testid="review-item">
    <div class="min-w-0 basis-full">
      <p class="break-words font-medium">{subject(item)}</p>
      <p class="break-words text-sm text-muted-foreground">{[item.received && `Sent ${item.received}`, item.mine ? `to ${item.address}` : `in ${item.owner}’s mailbox, shared with the household`].filter(Boolean).join(" · ")}</p>
      <p class="mt-1"><Badge variant="secondary">{REASONS[item.reason]}</Badge>{#if item.suggestions.length && item.reason !== "generic"} <Badge variant="outline">{readings(item).some((r) => r.other) ? "Read two ways" : item.suggestions[0].parsed ? "Read from the email" : "AI suggestion"}</Badge>{/if}{#if item.auto_read && item.suggestions.length && item.reason !== "generic"} <Badge variant="outline">read automatically</Badge>{/if}</p>
      {#if item.suggestion_error}<p class="mt-1 text-sm text-muted-foreground" role="status">{item.suggestion_error}</p>{/if}
      {#if item.count > 1}
        <details class="mt-2 text-sm" data-testid="same-reservation">
          <summary class="cursor-pointer text-muted-foreground">{item.count} emails about the same reservation</summary>
          <ul class="mt-1 space-y-1 pl-4" aria-label="The other emails about it">
            {#each item.others as other (other.id)}
              <li class="break-words">{other.subject ?? `Mail from ${sender(item)}${other.received ? ` on ${other.received}` : ""}`}{other.subject && other.received ? ` · ${other.received}` : ""}</li>
            {/each}
          </ul>
        </details>
      {/if}
    </div>
    <div class="flex basis-full flex-wrap items-center gap-2">
      {#if item.suggestions.length}
        {@const count = readings(item).length}
        <Button size="sm" onclick={() => startAdd(item, true)} aria-label={`${count > 1 ? `Check ${count} suggestions` : "Check suggestion"}: “${subject(item)}”`}>{count > 1 ? `Check ${count} suggestions` : "Check suggestion"}</Button>
      {:else}
        <Button size="sm" onclick={() => startAdd(item)} aria-label={`Add by hand: “${subject(item)}”`}>Add by hand</Button>
      {/if}
      <Button variant="outline" size="sm" aria-expanded={viewing === item.id} onclick={() => toggleView(item)} aria-label={`View email: “${subject(item)}”`}>View email</Button>
      <ActionMenu label={`More actions for “${subject(item)}”`} bind:button={menuButtons[item.id]}>
        {#snippet children(close)}
          <div class="flex flex-col items-stretch gap-1" role="group" aria-label="This email">
            <p class="eyebrow px-1">This email</p>
            {#if item.suggestions.length}<Button variant="ghost" size="sm" class="justify-start" onclick={() => { close(); startAdd(item); }} aria-label={`Add by hand instead: “${subject(item)}”`}>Add by hand instead</Button>{/if}
            <Button variant="ghost" size="sm" class="justify-start" onclick={() => { close(); void dismiss(item); }} aria-label={item.count > 1 ? `Dismiss all: ${item.count} emails about “${subject(item)}”` : `Dismiss: “${subject(item)}”`}>{item.count > 1 ? "Dismiss all" : "Dismiss"}</Button>
          </div>
          {#if item.sender_domain && item.mine}
            <div class="flex flex-col items-stretch gap-1 border-t border-border pt-2" role="group" aria-label={`All future mail from ${item.sender_domain}`}>
              <p class="eyebrow break-words px-1">All future mail from {item.sender_domain}</p>
              <Button variant="ghost" size="sm" class="justify-start" onclick={() => { close(); ignoring = item; asking = true; }} aria-label={`Not travel: ignore this sender (${item.sender_domain})`}>Not travel: ignore this sender</Button>
            </div>
          {/if}
        {/snippet}
      </ActionMenu>
    </div>
  </li>
  {#if viewing === item.id && peeks[item.id]}
    <li class="row items-stretch" data-testid="preview">{@render messagePeek(item)}</li>
  {/if}
{/snippet}

{#if loadError}
  <Alert><AlertDescription class="flex flex-wrap items-center justify-between gap-3">
    <span>{loadError}</span><Button variant="outline" onclick={load}>Try again</Button>
  </AlertDescription></Alert>
{:else if review === null}
  <div class="h-40 animate-pulse rounded-2xl bg-muted motion-reduce:animate-none" role="progressbar" aria-busy="true" aria-label="Loading"></div>
{:else if items.length === 0 && review.who.length === 0 && review.matches.length === 0}
  <div class="flex flex-col items-start gap-3 rounded-2xl border border-dashed p-6 text-muted-foreground">
    <CircleCheck class="size-6 text-primary" aria-hidden="true" />
    <p class="max-w-prose leading-relaxed">Nothing to review. Mail Waypoint can’t read, and names on bookings it can’t match to a person, will show up here.</p>
  </div>
{:else}
  <div class="space-y-8">
    <div class="space-y-3">
      <p class="max-w-prose px-1 text-lg">These emails need your help before they can become bookings.</p>
      <details class="px-1 text-sm text-muted-foreground" data-testid="review-privacy">
        <summary class="cursor-pointer">How Waypoint handles these emails</summary>
        <div class="mt-2 max-w-prose space-y-2">
          <p>Waypoint looked at these because they seemed to be about a booking, and couldn’t make one from them, or made one that needs your check. Only you see the ones from your own mailboxes, unless someone shares theirs (Settings → Mail & review → Gmail), and then you can add those by hand or dismiss them.</p>
          <p>Waypoint keeps each message here, encrypted, so you can read it without Gmail: until the item is dismissed or added, and for as long as a booking you add from it exists.</p>
        </div>
      </details>
      {#if groups.length > 1}
        <nav aria-label="Jump to a group" class="px-1">
          <ul class="flex flex-wrap gap-2">
            {#each groups as g (g.id)}
              <li><Button variant="outline" size="sm" onclick={() => jump(g.id)}>{g.title} <Badge variant="secondary">{g.count}</Badge></Button></li>
            {/each}
          </ul>
        </nav>
      {/if}
      {#if only}
        <p class="px-1 text-sm" data-testid="review-filter">Showing only mail from {only.sender}{only.mailbox ? ` in ${only.mailbox}` : ""}{shown.length ? "" : ", and none is waiting"}. <button type="button" class="underline underline-offset-2" onclick={() => setQuery("")}>Show everything</button></p>
      {/if}
    </div>

    {#if suggested.length}
      <section aria-labelledby="group-suggestions" class="space-y-2">
        <h2 id="group-suggestions" tabindex="-1" class="eyebrow px-1 outline-none">Check suggestions <Badge variant="secondary">{suggested.length}</Badge></h2>
        <p class="px-1 text-sm text-muted-foreground">Waypoint read a booking from each of these. Check it against the email, change what’s off, then add it.</p>
        <ul class="rows" aria-label="Check suggestions">
          {#each suggested as item (item.id)}{@render itemRow(item)}{/each}
        </ul>
      </section>
    {/if}

    {#if missing.length}
      <section aria-labelledby="group-missing" class="space-y-2">
        <h2 id="group-missing" tabindex="-1" class="eyebrow px-1 outline-none">Add missing details <Badge variant="secondary">{missing.length}</Badge></h2>
        <p class="px-1 text-sm text-muted-foreground">Waypoint couldn’t get a booking out of these. Read the email and type the booking in, or dismiss it if it isn’t travel.</p>
        <ul class="rows" aria-label="Add missing details">
          {#each missing as item (item.id)}{@render itemRow(item)}{/each}
        </ul>
      </section>
    {/if}

    {#if review.matches.length}
      <section aria-labelledby="group-matches" class="space-y-2">
        <h2 id="group-matches" tabindex="-1" class="eyebrow px-1 outline-none">Match bookings <Badge variant="secondary">{review.matches.length}</Badge></h2>
        <p class="px-1 text-sm text-muted-foreground">Each email fits more than one booking you added yourself, so Waypoint hasn’t guessed. Choose which one it is and the email fills in its confirmation code and link, or add it as a booking of its own.</p>
        <ul class="rows" aria-label="Match bookings">
          {#each review.matches as m (matchKey(m))}
            <li class="row flex-col items-stretch gap-3" data-testid="match-item">
              <div class="min-w-0">
                <p class="break-words font-medium">{what(m.booking)}{m.booking.confirmation ? ` · ${m.booking.confirmation}` : ""}</p>
                <p class="break-words text-sm text-muted-foreground">{m.subject ?? "A booking email"}{m.received ? ` · ${m.received}` : ""}</p>
              </div>
              {#if m.candidates.length}
                <ul class="space-y-2" aria-label="It could be">
                  {#each m.candidates as c (c.segment_id)}
                    <li class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border p-3">
                      <div class="min-w-0">
                        <p class="break-words text-sm font-medium">{what(c)}</p>
                        <p class="break-words text-sm text-muted-foreground">{c.trip_name}</p>
                      </div>
                      <Button size="sm" disabled={settling === matchKey(m)} onclick={() => settleMatch(m, c.segment_id)} aria-label={`It’s this one: ${what(c)}`}>It’s this one</Button>
                    </li>
                  {/each}
                </ul>
              {:else}
                <p class="text-sm text-muted-foreground">The bookings it could be aren’t yours to see.</p>
              {/if}
              <div class="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" disabled={settling === matchKey(m)} onclick={() => settleMatch(m, null)}>It’s a new booking</Button>
                <Button size="sm" variant="ghost" disabled={settling === matchKey(m)} onclick={() => dismissMatch(m)}>Dismiss</Button>
              </div>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    {#if review.who.length}
      <section aria-labelledby="group-people" class="space-y-2">
        <h2 id="group-people" tabindex="-1" class="eyebrow px-1 outline-none">Match people <Badge variant="secondary">{review.who.length}</Badge></h2>
        <p class="px-1 text-sm text-muted-foreground">A booking’s name that Waypoint couldn’t match to anyone in People. Choose who it is, and every booking with that name becomes theirs, and the next one matches by itself.</p>
        <ul class="rows" aria-label="Match people">
          {#each review.who as w (w.id)}
            <li class="row items-start" data-testid="who-item">
              <div class="min-w-0 basis-full sm:basis-0 sm:flex-1">
                <p class="break-words font-mono font-medium">{w.name}</p>
                <p class="break-words text-sm text-muted-foreground">{what(w)}</p>
              </div>
              <div class="flex w-full flex-wrap items-center gap-2 sm:w-auto">
                <select bind:value={chosen[w.id]} class={`${selectClass} sm:w-48`} aria-label={`Who is ${w.name}?`}>
                  <option value="">Choose…</option>
                  {#each people as p (p.id)}<option value={String(p.id)}>{p.display_name}</option>{/each}
                  <option value="new">A new guest…</option>
                </select>
                {#if chosen[w.id] === "new"}
                  <Input bind:value={guestName[w.id]} maxlength={100} autocomplete="off" placeholder="Their name" class="sm:w-48" aria-label={`Name for ${w.name}`} />
                {/if}
                <Button size="sm" disabled={!chosen[w.id] || (chosen[w.id] === "new" && !guestName[w.id]?.trim()) || matching === w.id} onclick={() => match(w)}
                  aria-label={`${matching === w.id ? "Matching…" : "That’s them"}: ${w.name}`}>{matching === w.id ? "Matching…" : "That’s them"}</Button>
              </div>
            </li>
          {/each}
        </ul>
      </section>
    {/if}
  </div>
{/if}

<ConfirmDialog bind:open={asking} title={`Ignore ${ignoring?.sender_domain ?? "this sender"}?`} confirmLabel="Ignore" busyLabel="Ignoring…" destructive
  returnFocus={() => (ignoring ? menuButtons[ignoring.id] : null)} onconfirm={async () => { const i = ignoring; return i ? await ignore(i) : true; }}>
  {#snippet description()}
    {#if ignoring?.known_sender}<p class="text-signal-ink" data-testid="known-sender-warning">This sender is a travel company Waypoint knows. Ignoring it means its bookings won’t be added.</p>{/if}
    <p>Not travel: Waypoint stops looking at mail from this sender in that mailbox, and {goingCount === 1 ? "this item leaves" : `${goingCount} items from them (this one included) leave`} this list. Bookings already made from their emails stay. Other mailboxes aren’t affected.</p>
    <p>You can undo this in Settings → Mail & review → Gmail.</p>
  {/snippet}
</ConfirmDialog>

<Sheet bind:open={() => draft !== null, (v) => { if (!v) closeForm(); }} {guard} title={draft?.suggested ? (drafts.length > 1 ? "Check these suggestions" : "Check this suggestion") : "Add this booking by hand"} wide split onOpenAutoFocus={focusSheet}>
  {#if draft}
    <div class="review-split">
      <div class="review-email-col flex flex-col gap-4">
        {#if viewport.phone}
          <div class="grid grid-cols-2 gap-1 rounded-xl bg-secondary p-1" role="group" aria-label="Show">
            <Button type="button" size="sm" variant={pane === "email" ? "default" : "ghost"} aria-pressed={pane === "email"} onclick={() => (pane = "email")}>Email</Button>
            <Button type="button" size="sm" variant={pane === "booking" ? "default" : "ghost"} aria-pressed={pane === "booking"} onclick={() => (pane = "booking")}>Booking</Button>
          </div>
        {:else if !viewport.split}
          <div class="flex flex-wrap items-center justify-between gap-2">
            {#if !emailOpen}<p class="min-w-0 break-words text-sm font-medium">{subject(draft.item)}</p>{/if}
            <Button type="button" variant="outline" size="sm" class="ml-auto" aria-expanded={emailOpen} aria-controls="review-email" onclick={() => (emailOpen = !emailOpen)}>{emailOpen ? "Hide the email" : "Show the email"}</Button>
          </div>
        {/if}
        <div id="review-email" hidden={!showEmail}>
          {#if peeks[draft.item.id]}<div data-testid="preview">{@render messagePeek(draft.item)}</div>{/if}
        </div>
      </div>
      <div class="review-form-col">{@render addForm()}</div>
    </div>
  {/if}
</Sheet>

<DiscardDialog {guard} />
