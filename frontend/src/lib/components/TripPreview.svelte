<script lang="ts">
  import RouteReplayMapKit from "$lib/components/RouteReplayMapKit.svelte";
  import type { Maps } from "$lib/mapkit";
  import { NUMBER, RING } from "$lib/replay-mapkit";
  import { momentText, previewTitle, type Preview } from "$lib/route-replay";

  let { preview, maps, onready, onfailure }: { preview: Preview; maps: Maps; onready: () => void; onfailure: () => void } = $props();

  const WIDTH = 600;
  const HEIGHT = 420;
</script>

<div class="space-y-3">
  <div class="relative overflow-hidden rounded-2xl border border-border bg-map-sea" style="aspect-ratio: {WIDTH} / {HEIGHT}" data-testid="trip-map">
    <RouteReplayMapKit {maps} stops={preview.stops} width={WIDTH} height={HEIGHT} progress={1} playing={false} calm numbered roads={false}
      label="Map of the trip’s stops, numbered as in the list below" {onready} {onfailure} />
  </div>
  <ol class="text-sm" aria-label="Stops in order" data-testid="trip-stops">
    {#each preview.stops as stop, i (i)}
      <li class="relative flex gap-3 px-2 py-2">
        {#if i < preview.stops.length - 1}<span class="absolute -bottom-2 left-5 top-8 w-px -translate-x-1/2 bg-border" aria-hidden="true"></span>{/if}
        <span class={`z-10 shrink-0 ${NUMBER} ${RING[stop.kind]}`} aria-hidden="true">{i + 1}</span>
        <div class="min-w-0 pt-0.5">
          <p class="break-words font-medium text-foreground">{previewTitle(stop)}</p>
          {#if stop.moments.length}
            <dl class="mt-0.5 grid grid-cols-[5.25rem_1fr] gap-x-2 text-muted-foreground">
              {#each stop.moments as moment, k (k)}
                <dt>{moment.word}</dt>
                <dd class="tabular-nums text-foreground">{momentText(moment)}</dd>
              {/each}
            </dl>
          {/if}
        </div>
      </li>
    {/each}
  </ol>
  {#if preview.missing.length}<p class="px-2 text-sm break-words text-muted-foreground" data-testid="trip-map-missing">Not on the map: {preview.missing.join("; ")}</p>{/if}
</div>
