<script lang="ts">
  import type { Lounge, Segment } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import { flightStatus, statusFor } from "$lib/flightstatus.svelte";
  import { gatesText, networkLabel } from "$lib/lounges";
  import { endAt } from "$lib/trips";

  let { segment, class: cls = "" }: { segment: Segment; class?: string } = $props();

  let near = $state<Lounge | null>(null);
  let gate = $state<string | null>(null);

  const known = $derived(flightStatus.list?.enabled === true ? (statusFor(segment.id)?.dep_gate ?? null) : null);
  const online = $derived(typeof navigator === "undefined" || navigator.onLine !== false);

  $effect(() => {
    const id = segment.id;
    const forGate = known;
    void statusFor(id)?.fetched_at;
    if (!forGate || !online || Date.now() > endAt(segment)) { near = null; gate = null; return; }
    let current = true;
    apiCall<"GET /api/segments/{id}/lounges">(`/api/segments/${id}/lounges`)
      .then((got) => { if (current) { near = got.nearest; gate = got.nearest ? got.gate : null; } })
      .catch(() => { if (current) { near = null; gate = null; } });
    return () => { current = false; };
  });
</script>

{#if near}
  <a class={`flex min-h-11 items-center justify-between gap-3 text-sm text-muted-foreground ${cls}`} href={`#trip/${segment.trip_id}?segment=${segment.id}`} data-testid="lounge-near">
    <span class="min-w-0">
      <span class="eyebrow block">Nearest lounge to gate {gate} (approximate)</span>
      <span class="block truncate font-medium text-foreground">{near.name}</span>
      <span class="block truncate text-caption">{[near.terminal ? `Terminal ${near.terminal}` : "", near.gates.length ? `gates ${gatesText(near.gates)}` : "", near.via.map(networkLabel).join(", ")].filter(Boolean).join(" · ")}</span>
    </span>
    <span class="shrink-0 underline underline-offset-2">All lounges</span>
  </a>
{/if}
