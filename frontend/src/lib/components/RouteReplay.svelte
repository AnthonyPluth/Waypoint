<script lang="ts">
  import { tick, untrack } from "svelte";
  import type { Trip, TripPlaces } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import RouteReplayMap from "$lib/components/RouteReplayMap.svelte";
  import TripPreview from "$lib/components/TripPreview.svelte";
  import { app } from "$lib/app.svelte";
  import { loadMapkit, type Maps } from "$lib/mapkit";
  import { previewOf, stopsOf, worthMapping, worthPreviewing } from "$lib/route-replay";
  import { dayIn, viewerZone } from "$lib/trips";

  let { trip, now, shown = true, stopList = true, onstops, compact = false, onreplay = null, onended = null, wrapClass = "", wrapId = undefined, fallbackFocus = null, onmap, preview = false, onslot }: { trip: Trip; now: number; shown?: boolean; stopList?: boolean; onstops?: (count: number) => void; compact?: boolean; onreplay?: (() => void) | null; onended?: (() => void) | null; wrapClass?: string; wrapId?: string; fallbackFocus?: (() => HTMLElement | null) | null; onmap?: (showing: boolean) => void; preview?: boolean; onslot?: (taken: boolean) => void } = $props();

  let places = $state<TripPlaces | null>(null);

  const today = $derived(dayIn(now, viewerZone()));
  const eligible = $derived(preview ? app.state?.mapkit === true && worthPreviewing(trip, today) : worthMapping(trip, today));
  const previewed = $derived(preview && eligible && places ? previewOf(trip, places) : null);
  const stops = $derived(previewed ? previewed.stops : eligible && places ? stopsOf(trip, places) : []);
  const year = $derived(Number(today.slice(0, 4)));
  let connected = $state(typeof navigator === "undefined" || navigator.onLine !== false);
  $effect(() => {
    const set = () => {
      const held = holdsFocus();
      connected = navigator.onLine !== false;
      if (held && !connected) void restoreFocus();
    };
    set();
    window.addEventListener("online", set);
    window.addEventListener("offline", set);
    return () => { window.removeEventListener("online", set); window.removeEventListener("offline", set); };
  });
  const online = $derived(!app.offline && connected);
  const wanted = $derived(app.state?.mapkit === true && online && stops.length >= 1);

  let maps = $state<Maps | null | undefined>(undefined);
  let appeared = $state(false);
  let lost = $state(false);
  let section = $state<HTMLElement | null>(null);

  const available = $derived(maps != null && !lost);

  $effect(() => {
    const count = wanted && maps != null && !lost ? stops.length : 0;
    untrack(() => onstops?.(count));
  });

  $effect(() => {
    const on = shown && wanted && available && maps != null;
    untrack(() => onmap?.(on));
  });

  const slot = $derived(shown && wanted && !!(maps || lost));
  $effect(() => {
    const taken = slot;
    untrack(() => onslot?.(taken));
  });

  $effect(() => {
    const session = maps;
    if (!session || lost) return;
    return session.onFailure(() => void failed());
  });

  let askedFor: number | null = null;
  $effect(() => {
    const id = trip.id;
    if (!wanted) {
      askedFor = null;
      untrack(() => { maps = undefined; appeared = false; lost = false; });
      return;
    }
    if (askedFor === id) return;
    askedFor = id;
    untrack(() => { maps = undefined; appeared = false; lost = false; });
    loadMapkit().then((found) => { if (askedFor === id) maps = found && !found.failed() ? found : null; });
  });

  const holdsFocus = () => {
    const active = document.activeElement;
    return (!!section && section.contains(active)) || (!!wrapId && active?.getAttribute("aria-controls") === wrapId);
  };
  async function restoreFocus() {
    await tick();
    fallbackFocus?.()?.focus();
  }

  async function failed() {
    if (lost) return;
    const inside = holdsFocus();
    if (!appeared) {
      maps = null;
      if (inside) await restoreFocus();
      return;
    }
    lost = true;
    appeared = false;
    if (inside) await restoreFocus();
  }

  let latest = 0;
  let placesFor = 0;
  $effect(() => {
    const mine = ++latest;
    const id = trip.id;
    void trip.segments;
    if (!eligible || id !== placesFor) places = null;
    if (!eligible) return;
    placesFor = id;
    apiCall<"GET /api/trips/{id}/places">(`/api/trips/${id}/places`).then(
      (found) => { if (mine === latest && Array.isArray(found?.airports) && Array.isArray(found?.cities)) places = found; },
      () => { if (mine === latest) places = null; },
    );
  });
</script>

{#if slot}
  <div id={wrapId} class={wrapClass || undefined}>
    {#if available && maps && previewed}
      <section bind:this={section} aria-labelledby="trip-map-title">
        <h2 id="trip-map-title" class="eyebrow mb-3">Trip map</h2>
        {#key trip.id}<TripPreview preview={previewed} {maps} onready={() => { appeared = true; }} onfailure={() => void failed()} />{/key}
      </section>
    {:else if available && maps}
      <section bind:this={section} class={compact ? "" : "mb-6"} aria-label="Route replay">
        {#key trip.id}<RouteReplayMap {stops} {year} tripId={trip.id} autoplay={true} still={compact ? true : null} {compact} {onreplay} {onended} {maps} {stopList} onready={() => { appeared = true; }} onfailure={() => void failed()} />{/key}
      </section>
    {/if}
    <p role="status" aria-live="polite" class={lost ? "rounded-[14px] border border-dashed border-border px-3.5 py-3 text-sm text-muted-foreground" : "sr-only"}>{lost ? "The map couldn’t load" : ""}</p>
  </div>
{/if}
