<script lang="ts">
  import { onDestroy } from "svelte";
  import { act, errMsg } from "$lib/act";
  import type { Segment, SegmentLounges } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { apiCall } from "$lib/contract";
  import { accessText, asOf, detailsText, hostOf } from "$lib/lounges";
  import { endAt } from "$lib/trips";

  let { segment }: { segment: Segment } = $props();

  const POLL = 3_000;
  const POLLS = 200;
  const AFTER = 6 * 3_600_000;

  let found = $state<SegmentLounges | null>(null);
  let problem = $state("");
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  const over = $derived(Date.now() > endAt(segment) + AFTER);
  const online = $derived(typeof navigator === "undefined" || navigator.onLine !== false);
  const shown = $derived(!over && online && segment.kind === "flight" && segment.status !== "cancelled");

  async function load(polls = 0): Promise<void> {
    const id = segment.id;
    try {
      const got = await apiCall<"GET /api/segments/{id}/lounges">(`/api/segments/${id}/lounges`);
      if (id !== segment.id) return;
      found = got;
      problem = "";
      if (got.airports.some((a) => a.refreshing) && polls < POLLS) timer = setTimeout(() => void load(polls + 1), POLL);
    } catch (err) {
      if (id === segment.id) problem = errMsg(err);
    }
  }

  $effect(() => {
    if (!shown) return;
    void segment.id;
    found = null;
    problem = "";
    void load();
    return () => clearTimeout(timer);
  });
  onDestroy(() => clearTimeout(timer));

  const refresh = (iata: string) => act(async () => {
    await apiCall<"POST /api/airports/{id}/lounges/refresh">(`/api/airports/${iata}/lounges/refresh`, { method: "POST", failed: "Couldn’t refresh the lounges" });
    clearTimeout(timer);
    await load();
  }, { busy: (on) => (busy = on) });

  const title = (role: "departure" | "connection", iata: string) => (role === "departure" ? `Lounges at ${iata}` : `Lounges at ${iata}, where you change`);
</script>

{#if shown && found?.enabled}
  {#each found.airports as airport (airport.iata)}
    {@const waiting = airport.refreshing}
    <section class="flex flex-col gap-2" aria-labelledby={`lounges-${segment.id}-${airport.iata}`} data-testid="lounges" data-airport={airport.iata}>
      <h3 id={`lounges-${segment.id}-${airport.iata}`} class="eyebrow text-muted-foreground">{title(airport.role, airport.iata)}</h3>
      {#if airport.lounges.length}
        <ul class="divide-y divide-border rounded-xl border border-border bg-surface-1">
          {#each airport.lounges as lounge, i (i)}
            {@const nearest = found.nearest !== null && airport.role === "departure" && lounge.name === found.nearest.name && lounge.terminal === found.nearest.terminal}
            <li class={`flex flex-col gap-0.5 px-3 py-2.5 ${lounge.accessible ? "" : "text-muted-foreground"}`}>
              <p class="flex flex-wrap items-baseline justify-between gap-x-3"><span class={lounge.accessible ? "font-medium" : ""}>{lounge.name}</span>
                {#if nearest}<span class="text-caption text-muted-foreground" data-nearest>Nearest to gate {found.gate} (approximate)</span>{/if}</p>
              <p class="text-caption text-muted-foreground">{detailsText(lounge)}</p>
              {#if lounge.location}<p class="text-caption text-muted-foreground">{lounge.location}</p>{/if}
              <p class={`text-caption ${lounge.accessible ? "text-foreground" : "text-muted-foreground"}`}>{accessText(lounge)}</p>
            </li>
          {/each}
        </ul>
      {:else if waiting}
        <p class="text-sm text-muted-foreground" role="status">Reading the lounges at {airport.iata}…</p>
      {:else if airport.fetched_at}
        <p class="text-sm text-muted-foreground">No lounges found at {airport.iata}.</p>
      {:else}
        <p class="text-sm text-muted-foreground">Lounges at {airport.iata} haven’t been read yet.</p>
      {/if}
      <div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 text-caption text-muted-foreground">
        <span class="min-w-0">
          {#if airport.fetched_at}As of {asOf(airport.fetched_at)}{#if airport.sources.length}. From{" "}{#each airport.sources.slice(0, 3) as url, k (url)}{k ? ", " : ""}<a class="underline underline-offset-2" href={url} target="_blank" rel="noopener noreferrer">{hostOf(url)}</a>{/each}{/if}. Read by AI from the web: check hours before you rely on them.{/if}
          {#if airport.failed}<span role="status"> The last try to read them failed.</span>{/if}
        </span>
        <Button variant="outline" size="sm" disabled={busy || waiting} onclick={() => refresh(airport.iata)}>{waiting ? "Refreshing…" : "Refresh lounges"}</Button>
      </div>
    </section>
  {/each}
{:else if shown && problem}
  <p class="text-caption text-muted-foreground" role="status" data-testid="lounges-problem">Lounges couldn’t be loaded. <button type="button" class="underline underline-offset-2" onclick={() => load()}>Try again</button></p>
{/if}
