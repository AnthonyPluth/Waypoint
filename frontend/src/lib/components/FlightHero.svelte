<script lang="ts">
  import type { Snippet } from "svelte";
  import ArrowRight from "@lucide/svelte/icons/arrow-right";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import Plane from "@lucide/svelte/icons/plane";
  import type { FlightStatusPause, Segment } from "$lib/api-types";
  import CopyCode from "$lib/components/CopyCode.svelte";
  import FlightArc from "$lib/components/FlightArc.svelte";
  import { pausedWords, type FlightCardView, type Stamp } from "$lib/flightcard";
  import { heroView } from "$lib/flighthero";
  import { flightDuration } from "$lib/flight-duration";
  import { headline, untimed } from "$lib/trips";

  type Props = {
    segment: Segment; view: FlightCardView; cities: Record<string, string>; now: number; paused?: FlightStatusPause | null; href?: string; linkLabel: string;
    highlight?: boolean; level?: 2 | 3; travellers?: boolean; codes?: string[]; ondetail?: (from: HTMLElement) => void; detailOpen?: boolean; detailId?: string; detail?: Snippet; footer?: Snippet;
  };
  let { segment, view, cities, now, paused = null, href, linkLabel, highlight = false, level = 2, travellers = false, codes = [], ondetail, detailOpen, detailId, detail, footer }: Props = $props();

  const hero = $derived(heroView(view, segment, (code) => cities[code] || code, now, travellers));
  const length = $derived(untimed(segment) || segment.status === "cancelled" ? null : flightDuration(segment.start_local, segment.start_zone, segment.end_local, segment.end_zone));
  const TONE = { primary: "text-primary", success: "text-success", signal: "text-signal-ink" } as const;
  const ALIGN = ["text-left", "text-center", "text-right"] as const;
</script>

{#snippet when(t: Stamp, side: "origin" | "destination")}
  <span class={`mt-1.5 flex flex-col font-mono text-[15px] font-semibold tabular-nums @[32rem]:text-[17px] ${side === "destination" ? "items-end text-right" : ""} ${t.tone === "late" ? "text-signal-ink" : t.tone === "gone" ? "font-medium text-label line-through" : ""}`} data-when={side}>
    {#if t.original}<s class="block text-xs font-medium leading-[1.2] text-label"><span class="sr-only">Originally{" "}</span>{t.original.toUpperCase()}</s>{/if}
    <span><time datetime={t.local}>{t.time.toUpperCase()}</time>{#if t.later}<span class="ml-1 text-xs font-medium text-label" data-later>{t.later}<span class="sr-only">, {t.laterWords}</span></span>{/if}</span>
  </span>
  {#if t.zoneName}<span class="font-mono text-[11px] tracking-[0.04em] text-label" data-zone={side}>{t.zoneName}</span>{/if}
{/snippet}

<article class="@container relative flex scroll-mt-20 flex-col rounded-hero bg-card p-5 @[32rem]:p-6" class:ring-2={highlight} class:ring-ring={highlight} aria-label={view.name} data-kind="flight" data-state={view.state} data-progress={view.progress ?? undefined} data-hero>
  <svelte:element this={`h${level}`} class="sr-only">{headline(segment)}</svelte:element>
  {#if href}<a {href} class="absolute inset-0 z-[1] rounded-hero outline-none focus-visible:ring-[3px] focus-visible:ring-ring/60" aria-label={linkLabel} data-live-link></a>{/if}

  <div class="flex min-h-6 items-center justify-between gap-3 text-sm">
    <span class="min-w-0 truncate font-semibold text-muted-foreground" data-carrier>{hero.carrierLine}</span>
    {#if hero.top}
      <span class={`inline-flex flex-none items-center gap-1.5 font-bold ${hero.top.pill ? "rounded-full bg-signal px-2.5 py-1 text-xs uppercase tracking-[0.04em] text-signal-foreground" : TONE[hero.top.tone]}`} data-top data-tone={hero.top.tone}>
        {#if hero.top.dot}<i class="size-2 rounded-full bg-primary shadow-[0_0_0_4px_color-mix(in_srgb,var(--primary)_25%,transparent)]" aria-hidden="true"></i>{/if}{#if hero.top.plane}<Plane class="size-4" aria-hidden="true" />{/if}{hero.top.text}
      </span>
    {/if}
  </div>

  <p class="mt-3 text-[22px] font-semibold leading-tight tracking-tight" data-sentence>{hero.sentence}</p>
  <p class="mt-1 text-[17px] font-medium text-muted-foreground" data-big>{#if hero.bigTime}{hero.big.slice(0, hero.big.length - hero.bigTime.length)}<span class="mt-1 block text-[52px] font-semibold leading-none tracking-tight text-foreground">{hero.bigTime}</span>{:else}<span class="text-[34px] font-semibold text-foreground">{hero.big}</span>{/if}</p>
  <p class="mt-2 text-sm text-muted-foreground @[32rem]:text-[15px]" data-quiet>
    {#if hero.quiet.late}<span class="font-semibold text-signal-ink">{hero.quiet.late}</span>{#if hero.quiet.struck}{" · was "}<s class="font-mono text-label"><span class="sr-only">Originally{" "}</span>{hero.quiet.struck}</s>{/if}{/if}
    {#if hero.quiet.text}<span data-updated={hero.quiet.text.startsWith("Updated") ? "" : undefined}>{hero.quiet.text}</span>{/if}
    {#if hero.quiet.onTime}<span class="font-semibold text-success" data-on-time>{" · on time"}</span>{/if}
  </p>

  <div class="mt-5 grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-2">
    <div class="flex min-w-[74px] flex-col gap-[3px]">
      <b class={`font-mono text-airport @[32rem]:text-airport-lg tabular-nums ${hero.cancelled ? "text-label" : ""}`} data-code="origin">{hero.route.origin}</b>
      {@render when(hero.route.depart, "origin")}
    </div>
    <div class={`min-w-0 ${hero.underway && hero.arc.progress !== null ? "pt-1" : "pt-4"}`}>
      {#if hero.underway && hero.arc.progress !== null}<div role="img" aria-label="Flight progress" data-tracker data-progress={hero.arc.progress}><FlightArc progress={hero.arc.progress} hero landed={hero.landed} /></div>{:else}<ArrowRight class="mx-auto size-5 text-label" aria-hidden="true" />{/if}
      {#if length}<p class="mt-1.5 text-center text-xs font-medium tabular-nums text-muted-foreground" data-duration><span class="sr-only">Flight time</span>{" "}{length}</p>{/if}
    </div>
    <div class="flex min-w-[74px] flex-col items-end gap-[3px] text-right">
      {#if hero.was}<span class="font-mono text-xs font-semibold text-label line-through" data-was><span class="sr-only">Booked for </span>{hero.was}</span>{/if}
      <b class={`font-mono text-airport @[32rem]:text-airport-lg tabular-nums ${hero.cancelled ? "text-label" : ""}`} data-code="destination">{hero.route.destination}</b>
      {#if hero.route.arrivalKnown}{@render when(hero.route.arrive, "destination")}{/if}
    </div>
  </div>

  {#if paused}<p class="mt-3 text-xs text-muted-foreground" role="status" data-paused>{pausedWords(paused)}</p>{/if}

  <dl class="mt-5 grid grid-cols-3 gap-2.5 border-t border-border pt-4" data-facts>
    {#each hero.facts as fact, i (fact.label)}
      <div class={`min-w-0 ${ALIGN[i]}`}>
        <dt class="whitespace-nowrap text-[11px] font-semibold uppercase tracking-[0.09em] text-label">{fact.label}</dt>
        {#if fact.value}
          <dd class={`mt-[3px] break-words text-fact @[32rem]:text-fact-lg ${fact.mono ? "font-mono" : ""}`}>{fact.value}</dd>
        {:else}
          <dd class="mt-[3px] text-fact font-medium text-label @[32rem]:text-fact-lg"><span aria-hidden="true">—</span><span class="sr-only">Not known yet</span></dd>
        {/if}
      </div>
    {/each}
  </dl>

  {#if codes.length}
    {@const unique = [...new Set(codes)]}
    <div class="relative z-10 mt-2" data-confirmation>
      <div class="flex min-h-11 items-center justify-between gap-4 border-t border-border py-2">
        <span class="shrink-0 text-[15px] text-muted-foreground">{unique.length > 1 ? "Confirmations" : "Confirmation"}</span>
        <span class="flex min-w-0 flex-col items-end">{#each unique as code (code)}<CopyCode {code} class="mono text-[15px] font-medium tracking-[0.04em]" />{/each}</span>
      </div>
    </div>
  {/if}

  {#if hero.nobody}<p class="mt-3.5 text-sm text-muted-foreground" data-nobody>Nobody is listed on this booking.</p>{/if}
  {#if hero.seats.length > 1 || hero.seats.some((s) => s.unmatched)}
    <ul class="mt-3.5 flex flex-wrap gap-x-4 gap-y-2" data-seats>
      {#each hero.seats as s, i (i)}
        <li class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground"><i class="grid size-6 place-items-center rounded-full bg-secondary text-[10px] font-bold not-italic text-secondary-foreground" aria-hidden="true">{s.initials}</i>{s.name}{#if s.seat}<span class="font-mono text-[15px] font-semibold text-foreground">{s.seat}</span>{/if}{#if s.unmatched}<span class="basis-full pl-8 text-xs text-muted-foreground" data-unmatched>Not matched to a person in <a class="relative z-10 underline" href="#people">People</a></span>{/if}</li>
      {/each}
    </ul>
  {/if}

  {#if ondetail}
    <button type="button" class="relative z-10 mt-3 flex min-h-11 w-full items-center justify-between gap-3 rounded-lg border-t border-border pt-2.5 text-left text-sm font-semibold text-muted-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/60" aria-expanded={detailOpen} aria-controls={detailOpen === undefined ? undefined : detailId} onclick={(e) => ondetail(e.currentTarget)} data-detail>
      Details{#if detailOpen === undefined}<ChevronRight class="size-4 flex-none text-label" aria-hidden="true" />{:else}<ChevronDown class={`size-4 flex-none text-label transition-transform motion-reduce:transition-none ${detailOpen ? "rotate-180" : ""}`} aria-hidden="true" />{/if}
    </button>
  {/if}

  {#if detailOpen !== undefined}
    <div id={detailId} role="region" aria-label="Booking detail" hidden={!detailOpen} class="relative z-10 mt-1">
      {#if detailOpen}{@render detail?.()}{/if}
    </div>
  {/if}

  {#if footer}<div class="relative z-10 mt-3 flex flex-col gap-3 border-t border-border pt-3">{@render footer()}</div>{/if}
</article>
