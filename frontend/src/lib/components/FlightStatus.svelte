<script lang="ts">
  import type { Segment } from "$lib/api-types";
  import StatusChip from "$lib/components/StatusChip.svelte";
  import { flightStatus, statusFor } from "$lib/flightstatus.svelte";
  import { liveChip } from "$lib/status";
  import { LANDED_SEEN_BY_A_PHONE, clock, dayShift } from "$lib/trips";

  let { segment }: { segment: Segment } = $props();

  const list = $derived(flightStatus.list);
  const s = $derived(statusFor(segment.id));
  const asOf = (t: string) => new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(t));

  const clockOf = (local: string | null) => (local ? clock(local) : "");
  const shift = (local: string | null, booked: string | null) => { const d = dayShift(booked, local); return d ? ` (${d})` : ""; };

  const where = (terminal: string | null, gate: string | null) =>
    [terminal && `Terminal ${terminal}`, gate && `Gate ${gate}`].filter(Boolean).join(" · ");

  function pausedText(p: NonNullable<typeof list>["paused"]): string {
    if (!p) return "";
    const until = new Date(p.until);
    if (p.reason === "limit") return `Live status paused until ${until.toLocaleDateString(undefined, { month: "short", day: "numeric" })} (monthly limit)`;
    const time = asOf(p.until);
    return `Live status paused until ${time} (${p.reason === "rate" ? "rate limit" : "RapidAPI didn’t accept the key"})`;
  }

</script>

{#if list?.enabled && (s || list.paused)}
  <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm" data-testid="flight-status">
    {#if s}
      <StatusChip chip={liveChip(s)} small />
      <span class="min-w-0 text-muted-foreground">
        {#if s.state === "landed" && s.seen_by_phone}
          {LANDED_SEEN_BY_A_PHONE}
        {:else if s.state === "landed"}
          Landed {clockOf(s.arr_actual ?? s.arr_estimated)}{shift(s.arr_actual ?? s.arr_estimated, s.arr_scheduled)}
        {:else if s.state === "cancelled"}
          Booked {clockOf(s.dep_scheduled)}
        {:else if s.dep_actual ?? s.dep_estimated}
          {s.dep_actual ? "Left" : "Now"} {clockOf(s.dep_actual ?? s.dep_estimated)}{shift(s.dep_actual ?? s.dep_estimated, s.dep_scheduled)}
          <span class="whitespace-nowrap">(booked {clockOf(s.dep_scheduled)})</span>
        {:else}
          Booked {clockOf(s.dep_scheduled)}
        {/if}
      </span>
      {#if where(s.dep_terminal, s.dep_gate)}<span class="font-medium">{where(s.dep_terminal, s.dep_gate)}</span>{/if}
      {#if s.state !== "landed" && s.arr_estimated && s.arr_scheduled && s.arr_estimated !== s.arr_scheduled}
        <span class="text-muted-foreground">Arrives {clockOf(s.arr_estimated)}{shift(s.arr_estimated, s.arr_scheduled)}</span>
      {/if}
      {#if where(s.arr_terminal, s.arr_gate)}<span class="text-muted-foreground">Arrival {where(s.arr_terminal, s.arr_gate).toLowerCase()}</span>{/if}
      {#if s.arr_baggage && s.state !== "diverted" && s.state !== "cancelled"}<span class="font-medium" data-baggage>Baggage claim {s.arr_baggage}</span>{/if}
      <span class="text-xs text-muted-foreground">as of {asOf(s.fetched_at)}</span>
    {/if}
    {#if list.paused}
      <span class="text-muted-foreground" role="status">{pausedText(list.paused)}</span>
    {/if}
  </div>
{/if}
