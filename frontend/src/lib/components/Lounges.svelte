<script lang="ts">
  import { onDestroy } from "svelte";
  import { errMsg } from "$lib/act";
  import type { Lounge, Segment, SegmentLounges } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import { Button } from "$lib/components/ui/button";
  import LoungeCorrection from "$lib/components/LoungeCorrection.svelte";
  import Building2 from "@lucide/svelte/icons/building-2";
  import Pencil from "@lucide/svelte/icons/pencil";
  import QrCode from "@lucide/svelte/icons/qr-code";
  import ShieldAlert from "@lucide/svelte/icons/shield-alert";
  import Ticket from "@lucide/svelte/icons/ticket";
  import { statusFor } from "$lib/flightstatus.svelte";
  import { accessText, CORRECTED_LABEL, detailsText, failureText, otherTerminalLabel, PRIORITY_PASS_CARD_URL, SECURITY_AGAIN_LABEL } from "$lib/lounges";
  import { isMobile } from "$lib/platform";
  import { endAt, startAt } from "$lib/trips";

  let { segment }: { segment: Segment } = $props();

  const POLL = 3_000;
  const POLLS = 200;
  const AFTER = 6 * 3_600_000;

  let found = $state<SegmentLounges | null>(null);
  let problem = $state("");
  let wasEnabled = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let cutoff: ReturnType<typeof setTimeout> | undefined;
  let latest = 0;
  let correcting = $state<{ iata: string; lounge: Lounge } | null>(null);
  let correctOpen = $state(false);

  const over = $derived(Date.now() > endAt(segment) + AFTER);
  const online = $derived(typeof navigator === "undefined" || navigator.onLine !== false);
  const shown = $derived(!over && online && segment.kind === "flight" && segment.status !== "cancelled");

  async function load(polls = 0): Promise<void> {
    const id = segment.id;
    const mine = ++latest;
    try {
      const got = await apiCall<"GET /api/segments/{id}/lounges">(`/api/segments/${id}/lounges`);
      if (id !== segment.id || mine !== latest) return;
      found = got;
      wasEnabled = got.enabled;
      problem = "";
      if (got.airports.some((a) => a.refreshing) && polls < POLLS) timer = setTimeout(() => void load(polls + 1), POLL);
    } catch (err) {
      if (id === segment.id && mine === latest) { found = null; problem = errMsg(err); }
    }
  }

  $effect(() => {
    void segment.id;
    found = null;
    problem = "";
  });
  $effect(() => {
    if (!shown) return;
    void segment.id;
    void statusFor(segment.id)?.fetched_at;
    void load();
    const wait = startAt(segment) - Date.now() + 1_000;
    if (wait > 0 && wait < 2 ** 31) cutoff = setTimeout(() => void load(), wait);
    return () => { clearTimeout(timer); clearTimeout(cutoff); };
  });
  onDestroy(() => { clearTimeout(timer); clearTimeout(cutoff); });

  const correct = (iata: string, lounge: Lounge) => { correcting = { iata, lounge }; correctOpen = true; };

  const mobile = $derived(isMobile());
  const boardingHref = $derived(segment.links.boarding);
  const boardingCaption = $derived(segment.links.boarding_by ? `From ${segment.links.boarding_by}` : mobile ? `In the ${segment.provider ?? "airline"} app` : `On the ${segment.provider ?? "airline"} site`);

  const title = (role: "departure" | "connection", iata: string) => (role === "departure" ? `Lounges at ${iata}` : `Lounges at ${iata}, where you change`);
</script>

{#snippet actions(boarding: string | null, card: boolean)}
  {#if boarding || card}
    <div class="grid grid-cols-2 gap-2" data-testid="lounge-actions">
      {#if boarding}
        <a href={boarding} target="_blank" rel="noopener noreferrer" class="flex min-h-11 items-center gap-2.5 rounded-xl bg-action px-3 py-2 text-action-foreground transition-colors hover:bg-action/90 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <Ticket class="size-5 shrink-0" aria-hidden="true" />
          <span class="flex min-w-0 flex-col"><span class="text-sm font-semibold">Boarding pass</span><span class="text-caption">{boardingCaption}</span></span>
        </a>
      {/if}
      {#if card}
        <a href={PRIORITY_PASS_CARD_URL} class="flex min-h-11 items-center gap-2.5 rounded-xl bg-secondary px-3 py-2 text-secondary-foreground transition-colors hover:bg-secondary/80 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <QrCode class="size-5 shrink-0" aria-hidden="true" />
          <span class="flex min-w-0 flex-col"><span class="text-sm font-semibold">Priority Pass card</span><span class="truncate text-caption text-muted-foreground">In the Priority Pass app</span></span>
        </a>
      {/if}
    </div>
  {/if}
{/snippet}

{#if shown && found?.enabled}
  {@const leading = found.airports.find((a) => a.role === "departure") ?? found.airports[0]}
  {#each found.airports as airport (airport.iata)}
    {@const waiting = airport.refreshing}
    <section class="flex flex-col gap-2" aria-labelledby={`lounges-${segment.id}-${airport.iata}`} data-testid="lounges" data-airport={airport.iata}>
      <h3 id={`lounges-${segment.id}-${airport.iata}`} class="eyebrow text-muted-foreground">{title(airport.role, airport.iata)}</h3>
      {#if airport === leading}{@render actions(boardingHref, mobile && found.priority_pass)}{/if}
      {#snippet rows(list: Lounge[])}
        <ul class="divide-y divide-border rounded-xl border border-border bg-surface-1">
          {#each list as lounge, i (i)}
            {@const nearest = found?.nearest != null && airport.role === "departure" && lounge.name === found.nearest.name && lounge.terminal === found.nearest.terminal}
            <li class={`relative flex flex-col gap-0.5 px-3 py-2.5 ${lounge.accessible ? "" : "text-muted-foreground"}`}>
              <p class="flex flex-wrap items-baseline justify-between gap-x-3"><span class="flex items-center gap-1.5"><span class={lounge.accessible ? "font-medium" : ""}>{lounge.name}</span>
                  {#if lounge.other_terminal}<span role="img" title={otherTerminalLabel(lounge)} aria-label={otherTerminalLabel(lounge)} class="text-muted-foreground" data-icon="other-terminal"><Building2 class="size-4" aria-hidden="true" /></span>{/if}
                  {#if lounge.security_again}<span role="img" title={SECURITY_AGAIN_LABEL} aria-label={SECURITY_AGAIN_LABEL} class="text-muted-foreground" data-icon="security-again"><ShieldAlert class="size-4" aria-hidden="true" /></span>{/if}</span>
                {#if nearest}<span class="text-caption text-muted-foreground" data-nearest>Nearest to gate {found?.gate} (approximate)</span>{/if}</p>
              <p class="text-caption text-muted-foreground">{detailsText(lounge)}</p>
              {#if lounge.location}<p class="text-caption text-muted-foreground">{lounge.location}</p>{/if}
              <div class="pr-9">
                <p class={`text-caption ${lounge.accessible ? "text-foreground" : "text-muted-foreground"}`}>{accessText(lounge)}</p>
                {#if lounge.corrected}<p class="text-caption text-muted-foreground" data-corrected>{CORRECTED_LABEL}</p>{/if}
              </div>
              <Button variant="ghost" size="icon" class="absolute bottom-0 right-0 size-11 rounded-br-xl rounded-tl-xl text-muted-foreground" aria-label={`Correct access for ${lounge.name}`} title="Correct access" onclick={() => correct(airport.iata, lounge)}><Pencil class="size-4" aria-hidden="true" /></Button>
            </li>
          {/each}
        </ul>
      {/snippet}
      {#if airport.lounges.length}
        {@const usable = airport.lounges.filter((l) => l.accessible)}
        {@const others = airport.lounges.filter((l) => !l.accessible)}
        {#if usable.length}{@render rows(usable)}{/if}
        {#if others.length && usable.length}
          <details class="text-sm" data-testid="other-lounges">
            <summary class="cursor-pointer py-1 text-muted-foreground">{others.length} other {others.length === 1 ? "lounge" : "lounges"}</summary>
            <div class="mt-1">{@render rows(others)}</div>
          </details>
        {:else if others.length}
          {@render rows(others)}
        {/if}
      {:else if waiting}
        <p class="text-sm text-muted-foreground" role="status">Reading the lounges at {airport.iata}…</p>
      {:else if airport.fetched_at}
        <p class="text-sm text-muted-foreground">No lounges found at {airport.iata}.</p>
      {:else}
        <p class="text-sm text-muted-foreground">Lounges at {airport.iata} haven’t been read yet.</p>
      {/if}
      {#if airport.failed}
        <p class="text-caption text-muted-foreground" role="status">The last try to read them failed.{#if airport.failure}{" "}{failureText(airport.failure)}{/if}</p>
      {/if}
    </section>
  {/each}
  {#if !leading}{@render actions(boardingHref, false)}{/if}
  {#if correcting}<LoungeCorrection bind:open={correctOpen} iata={correcting.iata} lounge={correcting.lounge} onchanged={() => load()} />{/if}
{:else if shown && problem && wasEnabled}
  <p class="text-caption text-muted-foreground" role="status" data-testid="lounges-problem">Lounges couldn’t be loaded. <button type="button" class="underline underline-offset-2" onclick={() => load()}>Try again</button></p>
{/if}
