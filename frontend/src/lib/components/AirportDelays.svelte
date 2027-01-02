<script lang="ts">
  import { clockWords, delayWords, KEPT_FOR } from "$lib/airportdelays";
  import type { FlightDelays, Segment } from "$lib/api-types";
  import { app } from "$lib/app.svelte";
  import { apiCall } from "$lib/contract";
  import { flightStatus, LIVE_EVERY, liveFlight } from "$lib/flightstatus.svelte";

  let { segment, now }: { segment: Segment; now: number } = $props();

  let found = $state<FlightDelays | null>(null);
  let latest = 0;

  const id = $derived(segment.id);
  const following = $derived(flightStatus.list?.enabled === true && !app.sessionExpired && liveFlight(segment, now));
  const shown = $derived(found !== null && now - Date.parse(found.as_of) < KEPT_FOR ? found : null);

  async function load(flight: number): Promise<void> {
    const mine = ++latest;
    let got: FlightDelays | null;
    try { got = (await apiCall<"GET /api/airport-delays">("/api/airport-delays", { background: true })).flights.find((f) => f.segment_id === flight) ?? null; }
    catch { got = null; }
    if (mine === latest) found = got;
  }

  $effect(() => {
    const flight = id;
    if (!following) return;
    const reread = () => { if (document.visibilityState !== "hidden") void load(flight); };
    reread();
    const timer = setInterval(reread, LIVE_EVERY);
    document.addEventListener("visibilitychange", reread);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", reread);
      latest += 1;
      found = null;
    };
  });
</script>

{#if shown}
  <section aria-label="Airport delays" class="flex flex-col gap-1.5 rounded-[18px] border border-border bg-card px-3.5 py-3 desktop:px-[18px]" data-testid="airport-delays">
    <ul role="list" class="flex flex-col gap-1.5">
      {#each shown.delays as delay, i (i)}<li class="text-sm">{delayWords(delay)}</li>{/each}
    </ul>
    <p class="text-[13px] text-muted-foreground">From the FAA, as of <time datetime={shown.as_of}>{clockWords(shown.as_of)}</time>. Your flight may not be affected.</p>
  </section>
{/if}
