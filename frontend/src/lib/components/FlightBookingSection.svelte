<script lang="ts">
  import type { LoyaltyEntry, Person, Segment, Trip } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import BookingChanges from "$lib/components/BookingChanges.svelte";
  import BookingDetails from "$lib/components/BookingDetails.svelte";
  import SegmentForm from "$lib/components/SegmentForm.svelte";
  import { Sheet } from "$lib/components/ui/sheet";
  import { dropDrafts, leave } from "$lib/drafts.svelte";
  import { draftOf, type Draft } from "$lib/segment-form";
  import { bookingCards, dayIn, isPast, tripTravellers, viewerZone } from "$lib/trips";
  import { toast } from "svelte-sonner";

  type Props = { trip: Trip; segment: Segment; now: number; onchanged: () => Promise<void> | void };
  let { trip, segment, now, onchanged }: Props = $props();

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
  let focus = $state("");
  let changes = $state<{ startMove: (s: Segment) => void; startRemove: (s: Segment) => void } | null>(null);
  const edit = (s: Segment, field = "") => leave(() => { focus = field; form = draftOf(s, trip.costs.totals[0]?.currency); });
  async function saved(s: Segment) {
    form = null;
    toast.success("Saved");
    if (s.trip_id !== trip.id) { dropDrafts(); location.hash = `#trip/${s.trip_id}`; return; }
    await onchanged();
  }
  const actions = { onedit: edit, onmove: (s: Segment) => changes?.startMove(s), onremove: (s: Segment) => changes?.startRemove(s) };
</script>

{#if card}
  <section class="flex flex-col gap-3 rounded-booking bg-card p-4 phone:p-3.5" aria-label="Booking" data-testid="flight-booking">
    <h2 class="text-[17px] font-semibold tracking-tight">Booking</h2>
    <BookingDetails {card} {everyone} {now} {over} canChange={!done} {loyalty} changes={actions} {onchanged} withTimes={!over} datesShown timesShown={false} lounges={false} status={false} />
  </section>
{/if}

<Sheet bind:open={() => form !== null, (v) => { if (!v) form = null; }} title="Edit this booking">
  {#if form}<SegmentForm initial={form} {people} {focus} titled={false} oncancel={() => (form = null)} onsaved={saved} />{/if}
</Sheet>

<BookingChanges bind:this={changes} {trip}
  onmoved={(into) => { location.hash = `#trip/${into.id}`; }}
  onremoved={() => { dropDrafts(); location.hash = trip.segments.length === 1 && trip.auto ? "#trips" : `#trip/${trip.id}`; }} />
