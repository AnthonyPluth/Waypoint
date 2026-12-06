<script lang="ts">
  import type { Snippet } from "svelte";
  import type { Segment } from "$lib/api-types";
  import AddressLink from "$lib/components/AddressLink.svelte";
  import CopyCode from "$lib/components/CopyCode.svelte";
  import KindTile from "$lib/components/KindTile.svelte";
  import PlaceTime from "$lib/components/PlaceTime.svelte";
  import ProgressLine from "$lib/components/ProgressLine.svelte";
  import StatusChip from "$lib/components/StatusChip.svelte";
  import { Badge } from "$lib/components/ui/badge";
  import { flightStatus, statusFor } from "$lib/flightstatus.svelte";
  import { segmentChips } from "$lib/status";
  import { clock, dayLabel, END_WORD, endAt, extraAddress, flightEvidence, flightProgress, headline, passHeadline, placeOf, routeProgress, seatsInOrder, START_WORD, startAt, timesDiffer, untimed, zoneLabel } from "$lib/trips";

  type Props = { segment: Segment; bookings?: Segment[]; now?: number; eyebrow?: string; tripName?: string; class?: string; href?: string; refresh?: Snippet; live?: Snippet; footer?: Snippet };
  let { segment: s, bookings = [s], now = Date.now(), eyebrow = "", tripName = "", class: cls = "", href, refresh, live: liveArea, footer }: Props = $props();

  const flight = $derived(s.kind === "flight");
  const cancelled = $derived(s.status === "cancelled");
  const unknown = $derived(untimed(s));
  const online = $derived(typeof navigator === "undefined" || navigator.onLine !== false);
  const status = $derived(flight && !cancelled && flightStatus.list?.enabled ? statusFor(s.id) : undefined);
  const chips = $derived(segmentChips(s.status, status, !!flightStatus.list?.enabled));
  const evidence = $derived(flight ? flightEvidence(status, now, online) : "scheduled");
  const grounded = $derived(cancelled || evidence === "landed" || evidence === "cancelled");
  const underway = $derived(!unknown && !grounded && startAt(s) <= now && now < endAt(s));
  const progress = $derived(flight ? flightProgress(s, now, status, online) : routeProgress(s, now));
  const phase = $derived(underway && !flight ? "end" : "start");
  const local = $derived(phase === "end" ? s.end_local : s.start_local);
  const zone = $derived(phase === "end" ? s.end_zone : s.start_zone);
  const place = $derived(zoneLabel(zone, local));
  const kindWord = $derived(phase === "end" ? END_WORD[s.kind] : START_WORD[s.kind]);
  const headlineText = $derived(passHeadline(s, now, status, online));
  const countdown = $derived(flight ? null : /^.*\sin\s(.+)$/.exec(headlineText));
  const bad = $derived(cancelled || evidence === "cancelled" || evidence === "diverted");
  const codes = $derived(bookings.filter((b, i) => b.confirmation && bookings.findIndex((o) => o.confirmation === b.confirmation) === i));
  const differ = $derived(bookings.length > 1 && timesDiffer(bookings));
  const seat = $derived(seatsInOrder(s.details.seat || s.travelers.map((t) => t.seat).filter(Boolean).join(", ")));

  type Fact = { label: string; value: string; address?: string; codes?: string[] };
  const street = (a: string) => a.split(/\s*\n\s*/).filter(Boolean).join(", ");
  const endTime = () => [when(s.end_local), s.end_zone !== s.start_zone ? zoneLabel(s.end_zone, s.end_local) : ""].filter(Boolean).join(" ");
  const when = (l: string) => `${dayLabel(l)}, ${clock(l)}`;
  const facts = $derived.by<Fact[]>(() => {
    const d = s.details;
    const out: (Fact | null)[] = [];
    if (codes.length) out.push({ label: codes.length > 1 ? "Confirmations" : "Confirmation", value: "", codes: codes.map((b) => b.confirmation ?? "") });
    if (flight) {
      out.push({ label: "Terminal", value: status?.dep_terminal || d.terminal || "" }, { label: "Gate", value: status?.dep_gate || "" }, { label: seat.includes(",") ? "Seats" : "Seat", value: seat }, { label: "Arrives", value: unknown ? "" : endTime() }, { label: "Baggage claim", value: status && status.state !== "diverted" && status.state !== "cancelled" ? status.arr_baggage || "" : "" });
    } else if (s.kind === "hotel") {
      if (d.address) out.push({ label: "Address", value: street(d.address), address: d.address.trim() });
      if (!unknown && phase === "start") out.push({ label: END_WORD.hotel, value: endTime() });
      if (d.room) out.push({ label: "Room", value: d.room });
    } else if (s.kind === "car") {
      const pick = extraAddress(s) ?? d.address ?? s.origin ?? "";
      out.push({ label: "Pick-up", value: pick ? placeOf(pick) : "", address: pick || undefined });
      if (!unknown) out.push({ label: "Return", value: `${s.destination ? `${s.destination}, ` : ""}${endTime()}` });
      if (d.car_class) out.push({ label: "Car", value: d.car_class });
    } else if (s.kind === "train") {
      out.push({ label: "Coach", value: d.coach ?? "" }, { label: seat.includes(",") ? "Seats" : "Seat", value: seat }, { label: "Arrives", value: unknown ? "" : endTime() });
    } else if (s.kind === "parking") {
      if (d.address) out.push({ label: "Address", value: street(d.address), address: d.address.trim() });
      if (!unknown && phase === "start") out.push({ label: "Leave by", value: endTime() });
      if (d.space_type) out.push({ label: "Space", value: d.space_type });
    } else if (s.kind === "cruise") {
      if (d.ship) out.push({ label: "Ship", value: d.ship });
      if (d.room) out.push({ label: "Cabin", value: d.room });
      if (!unknown && phase === "start") out.push({ label: END_WORD.cruise, value: endTime() });
    }
    return out.filter((f): f is Fact => !!f && (!!f.value || !!f.codes?.length));
  });
  const trackerLabel = $derived(flight ? `${s.origin ?? ""} to ${s.destination ?? ""}, under way` : `${START_WORD[s.kind]} to ${END_WORD[s.kind]}, under way`);
</script>

<section class={`relative max-w-[34rem] rounded-hero bg-card p-5 md:p-6 ${cls}`} class:opacity-80={cancelled} aria-label={headline(s)} data-next-booking data-kind={s.kind} data-progress={underway ? progress : undefined}>
  {#if href}<a {href} class="absolute inset-0 z-[1] rounded-hero outline-none focus-visible:ring-[3px] focus-visible:ring-ring/60" aria-label={`${headline(s)}, open flight`} data-live-link></a>{/if}
  {#if eyebrow || tripName}<p class="eyebrow sr-only"><span>{eyebrow}</span>{#if tripName}<span>{" · "}{tripName}</span>{/if}</p>{/if}
  <div class="flex items-center justify-between gap-3">
    <p class="flex min-w-0 items-center gap-2 text-[15px] font-medium text-muted-foreground"><KindTile kind={s.kind} size={28} decorative />{kindWord}</p>
    <div class="flex flex-wrap items-center justify-end gap-x-3 gap-y-1">
      {#if chips.booking}<StatusChip chip={chips.booking} small />{/if}
      {#if !liveArea && chips.live}<StatusChip chip={chips.live} small />{/if}
      {#if !unknown}
        {#key headlineText}<p class="countdown text-[15px] font-semibold" class:text-signal-ink={!bad} class:text-destructive={bad} data-countdown>
          {#if countdown}
            <span class="sr-only" data-headline>{headlineText}</span>
            <span aria-hidden="true">{`In ${countdown[1]}`}</span>
          {:else}
            <span data-headline>{headlineText}</span>
          {/if}
        </p>{/key}
      {/if}
      {#if refresh}<span class="relative z-10 -my-3 -mr-2.5 inline-flex">{@render refresh()}</span>{/if}
    </div>
  </div>

  <h2 class="mt-3 break-words text-[22px] font-semibold leading-tight tracking-tight" class:line-through={cancelled}>{headline(s)}</h2>

  {#if differ}
    <div class="mt-3 flex flex-col gap-1 text-sm">
      <span><Badge variant="secondary">Times differ between bookings</Badge></span>
      {#each bookings as b (b.id)}
        <span>{b.confirmation ? `${b.confirmation}: ` : ""}{START_WORD[b.kind].toLowerCase()} {dayLabel(b.start_local)}, <PlaceTime local={b.start_local} />, {END_WORD[b.kind].toLowerCase()} {dayLabel(b.end_local)}, <PlaceTime local={b.end_local} /></span>
      {/each}
    </div>
  {:else if unknown}
    <p class="mt-2 text-muted-foreground">{dayLabel(local)}, time not recorded</p>
  {:else}
    <p class="mt-2 text-[52px] font-semibold leading-none tracking-tight" class:line-through={cancelled} data-big><PlaceTime {local} /></p>
    <p class="mt-2 text-[15px] text-muted-foreground" data-when>{[dayLabel(local), place].filter(Boolean).join(" · ")}</p>
  {/if}

  {#if facts.length}
    <dl class="mt-4 flex flex-col divide-y divide-border" data-facts>
      {#each facts as f (f.label)}
        <div class="flex min-h-11 items-center justify-between gap-4 py-2">
          <dt class="shrink-0 text-[15px] text-muted-foreground">{f.label}</dt>
          <dd class={`min-w-0 break-words text-right text-[15px] font-medium ${f.codes ? "relative z-10 flex flex-col items-end" : ""}`}>
            {#if f.codes}{#each f.codes as code (code)}<CopyCode {code} class="mono text-[15px] tracking-[0.04em]" />{/each}
            {:else if f.address}<AddressLink address={f.address} text={f.value} />{:else}{f.value}{/if}
          </dd>
        </div>
      {/each}
    </dl>
  {/if}

  {#if underway && !differ}
    <div class="mt-4" data-under-way data-ship={s.kind === "cruise" ? "" : undefined}>
      <ProgressLine {progress} label={trackerLabel} />
      <div class="mt-1 flex justify-between text-[13px] text-muted-foreground">
        <span>{flight ? s.origin : START_WORD[s.kind]}</span><span>{flight ? s.destination : END_WORD[s.kind]}</span>
      </div>
    </div>
  {/if}

  {#if liveArea}<div class="relative z-10 mt-4">{@render liveArea()}</div>{/if}

  {#if footer}<div class="relative z-10 mt-4 flex flex-wrap items-center gap-2 phone:[&_a]:min-w-max! phone:[&_button]:min-w-max! phone:[&_a]:flex-1 phone:[&_button]:flex-1">{@render footer()}</div>{/if}
</section>
