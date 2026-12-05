<script lang="ts">
  import { onDestroy } from "svelte";
  import { errMsg } from "$lib/act";
  import type { Segment, SegmentLounges } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import QrCode from "@lucide/svelte/icons/qr-code";
  import Ticket from "@lucide/svelte/icons/ticket";
  import { accessText, asOf, detailsText, failureText, hasPriorityPass, hostOf, PRIORITY_PASS_CARD_URL } from "$lib/lounges";
  import { isMobile } from "$lib/platform";
  import { endAt, vendorLink } from "$lib/trips";

  let { segment }: { segment: Segment } = $props();

  const POLL = 3_000;
  const POLLS = 200;
  const AFTER = 6 * 3_600_000;

  let found = $state<SegmentLounges | null>(null);
  let problem = $state("");
  let wasEnabled = $state(false);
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
      wasEnabled = got.enabled;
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

  const mobile = $derived(isMobile());
  const boardingHref = $derived(segment.links.app ?? segment.manage_url ?? vendorLink(segment, mobile)?.href ?? null);
  const boardingCaption = $derived(mobile ? `In the ${segment.provider ?? "airline"} app` : `On the ${segment.provider ?? "airline"} site`);

  const title = (role: "departure" | "connection", iata: string) => (role === "departure" ? `Lounges at ${iata}` : `Lounges at ${iata}, where you change`);
</script>

{#if shown && found?.enabled}
  {#each found.airports as airport (airport.iata)}
    {@const waiting = airport.refreshing}
    <section class="flex flex-col gap-2" aria-labelledby={`lounges-${segment.id}-${airport.iata}`} data-testid="lounges" data-airport={airport.iata}>
      <h3 id={`lounges-${segment.id}-${airport.iata}`} class="eyebrow text-muted-foreground">{title(airport.role, airport.iata)}</h3>
      {#if airport.role === "departure" && (boardingHref || (mobile && hasPriorityPass(airport.lounges)))}
        <div class="grid grid-cols-2 gap-2" data-testid="lounge-actions">
          {#if boardingHref}
            <a href={boardingHref} target="_blank" rel="noopener noreferrer" class="flex min-h-11 items-center gap-2.5 rounded-xl bg-action px-3 py-2 text-action-foreground transition-colors hover:bg-action/90 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
              <Ticket class="size-5 shrink-0" aria-hidden="true" />
              <span class="flex min-w-0 flex-col"><span class="text-sm font-semibold">Boarding pass</span><span class="text-caption">{boardingCaption}</span></span>
            </a>
          {/if}
          {#if mobile && hasPriorityPass(airport.lounges)}
            <a href={PRIORITY_PASS_CARD_URL} class="flex min-h-11 items-center gap-2.5 rounded-xl bg-secondary px-3 py-2 text-secondary-foreground transition-colors hover:bg-secondary/80 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
              <QrCode class="size-5 shrink-0" aria-hidden="true" />
              <span class="flex min-w-0 flex-col"><span class="text-sm font-semibold">Priority Pass card</span><span class="truncate text-caption text-muted-foreground">In the Priority Pass app</span></span>
            </a>
          {/if}
        </div>
      {/if}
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
      <p class="text-caption text-muted-foreground">
        {#if airport.fetched_at}As of {asOf(airport.fetched_at)}{#if airport.sources.length}. From{" "}{#each airport.sources.slice(0, 3) as url, k (url)}{k ? ", " : ""}<a class="underline underline-offset-2" href={url} target="_blank" rel="noopener noreferrer">{hostOf(url)}</a>{/each}{/if}. Read by AI from the web: check hours before you rely on them.{/if}
        {#if airport.failed}<span role="status"> The last try to read them failed.{#if airport.failure}{" "}{failureText(airport.failure)}{/if}</span>{/if}
      </p>
    </section>
  {/each}
{:else if shown && problem && wasEnabled}
  <p class="text-caption text-muted-foreground" role="status" data-testid="lounges-problem">Lounges couldn’t be loaded. <button type="button" class="underline underline-offset-2" onclick={() => load()}>Try again</button></p>
{/if}
