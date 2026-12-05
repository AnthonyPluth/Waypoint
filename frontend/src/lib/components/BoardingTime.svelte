<script lang="ts">
  import PlaceTime from "$lib/components/PlaceTime.svelte";
  import { dayLabel, zoneLabel } from "$lib/trips";

  type Props = { local: string; zone: string; unknown?: boolean; shift?: number; shiftWords?: string; align?: "start" | "end"; label?: string };
  let { local, zone, unknown = false, shift = 0, shiftWords = "", align = "start", label = "" }: Props = $props();

  const words = $derived(zoneLabel(zone, local));
  const shiftText = $derived(`${shift > 0 ? "+" : "−"}${Math.abs(shift)}`);
</script>

<div class={`min-w-0 ${align === "end" ? "text-right" : ""}`}>
  {#if label}<p class="eyebrow mb-1">{label}</p>{/if}
  <p class={`flex items-baseline gap-2 ${align === "end" ? "justify-end" : ""}`}>
    {#if unknown}
      <span class="text-sm text-muted-foreground">Time not recorded</span>
    {:else}
      <span class="mono text-title font-medium"><PlaceTime {local} /></span>
      {#if shift}<span class="rounded-full bg-signal-soft px-2 py-0.5 text-xs font-semibold text-signal-ink" data-day-shift><span aria-hidden="true">{shiftText}</span><span class="sr-only">, {shiftWords}</span></span>{/if}
    {/if}
  </p>
  <p class="mt-1 text-sm text-muted-foreground">{dayLabel(local)}</p>
  {#if !unknown && words}<p class="text-sm text-muted-foreground">{words}</p>{/if}
</div>
