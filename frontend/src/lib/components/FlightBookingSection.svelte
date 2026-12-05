<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { LoyaltyEntry, Person, Segment, StoredEmail, Trip } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import BookingDetailBody from "$lib/components/BookingDetailBody.svelte";
  import GateCode from "$lib/components/GateCode.svelte";
  import LoyaltyNumber from "$lib/components/LoyaltyNumber.svelte";
  import MessageView from "$lib/components/MessageView.svelte";
  import SegmentForm from "$lib/components/SegmentForm.svelte";
  import { Badge } from "$lib/components/ui/badge";
  import { Button } from "$lib/components/ui/button";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import { Sheet } from "$lib/components/ui/sheet";
  import { dropDrafts, leave } from "$lib/drafts.svelte";
  import { isMobile } from "$lib/platform";
  import { draftOf, type Draft } from "$lib/segment-form";
  import { appWord, bookingCards, dateLabel, dayIn, headline, isPast, loyaltyNumbers, tripTravellers, vendorLink, viewerZone } from "$lib/trips";
  import { toast } from "svelte-sonner";

  type Props = { trip: Trip; segment: Segment; now: number; onchanged: () => Promise<void> | void };
  let { trip, segment, now, onchanged }: Props = $props();

  const staticDemo = import.meta.env.MODE === "demo";
  const card = $derived(bookingCards(trip.segments).find((c) => c.segments.some((b) => b.id === segment.id)) ?? null);
  const everyone = $derived(tripTravellers(trip.segments));
  const done = $derived(trip.done_at != null);
  const over = $derived(isPast(trip, dayIn(now, viewerZone())));

  let people = $state<Person[]>([]);
  let loyalty = $state<LoyaltyEntry[]>([]);
  $effect(() => {
    void trip.id;
    void (async () => {
      try {
        const [p, l] = await Promise.all([apiCall<"GET /api/people">("/api/people"), apiCall<"GET /api/loyalty">("/api/loyalty")]);
        people = p.people; loyalty = l.loyalty;
      } catch { people = []; }
    })();
  });

  let form = $state<Draft | null>(null);
  const edit = (s: Segment) => leave(() => { form = draftOf(s, trip.costs.totals[0]?.currency); });
  async function saved(s: Segment) {
    form = null;
    toast.success("Saved");
    if (s.trip_id !== trip.id) { dropDrafts(); location.hash = `#trip/${s.trip_id}`; return; }
    await onchanged();
  }

  let others = $state<Trip[]>([]);
  let moving = $state<Segment | null>(null);
  let moveOpen = $state(false);
  let moveTo = $state("");
  let confirmMoveOpen = $state(false);
  let newlySeeBooking = $state<string[]>([]);
  let newlySeeTrip = $state<string[]>([]);
  const moveChoices = $derived([...others].sort((a, b) => (b.start_date ?? "").localeCompare(a.start_date ?? "") || b.id - a.id));
  const namesOf = (v: unknown): string[] => (Array.isArray(v) ? v.map((p) => String((p as { name?: unknown }).name ?? "")).filter(Boolean) : []);
  const dates = (t: Trip) => (t.start_date && t.end_date ? (t.start_date === t.end_date ? dateLabel(t.start_date) : `${dateLabel(t.start_date)} – ${dateLabel(t.end_date)}`) : "No dates yet");
  const pick = "border-input bg-secondary w-full rounded-xl border px-3 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] md:text-sm";

  const startMove = (s: Segment) => {
    moving = s; moveTo = ""; moveOpen = true;
    void act(async () => {
      others = (await apiCall<"GET /api/trips">("/api/trips")).trips.filter((o) => o.id !== trip.id).sort((a, b) => (b.start_date ?? "").localeCompare(a.start_date ?? ""));
    });
  };
  const move = (confirm = false) => act(async () => {
    const s = moving;
    if (!s || !moveTo) return;
    const body = { trip_id: moveTo === "new" ? null : Number(moveTo), ...(confirm ? { confirm: true } : {}) };
    let into: Trip;
    try {
      into = await apiCall<"POST /api/segments/{id}/move">(`/api/segments/${s.id}/move`, { method: "POST", body });
    } catch (e) {
      const said = e as { status?: number; data?: { see_booking?: unknown; see_trip?: unknown } };
      if (said.status === 409 && Array.isArray(said.data?.see_booking)) {
        newlySeeBooking = namesOf(said.data.see_booking);
        newlySeeTrip = namesOf(said.data.see_trip);
        confirmMoveOpen = true;
        return;
      }
      throw e;
    }
    toast.success("Moved");
    dropDrafts();
    location.hash = `#trip/${into.id}`;
  });

  let removing = $state<Segment | null>(null);
  let asking = $state(false);
  const remove = (s: Segment) => act(async () => {
    await apiCall<"DELETE /api/segments/{id}">(`/api/segments/${s.id}`, { method: "DELETE" });
    toast.success("Removed");
    dropDrafts();
    location.hash = trip.segments.length === 1 && trip.auto ? "#trips" : `#trip/${trip.id}`;
  });

  type Mail = { state: "loading" } | { state: "ready"; emails: StoredEmail[] } | { state: "error"; message: string };
  let mails = $state<Record<number, Mail | undefined>>({});
  async function toggleMail(s: Segment) {
    if (mails[s.id]) { mails[s.id] = undefined; return; }
    mails[s.id] = { state: "loading" };
    try {
      mails[s.id] = { state: "ready", emails: (await apiCall<"GET /api/segments/{id}/emails">(`/api/segments/${s.id}/emails`)).emails };
    } catch (err) { mails[s.id] = { state: "error", message: errMsg(err) }; }
  }
</script>

{#snippet actionRow(s: Segment, name: string)}
  {@const vendor = vendorLink(s, isMobile())}
  {#if (!over || staticDemo) && (s.links.app || vendor || (s.status !== "cancelled" && (s.links.directions || s.links.call)) || s.has_email || s.gate_code)}
    <div class="mt-2 flex flex-wrap gap-2" role="group" aria-label={`Actions for ${name}`}>
      {#if s.links.app}<Button variant="outline" size="sm" href={s.links.app} target="_blank" rel="noopener noreferrer">{appWord(s, now, isMobile())}</Button>
      {:else if vendor}<Button variant="outline" size="sm" href={vendor.href}>{vendor.label}</Button>{/if}
      {#if s.status !== "cancelled" && s.links.directions}<Button variant="outline" size="sm" href={s.links.directions} target="_blank" rel="noopener noreferrer">Directions</Button>{/if}
      {#if s.status !== "cancelled" && s.links.call}<Button variant="outline" size="sm" href={s.links.call}>Call</Button>{/if}
      <GateCode segment={s} {now} onchanged={() => void onchanged()} />
      {#if s.has_email}
        {@const mail = mails[s.id]}
        <Button variant="outline" size="sm" aria-expanded={!!mail} aria-label={`${mail ? "Hide" : "View"} email for ${name}`} onclick={() => toggleMail(s)}>{mail ? "Hide email" : "View email"}</Button>
      {/if}
    </div>
  {/if}
  {#if (!over || staticDemo) && s.has_email}
    {@const mail = mails[s.id]}
    {#if mail}
      <div class="mt-2 space-y-4" role="region" aria-label={`The email for ${name}`}>
        {#if mail.state === "loading"}<p class="text-sm text-muted-foreground" role="status">Opening the email…</p>
        {:else if mail.state === "error"}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{mail.message}</p>
        {:else if !mail.emails.length}<p class="text-sm text-muted-foreground">This email isn’t kept any more.</p>
        {:else}
          {#each mail.emails as e, i (i)}
            <div>
              {#if e.received || e.sender_domain}<p class="mb-1 text-sm text-muted-foreground">{[e.sender_domain, e.received && `sent ${e.received}`].filter(Boolean).join(" · ")}</p>{/if}
              <MessageView subject={e.subject} text={e.text} html={e.html} truncated={e.truncated} original={e.original} images={e.images} imagesAt={`/api/segments/${s.id}/emails/${i}/images/`} />
            </div>
          {/each}
        {/if}
      </div>
    {/if}
  {/if}
{/snippet}

{#if card}
  <section class="flex flex-col gap-3 rounded-[22px] border border-border bg-card p-4 phone:rounded-[18px] phone:p-3.5" aria-label="Booking" data-testid="flight-booking">
    <h2 class="eyebrow">Booking</h2>
    <BookingDetailBody {card} {everyone} canChange={!done} inline lounges={false} withTimes={!over} onedit={edit} onmove={startMove} onremove={(s) => { removing = s; asking = true; }}>
      {#snippet above()}
        {#if card.timesDiffer}<p class="text-sm font-medium" data-times-differ><Badge variant="secondary">Times differ between bookings</Badge> <span class="text-muted-foreground">Each booking’s times are listed here.</span></p>{/if}
        {#each card.segments as s (s.id)}
          {@const several = card.segments.length > 1}
          {#if several}<p class="eyebrow" data-booking-actions>Booking {s.confirmation ?? "without a code"}</p>{/if}
          {@render actionRow(s, several && s.confirmation ? `${headline(s)} booking ${s.confirmation}` : headline(s))}
        {/each}
      {/snippet}
      {#snippet below()}
        {#each card.segments as s (s.id)}
          {@const numbers = loyaltyNumbers(s, loyalty)}
          {#if !over && numbers.length}
            <h3 class="eyebrow">Loyalty</h3>
            <ul class="flex flex-col gap-1" data-membership>
              {#each numbers as entry (entry.id)}<li class="text-sm text-muted-foreground">{entry.program} <LoyaltyNumber {entry} /></li>{/each}
            </ul>
          {/if}
        {/each}
      {/snippet}
    </BookingDetailBody>
  </section>
{/if}

<Sheet bind:open={() => form !== null, (v) => { if (!v) form = null; }} title="Edit this booking">
  {#if form}<SegmentForm initial={form} {people} focus="" titled={false} oncancel={() => (form = null)} onsaved={saved} />{/if}
</Sheet>

<ConfirmDialog bind:open={moveOpen} title={`Move ${moving ? headline(moving) : "this booking"}`} confirmLabel="Move" busyLabel="Moving…" disabled={!moveTo} onconfirm={async () => await move()}>
  {#snippet description()}
    <label class="flex flex-col gap-1.5 text-foreground"><span class="font-medium">Move it to</span>
      <select bind:value={moveTo} class={pick}>
        <option value="">Choose a trip</option>
        {#if trip.segments.length > 1}<option value="new">A new trip of its own</option>{/if}
        {#each moveChoices as o (o.id)}<option value={String(o.id)}>{o.name} · {dates(o)}</option>{/each}
      </select></label>
  {/snippet}
</ConfirmDialog>

<ConfirmDialog bind:open={confirmMoveOpen} title="Move it anyway?" confirmLabel="Move anyway" busyLabel="Moving…" onconfirm={async () => await move(true)}>
  {#snippet description()}
    <p>That trip involves different people, so this changes who sees what.</p>
    {#if newlySeeBooking.length}<p><strong class="text-foreground">Will newly see this booking:</strong> {newlySeeBooking.join(", ")}</p>{/if}
    {#if newlySeeTrip.length}<p><strong class="text-foreground">Will newly see that trip:</strong> {newlySeeTrip.join(", ")}</p>{/if}
  {/snippet}
</ConfirmDialog>

<ConfirmDialog bind:open={asking} title={`Remove ${removing ? headline(removing) : "this booking"}?`} confirmLabel="Remove" busyLabel="Removing…" destructive
  description="It’s deleted from the trip. This can’t be undone."
  onconfirm={async () => { const s = removing; return s ? await remove(s) : true; }} />
