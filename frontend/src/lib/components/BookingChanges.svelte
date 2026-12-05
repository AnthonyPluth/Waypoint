<script lang="ts">
  import { act } from "$lib/act";
  import type { Segment, Trip } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import { dropDrafts } from "$lib/drafts.svelte";
  import { dateLabel, headline } from "$lib/trips";
  import { toast } from "svelte-sonner";

  type Props = { trip: Trip; onmoved: (into: Trip) => void; onremoved: (segment: Segment) => Promise<void> | void };
  let { trip, onmoved, onremoved }: Props = $props();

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

  export const startMove = (s: Segment) => {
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
    onmoved(into);
  });

  let removing = $state<Segment | null>(null);
  let asking = $state(false);
  export const startRemove = (s: Segment) => { removing = s; asking = true; };
  const remove = (s: Segment) => act(async () => {
    await apiCall<"DELETE /api/segments/{id}">(`/api/segments/${s.id}`, { method: "DELETE" });
    toast.success("Removed");
    await onremoved(s);
  });
</script>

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
