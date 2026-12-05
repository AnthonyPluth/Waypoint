<script lang="ts">
  import type { Snippet } from "svelte";
  import type { Segment } from "$lib/api-types";
  import { app } from "$lib/app.svelte";
  import AvatarStack from "$lib/components/AvatarStack.svelte";
  import CopyCode from "$lib/components/CopyCode.svelte";
  import Lounges from "$lib/components/Lounges.svelte";
  import StatusChip from "$lib/components/StatusChip.svelte";
  import { OptionsMenu } from "$lib/components/ui/options-menu";
  import { legName, moreItems } from "$lib/booking-menu";
  import { emailNews } from "$lib/email-news";
  import { formatMoney } from "$lib/money";
  import { bookingChip } from "$lib/status";
  import { bookingSpan, bookingTravellers, clock, dayLabel, dayOf, dayShift, extraAddress, headline, seatsInOrder, showBookingTravellers, START_WORD, END_WORD, untimed, type Card, type TripTraveller } from "$lib/trips";

  type Props = {
    card: Card; everyone: TripTraveller[]; canChange: boolean; onedit: (segment: Segment) => void;
    onmove: (segment: Segment) => void; onremove: (segment: Segment) => void;
    above?: Snippet; below?: Snippet; footer?: Snippet; withTimes?: boolean; datesShown?: boolean; timesShown?: boolean; lounges?: boolean;
  };
  let { card, everyone, canChange, onedit, onmove, onremove, above, below, footer, withTimes = false, datesShown = false, timesShown = datesShown, lounges = true }: Props = $props();

  const MAX_FLIGHTS = 4;
  const loungeFlights = $derived.by(() => {
    const seen = new Set<string>();
    return card.segments.filter((s) => {
      if (s.kind !== "flight" || s.status === "cancelled") return false;
      const key = `${s.origin}|${s.destination}|${s.start_local}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }).slice(0, MAX_FLIGHTS);
  });

  type Row = { label: string; value?: string; lines?: boolean; strike?: boolean; address?: string; code?: string; codes?: string[]; people?: { id: number | null; name: string; notes: string[] }[] };

  const first = $derived(card.lead);
  const showCosts = $derived(app.state?.show_costs !== false);
  const cancelled = $derived(card.cancelled);

  const at = (s: Segment, local: string, place: string | null | undefined, dated: boolean, always = false): string => {
    const time = untimed(s) ? "time not recorded" : clock(local);
    const shift = local === s.end_local && (s.kind === "flight" || s.kind === "train") ? dayShift(s.start_local, s.end_local) : "";
    return [dated && (always || !datesShown) ? dayLabel(local) : "", time, shift, place].filter(Boolean).join(" · ");
  };

  function rowsOf(s: Segment): Row[] {
    const struck = s.status === "cancelled";
    const seat = seatsInOrder(s.details.seat || s.travelers.map((t) => t.seat).filter(Boolean).join(", "));
    const when = (label: string, value: string): Row => ({ label, value, lines: true, strike: struck });
    const dates = (): Row => ({ label: "Dates", value: datesShown ? "" : bookingSpan(s), strike: struck });
    const rows: Row[] = [];
    if (s.kind === "flight" || s.kind === "train") {
      const unnamed = seat.split(", ").filter((x) => x && !(shownTravellers && seatsNamed.has(x))).join(", ");
      if (!(timesShown && s.kind === "flight" && !untimed(s) && !untimed(first) && !card.timesDiffer)) rows.push(when(START_WORD[s.kind], at(s, s.start_local, s.origin, false)), when(END_WORD[s.kind], at(s, s.end_local, s.destination, false)));
      if (s.kind === "flight") rows.push({ label: "Terminal", value: s.details.terminal });
      rows.push({ label: "Seat", value: unnamed }, { label: "Cabin", value: s.details.cabin });
    } else if (s.kind === "hotel") {
      rows.push(dates(), ...(withTimes ? [when(START_WORD.hotel, at(s, s.start_local, null, true)), when(END_WORD.hotel, at(s, s.end_local, null, true))] : []), { label: "Address", value: s.details.address?.trim(), address: s.details.address?.trim() }, { label: "Room", value: s.details.room });
    } else if (s.kind === "car") {
      const pickup = extraAddress(s)?.trim();
      rows.push(when(START_WORD.car, at(s, s.start_local, s.origin, true)), when(END_WORD.car, at(s, s.end_local, s.destination, true)),
        { label: "Car", value: s.details.car_class }, { label: "Pick-up address", value: pickup, address: pickup });
    } else if (s.kind === "cruise") {
      const ports = [...new Set(s.days.flatMap((d) => (d.sea ? [] : d.stops.map((p) => p.name))))].join(", ");
      rows.push(when(START_WORD.cruise, at(s, s.start_local, s.origin, true)), when(END_WORD.cruise, at(s, s.end_local, s.destination || s.origin, true)),
        { label: "Ports", value: ports, lines: true }, { label: "Terminal address", value: s.details.address?.trim(), address: s.details.address?.trim() }, { label: "Ship", value: s.details.ship }, { label: "Cabin", value: s.details.room }, { label: "Deck", value: s.details.deck });
    } else if (s.kind === "parking") {
      rows.push(...(withTimes ? [when(START_WORD.parking, at(s, s.start_local, null, true, true)), when(END_WORD.parking, at(s, s.end_local, null, true, true))] : [{ ...dates(), value: bookingSpan(s) }]), { label: "Address", value: s.details.address?.trim(), address: s.details.address?.trim() }, { label: "Space", value: s.details.space_type },
        { label: "Vehicle", value: s.details.vehicle }, { label: "Notes", value: s.details.notes, lines: true });
    } else {
      const from = dayOf(s, s.start_local), to = dayOf(s, s.end_local);
      rows.push({ label: "Dates", value: from === to ? from : `${from} – ${to}`, strike: struck }, { label: "Place", value: headline(s) }, { label: "Notes", value: s.details.notes, lines: true });
    }
    if (struck && !card.cancelled) rows.push({ label: "Status", value: "Cancelled, so not in the trip’s total", code: s.confirmation ?? undefined });
    return rows.filter((r) => r.value);
  }

  const codes = $derived([...new Set(card.segments.map((s) => s.confirmation).filter((c): c is string => !!c))]);
  const isPerson = (p: { id: number | null; name: string }) => (t: { person_id: number | null; name: string }): boolean =>
    p.id != null ? t.person_id === p.id : t.person_id == null && t.name.trim().toLowerCase() === p.name.trim().toLowerCase();
  const split = $derived(!card.cancelled && card.segments.some((s) => s.status === "cancelled"));
  const combined = $derived(card.segments.length > 1);
  const travellers = $derived(bookingTravellers(card.segments));
  const shownTravellers = $derived(travellers.people.length > 0 && showBookingTravellers(first, everyone));
  const people = $derived(travellers.people.map((p) => {
    const legs = card.segments.flatMap((s) => { const t = s.travelers.find(isPerson(p)); return t ? [{ s, seat: t.seat }] : []; });
    const live = legs.filter((l) => l.s.status !== "cancelled");
    const seated = (live.length ? live : legs).filter((l) => l.seat);
    const tag = (c: string | null) => (combined && c ? ` (${c})` : "");
    const differ = new Set(seated.map((l) => l.seat)).size > 1;
    const dead = split ? legs.find((l) => l.s.status === "cancelled") : undefined;
    return {
      ...p,
      seats: seated.map((l) => l.seat as string),
      notes: [...(differ ? seated.map((l) => `Seat ${l.seat}${tag(l.s.confirmation)}`) : seated.length ? [`Seat ${seated[0].seat}`] : []), ...(dead ? [`On cancelled booking${dead.s.confirmation ? ` ${dead.s.confirmation}` : ""}`] : [])],
    };
  }));
  const seatsNamed = $derived(new Set(people.flatMap((p) => p.seats)));
  const perBooking = $derived(combined && (card.timesDiffer || first.kind === "hotel"));
  const once = (list: Row[]): Row[] => {
    if (perBooking) return list;
    const out: Row[] = [];
    const at = new Map<string, number>();
    for (const r of list) {
      if (r.codes || r.people || r.label === "Price" || r.label === "Status" || r.label === "Booking") { out.push(r); continue; }
      const key = `${r.label}|${r.value}`;
      const i = at.get(key);
      if (i === undefined) { at.set(key, out.length); out.push(r); }
      else if (out[i].strike && !r.strike) out[i] = r;
    }
    return out;
  };
  const rows = $derived<Row[]>(once([
    ...card.segments.flatMap((s): Row[] => [...(perBooking && (s.status !== "cancelled" || card.cancelled) ? [s.confirmation ? { label: "Booking", codes: [s.confirmation] } : { label: "Booking", value: "No confirmation code" }] : []), ...rowsOf(s)]),
    ...(codes.length && !perBooking ? [{ label: codes.length > 1 ? "Confirmations" : "Confirmation", codes }] : []),
    ...(shownTravellers ? [{ label: "Travellers", people }] : []),
    ...(showCosts ? card.segments.filter((s) => s.price).map((s): Row => ({ label: combined && first.kind === "hotel" && s.confirmation ? `Price (${s.confirmation})` : "Price", value: formatMoney(s.price!.amount_minor, s.price!.currency), strike: s.status === "cancelled" })) : []),
  ]));

  const items = $derived(moreItems(card, { onedit, onmove, onremove }));
  const notes = $derived(card.segments.flatMap((s) => [
    ...(s.email_update ? [emailNews(s.email_update).updated && `Updated from a newer email: ${emailNews(s.email_update).updated} changed.`, emailNews(s.email_update).disagreed && `A newer email disagreed with what you set for ${emailNews(s.email_update).disagreed}. It was left as you set it; edit the booking if it should change.`] : []),
    ...(s.check_times ? ["Check the times: the email gave them in UTC and Waypoint couldn’t tell which clock they mean. Edit the booking to correct or confirm them."] : []),
  ]).filter(Boolean));
</script>

<div class="flex flex-col gap-4" data-testid="booking-detail">
  {#if cancelled}
    <div class="flex flex-col gap-1.5">
      <StatusChip chip={bookingChip("cancelled")} />
      <p class="text-caption text-muted-foreground">Cancelled, so not in the trip’s total</p>
    </div>
  {:else if card.changed}
    <StatusChip chip={bookingChip("changed")} />
  {/if}
  {#each notes as note (note)}<p class="text-sm text-signal-ink" role="note">{note}</p>{/each}
  {@render above?.()}
  {#if rows.length}
    <dl class="grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)] gap-x-4 gap-y-3.5 rounded-xl bg-secondary p-4 phone:p-3.5" data-booking-rows>
      {#each rows as row, i (i)}
        <dt class="pt-0.5 text-sm text-muted-foreground">{row.label}</dt>
        <dd class={`flex min-w-0 gap-x-3 gap-y-1 text-base font-medium ${row.lines ? "flex-col" : "flex-wrap items-center"}`}>
          {#if row.codes}
            {#each row.codes as code (code)}<CopyCode {code} class="mono text-[17px] tracking-[0.04em]" />{/each}
          {:else if row.people}
            <span class="flex items-center gap-2"><span aria-hidden="true"><AvatarStack people={row.people} /></span>
              {#if row.people.some((p) => p.notes.length)}
                <span class="flex min-w-0 flex-col">{#each row.people as p, j (j)}<span class="break-words">{p.name}{#each p.notes as note (note)}{" "}<span class="font-normal text-muted-foreground">· {note}</span>{/each}</span>{/each}</span>
              {:else}
                <span class="min-w-0 break-words">{row.people.map((p) => p.name).join(", ")}</span>
              {/if}
            </span>
          {:else if row.address}
            <CopyCode code={row.address} label="address" multiline class="min-w-0 underline decoration-border decoration-dotted underline-offset-4 phone:py-1" />
          {:else}
            <span class={`min-w-0 break-words ${row.strike ? "text-muted-foreground line-through" : ""}`}>{row.value}</span>
            {#if row.code}<span class="mono text-muted-foreground">{row.code}</span>{/if}
          {/if}
        </dd>
      {/each}
    </dl>
  {/if}
  {#if lounges}{#each loungeFlights as flight (flight.id)}<Lounges segment={flight} />{/each}{/if}
  {@render below?.()}
  {#if footer}
    {@render footer()}
  {:else if canChange}
    <div class="flex flex-wrap items-center gap-2" role="group" aria-label={`Actions for ${legName(card, first)}`}>
      <OptionsMenu size="sm" align="right" up label={`More options for ${legName(card, first)}`} text="" iconOnly {items} />
    </div>
  {/if}
</div>
