import type { FlightStatus, LoyaltyEntry, Segment, Trip } from "./api-types";
import { countryName } from "./stats";
import { codeMoment, type CodeMoment } from "./gate-code";

export type Traveler = Segment["travelers"][number];

const LOCAL = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/;
const locale = () => (typeof navigator !== "undefined" && navigator.language) || "en-US";

export const viewerZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone;

function offsetAt(ms: number, zone: string): number {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" })
    .formatToParts(new Date(ms)).map((x) => [x.type, Number(x.value)]));
  return Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(ms / 1000) * 1000) / 60000);
}

function utcOf(local: string): number {
  const m = LOCAL.exec(local);
  if (!m) return NaN;
  return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
}

const zoneAbbreviation = (zone: string, at: number): string => {
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone: zone, timeZoneName: "short" }).formatToParts(new Date(at)).find((p) => p.type === "timeZoneName")?.value ?? "";
  } catch {
    return "";
  }
};

export function instant(local: string, zone: string): number {
  const guess = utcOf(local);
  if (Number.isNaN(guess)) return NaN;
  const first = offsetAt(guess, zone);
  const t = guess - first * 60000;
  const second = offsetAt(t, zone);
  return second === first ? t : guess - second * 60000;
}

export function zoneLabel(zone: string, local: string, viewer: string = viewerZone()): string {
  const at = instant(local, zone);
  if (zone === viewer) return "";
  if (!Number.isNaN(at)) {
    const short = zoneAbbreviation(zone, at);
    if (short && short === zoneAbbreviation(viewer, at) && offsetAt(at, zone) === offsetAt(at, viewer)) return "";
    if (/^[A-Za-z]+$/.test(short)) return short;
  }
  return `${(zone.split("/").pop() ?? zone).replaceAll("_", " ")} time`;
}

export function dayIn(ms: number, zone: string): string {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}

const asUtc = (local: string) => new Date(utcOf(local));

export const clock = (local: string): string => asUtc(local).toLocaleTimeString(locale(), { timeZone: "UTC", hour: "numeric", minute: "2-digit" });
const yearOf = (local: string): number => Number(local.slice(0, 4));
export const dayLabel = (local: string, withYear = yearOf(local) !== new Date().getFullYear()): string =>
  asUtc(local).toLocaleDateString(locale(), { timeZone: "UTC", weekday: "short", month: "short", day: "numeric", ...(withYear && { year: "numeric" }) });
export const dayOf = (s: Pick<Segment, "kind">, local: string): string => dayLabel(local, s.kind === "visit" || undefined);
export const sameDay = (s: Pick<Segment, "start_local" | "end_local">): boolean => s.start_local.slice(0, 10) === s.end_local.slice(0, 10);
const dayNumber = (local: string): number => Math.floor(utcOf(local) / 86_400_000);
export const daysBetween = (from: string | null, to: string | null): number => (from && to ? dayNumber(to) - dayNumber(from) || 0 : 0);
export function dayShift(from: string | null, to: string | null): string {
  const days = daysBetween(from, to);
  if (!days || Number.isNaN(days)) return "";
  return `${days > 0 ? "+" : "−"}${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"}`;
}
export function dayShiftWords(from: string | null, to: string | null): string {
  const days = daysBetween(from, to);
  if (!days || Number.isNaN(days)) return "";
  return `${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"} ${days > 0 ? "later" : "earlier"} on the calendar than departure`;
}
export const dateLabel = (day: string): string => asUtc(`${day}T00:00`).toLocaleDateString(locale(), { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" });

export const todayLabel = (ms: number, zone: string, short: boolean): string =>
  new Date(ms).toLocaleDateString(locale(), { timeZone: zone, weekday: short ? "short" : "long", month: short ? "short" : "long", day: "numeric" });

export function dayParts(day: string): { weekday: string; day: string; month: string } {
  const at = asUtc(`${day}T00:00`);
  const part = (o: Intl.DateTimeFormatOptions) => at.toLocaleDateString(locale(), { timeZone: "UTC", ...o });
  return { weekday: part({ weekday: "short" }), day: part({ day: "numeric" }), month: part({ month: "short" }) };
}

export const nightsLabel = (from: string, to: string): string => {
  const nights = daysBetween(`${from}T00:00`, `${to}T00:00`);
  return nights > 0 ? `${nights} ${nights === 1 ? "night" : "nights"}` : "";
};

export function rangeLabel(from: string, to: string): string {
  const part = (day: string, o: Intl.DateTimeFormatOptions) => asUtc(`${day}T00:00`).toLocaleDateString(locale(), { timeZone: "UTC", ...o });
  const withYear = from.slice(0, 4) !== to.slice(0, 4) || Number(from.slice(0, 4)) !== new Date().getFullYear();
  const full: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", ...(withYear && { year: "numeric" }) };
  const first = part(from, full);
  if (from === to) return first;
  const sameMonth = from.slice(0, 7) === to.slice(0, 7);
  return `${first} – ${part(to, sameMonth && !withYear ? { day: "numeric" } : full)}`;
}

export function until(ms: number): string {
  const mins = Math.round(ms / 60000);
  if (mins < 1) return "now";
  if (mins < 60) return `${mins} min`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return mins % 60 ? `${hours} h ${mins % 60} min` : `${hours} h`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? "" : "s"}${hours % 24 ? ` ${hours % 24} h` : ""}`;
}

export const untimed = (s: Segment): boolean => s.details.time_unknown === "yes";

export const hasFlightPage = (s: Segment): boolean => s.kind === "flight" && s.status !== "cancelled" && !untimed(s);
export const flightPage = (s: Pick<Segment, "trip_id" | "id">): string => `#trip/${s.trip_id}/flight/${s.id}`;

export const startAt = (s: Segment): number => instant(s.start_local, s.start_zone);
export const endAt = (s: Segment): number => instant(s.end_local, s.end_zone);

const FLIGHT_NUMBER = /^([A-Z0-9]{2,3}?)0*(\d{1,4}[A-Z]?)$/;

export function flightKey(number: string | undefined | null): string | null {
  const found = FLIGHT_NUMBER.exec((number ?? "").replace(/[\s-]/g, "").toUpperCase());
  return found ? `${found[1]}${found[2]}` : null;
}

export type Card = { id: string; segments: Segment[]; lead: Segment; changed: boolean; timesDiffer: boolean };

const groupKey = (s: Segment): string | null => {
  if (s.kind === "hotel" && s.origin?.trim()) return ["hotel", s.origin.trim().toUpperCase(), s.start_local.slice(0, 10), s.end_local.slice(0, 10)].join("|");
  const number = s.kind === "flight" ? flightKey(s.details.flight_number) : null;
  return number ? [number, s.start_local.slice(0, 10), (s.origin ?? "").toUpperCase(), (s.destination ?? "").toUpperCase()].join("|") : null;
};

export const timesDiffer = (bookings: Segment[]): boolean =>
  new Set(bookings.filter((s) => s.status !== "cancelled" && !untimed(s)).map((s) => `${s.start_local}|${s.end_local}`)).size > 1;

export function bookingCards(segments: Segment[]): Card[] {
  const cards: Card[] = [];
  const byKey = new Map<string, Segment[]>();
  for (const segment of segments) {
    const key = groupKey(segment);
    const into = key ? byKey.get(key) : undefined;
    if (into) { into.push(segment); continue; }
    const group = [segment];
    if (key) byKey.set(key, group);
    cards.push({ id: String(segment.id), segments: group, lead: segment, changed: false, timesDiffer: false });
  }
  for (const card of cards) {
    card.changed = card.segments.some((s) => s.status === "changed");
    card.timesDiffer = timesDiffer(card.segments);
  }
  return cards;
}

export type BookingGroup = { key: string; heading: string; cards: Card[] };

const wholeTrip = (s: Segment): boolean => s.kind === "car" && !sameDay(s);
const startDay = (s: Segment): string => s.start_local.slice(0, 10);
const hasStartDay = (s: Segment): boolean => /^\d{4}-\d{2}-\d{2}/.test(s.start_local ?? "");

export function bookingGroups(segments: Segment[]): BookingGroup[] {
  const cards = bookingCards(segments).sort((a, b) => a.lead.start_local.localeCompare(b.lead.start_local));
  const dated = cards.filter((c) => hasStartDay(c.lead));
  const whole = dated.filter((c) => wholeTrip(c.lead));
  const other = cards.filter((c) => !hasStartDay(c.lead));
  const days = new Map<string, Card[]>();
  for (const card of dated) {
    if (wholeTrip(card.lead)) continue;
    days.set(startDay(card.lead), [...(days.get(startDay(card.lead)) ?? []), card]);
  }
  return [
    ...(whole.length ? [{ key: "whole", heading: "Whole trip", cards: whole }] : []),
    ...[...days].sort(([a], [b]) => a.localeCompare(b)).map(([day, group]) => ({ key: day, heading: dayLabel(`${day}T00:00`), cards: group })),
    ...(other.length ? [{ key: "other", heading: "Other", cards: other }] : []),
  ];
}

export function bookingName(s: Segment): string {
  if ((s.kind === "flight" || s.kind === "train") && s.origin && s.destination) return `${s.origin} to ${s.destination}`;
  if (s.kind === "hotel") return [s.origin, s.destination].filter(Boolean).join(", ") || headline(s);
  return headline(s);
}

export function spanOf(s: Segment): string {
  const from = dayParts(startDay(s)), to = dayParts(s.end_local.slice(0, 10));
  const first = `${from.month} ${from.day}`;
  if (startDay(s) === s.end_local.slice(0, 10)) return first;
  return `${first}–${from.month === to.month ? "" : `${to.month} `}${to.day}`;
}
const timesOf = (s: Segment): string => (untimed(s) ? "time not recorded" : `${clock(s.start_local)} – ${clock(s.end_local)}${dayShift(s.start_local, s.end_local) ? ` ${dayShift(s.start_local, s.end_local)}` : ""}`);

const daysLabel = (s: Segment): string => {
  const days = daysBetween(`${startDay(s)}T00:00`, `${s.end_local.slice(0, 10)}T00:00`);
  return days > 0 ? `${days} ${days === 1 ? "day" : "days"}` : "";
};

export function bookingSpan(s: Segment): string {
  const length = s.kind === "parking" ? daysLabel(s) : nightsLabel(startDay(s), s.end_local.slice(0, 10));
  return [spanOf(s), length].filter(Boolean).join(" · ");
}

export function bookingDetail(card: Card, dated: boolean): string {
  const s = card.lead;
  const nights = nightsLabel(startDay(s), s.end_local.slice(0, 10));
  const timed = s.kind === "flight" || s.kind === "train" || ((s.kind === "car") && sameDay(s));
  let detail: string;
  if (s.kind === "parking") detail = dated ? bookingSpan(s) : sameDay(s) ? ["Park", timesOf(s)].join(" · ") : ["Park", daysLabel(s)].filter(Boolean).join(" · ");
  else if (s.kind === "hotel") detail = dated ? [spanOf(s), nights].filter(Boolean).join(" · ") : ["Check in", nights].filter(Boolean).join(" · ");
  else if (timed) detail = dated ? `${dayLabel(s.start_local)} · ${untimed(s) ? "time not recorded" : clock(s.start_local)}` : timesOf(s);
  else if (wholeTrip(s)) detail = dated ? `Whole trip · ${spanOf(s)}` : spanOf(s);
  else detail = s.kind === "visit" ? dayOf(s, s.start_local) : spanOf(s);
  return detail;
}

export type Booked = { trip: Trip; segment: Segment; bookings: Segment[] };
export type NextUp = Booked & { state: "now" | "next"; alongside: Booked[] };

const BACKGROUND_KINDS: Segment["kind"][] = ["hotel", "car", "parking"];
export const isBackground = (s: Segment): boolean => BACKGROUND_KINDS.includes(s.kind);

export function nextUp(trips: Trip[], now: number): NextUp | null {
  const live: Booked[] = trips.flatMap((trip) => bookingCards(trip.segments).flatMap((card) => {
    const bookings = card.segments.filter((s) => s.status !== "cancelled" && !untimed(s) && endAt(s) > now);
    return bookings.length ? [{ trip, segment: bookings[0], bookings }] : [];
  }));
  const byStart = (a: Booked, b: Booked) => startAt(a.segment) - startAt(b.segment) || a.segment.id - b.segment.id;
  const byEnd = (a: Booked, b: Booked) => endAt(a.segment) - endAt(b.segment) || a.segment.id - b.segment.id;
  const started = live.filter((x) => startAt(x.segment) <= now);
  const alongside = started.filter((x) => isBackground(x.segment)).sort(byEnd);
  const going = started.filter((x) => !isBackground(x.segment)).sort(byStart)[0];
  if (going) return { ...going, state: "now", alongside };
  const coming = live.filter((x) => startAt(x.segment) > now).sort(byStart)[0];
  const finishing = coming ? alongside.filter((x) => x.trip.id !== coming.trip.id && endAt(x.segment) <= startAt(coming.segment)) : [];
  if (coming && !finishing.length) return { ...coming, state: "next", alongside };
  const [held, ...rest] = [...finishing, ...alongside.filter((x) => !finishing.includes(x))];
  return held ? { ...held, state: "now", alongside: rest } : null;
}

export type CodeNow = { segment: Segment; moment: CodeMoment };

export function codesNow(trips: Trip[], now: number): CodeNow[] {
  return trips.flatMap((trip) => trip.segments).flatMap((segment) => {
    if (untimed(segment)) return [];
    const moment = codeMoment(segment, startAt(segment), endAt(segment), now);
    return moment ? [{ segment, moment }] : [];
  }).sort((a, b) => (a.moment === "entry" ? startAt(a.segment) : endAt(a.segment)) - (b.moment === "entry" ? startAt(b.segment) : endAt(b.segment)) || a.segment.id - b.segment.id);
}

export const isPast = (trip: Trip, today: string): boolean => !!trip.end_date && trip.end_date < today;

export const KIND_ORDER: Segment["kind"][] = ["flight", "hotel", "car", "train", "cruise", "parking", "visit"];
export function tripKinds(trip: Trip): Segment["kind"][] {
  const live = trip.segments.filter((s) => s.status !== "cancelled");
  const held = new Set((live.length ? live : trip.segments).map((s) => s.kind));
  return KIND_ORDER.filter((k) => held.has(k));
}

export function splitTrips(trips: Trip[], today: string): { upcoming: Trip[]; past: Trip[] } {
  const key = (t: Trip) => t.start_date ?? "9999-12-31";
  const upcoming = trips.filter((t) => !isPast(t, today)).sort((a, b) => key(a).localeCompare(key(b)));
  const past = trips.filter((t) => isPast(t, today)).sort((a, b) => key(b).localeCompare(key(a)));
  return { upcoming, past };
}

export function matchesText(trip: Trip, text: string): boolean {
  const terms = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return true;
  const haystack = [trip.name, trip.destination, ...trip.segments.map((s) => s.provider)].filter(Boolean).join("\n").toLowerCase();
  return terms.every((t) => haystack.includes(t));
}

const yearsOf = (trip: Trip): number[] => (trip.start_date ? [Number(trip.start_date.slice(0, 4)), Number((trip.end_date ?? trip.start_date).slice(0, 4))] : []);
export const inYear = (trip: Trip, year: number): boolean => { const [from, to] = yearsOf(trip); return from !== undefined && year >= from && year <= Math.max(from, to); };
export function tripYears(trips: Trip[]): number[] {
  const years = new Set<number>();
  for (const t of trips) { const [from, to] = yearsOf(t); if (from !== undefined) for (let y = from; y <= Math.max(from, to); y++) years.add(y); }
  return [...years].sort((a, b) => b - a);
}

const endOfDay = (local: string, zone: string): number => instant(`${local.slice(0, 10)}T23:59`, zone) + 60_000;

function lastEnd(trip: Trip): number | null {
  const ends = trip.segments.filter((s) => s.status !== "cancelled").map((s) => (untimed(s) ? endOfDay(s.end_local, s.end_zone) : endAt(s))).filter(Number.isFinite);
  return ends.length ? Math.max(...ends) : null;
}

const notOver = (trip: Trip, now: number): boolean => { const end = lastEnd(trip); return end === null || now < end; };

export function isCurrent(trip: Trip, now: number): boolean {
  const live = trip.segments.filter((s) => s.status !== "cancelled");
  if (!live.length) {
    if (!trip.start_date || !trip.end_date) return false;
    const day = dayIn(now, viewerZone());
    return trip.start_date <= day && day <= trip.end_date;
  }
  const first = live.reduce((a, b) => (startAt(b) < startAt(a) ? b : a));
  if (first.start_local.slice(0, 10) > dayIn(now, first.start_zone)) return false;
  return notOver(trip, now);
}

export function currentTrip(trips: Trip[], next: NextUp | null, now: number): Trip | null {
  const going = trips.filter((t) => isCurrent(t, now)).sort((a, b) => (a.start_date ?? "").localeCompare(b.start_date ?? "") || a.id - b.id);
  return going.find((t) => t.id === next?.trip.id) ?? going[0] ?? null;
}

export const featuredTrip = (trips: Trip[], next: NextUp | null, today: string, now: number): Trip | null =>
  currentTrip(trips, next, now) ?? next?.trip ?? splitTrips(trips, today).upcoming.find((t) => notOver(t, now)) ?? null;

export type DayItem = { segment: Segment; bookings: Segment[]; role: "start" | "end" };
export type Day = { date: string; items: DayItem[] };

export function tripDays(trip: Trip): Day[] {
  const days = new Map<string, DayItem[]>();
  const put = (date: string, item: DayItem) => days.set(date, [...(days.get(date) ?? []), item]);
  for (const { lead: segment, segments: bookings } of bookingCards(trip.segments)) {
    put(segment.start_local.slice(0, 10), { segment, bookings, role: "start" });
    if ((segment.kind === "hotel" || segment.kind === "car" || segment.kind === "cruise" || segment.kind === "parking") && segment.end_local.slice(0, 10) !== segment.start_local.slice(0, 10)) {
      put(segment.end_local.slice(0, 10), { segment, bookings, role: "end" });
    }
  }
  return [...days].sort(([a], [b]) => a.localeCompare(b)).map(([date, items]) => ({ date, items: inDayOrder(items) }));
}

function inDayOrder(items: DayItem[]): DayItem[] {
  const at = (i: DayItem) => (i.role === "end" ? i.segment.end_local : i.segment.start_local);
  const live = (i: DayItem) => i.segment.status !== "cancelled";
  const departures = items.filter((i) => i.role === "start" && (i.segment.kind === "flight" || i.segment.kind === "train") && live(i)).map(at);
  const returns = items.filter((i) => i.role === "end" && i.segment.kind === "car" && live(i)).map(at);
  const earliest = (...times: string[]) => times.reduce((a, b) => (b < a ? b : a));
  const key = (i: DayItem): [string, number] => {
    if (i.role === "end" && i.segment.kind === "hotel" && live(i)) return [earliest(at(i), ...departures, ...returns), 0];
    if (i.role === "end" && i.segment.kind === "car" && live(i)) return [earliest(at(i), ...departures), 1];
    return [at(i), 2];
  };
  return [...items].sort((a, b) => {
    const [ka, ra] = key(a), [kb, rb] = key(b);
    return ka.localeCompare(kb) || ra - rb || at(a).localeCompare(at(b));
  });
}

const BRANDS: [string, RegExp, string][] = [
  ["flight", /\balaska\b/i, "Alaska Mileage Plan"], ["flight", /\bamerican\b/i, "American AAdvantage"], ["flight", /\bdelta\b/i, "Delta SkyMiles"],
  ["flight", /\bjetblue\b/i, "JetBlue TrueBlue"], ["flight", /\bsouthwest\b/i, "Southwest Rapid Rewards"], ["flight", /\bunited\b/i, "United MileagePlus"],
  ["hotel", /\bhilton\b/i, "Hilton Honors"], ["hotel", /\bhyatt\b/i, "Hyatt World of Hyatt"], ["hotel", /\b(ihg|holiday inn|intercontinental|crowne plaza)\b/i, "IHG One Rewards"],
  ["hotel", /\b(marriott|bonvoy|sheraton|westin|ritz)\b/i, "Marriott Bonvoy"], ["hotel", /\bwyndham\b/i, "Wyndham Rewards"],
  ["cruise", /\bcarnival\b/i, "Carnival Rewards (formerly VIFP Club)"], ["cruise", /\bcelebrity\b/i, "Celebrity Captain's Club"], ["cruise", /\bcunard\b/i, "Cunard World Club"],
  ["cruise", /\bdisney\b/i, "Disney Castaway Club"], ["cruise", /\bholland america\b/i, "Holland America Mariner Society"], ["cruise", /\bmsc\b/i, "MSC Voyagers Club"],
  ["cruise", /\bnorwegian\b|\bncl\b/i, "Norwegian Latitudes Rewards"], ["cruise", /\boceania\b/i, "Oceania Club"], ["cruise", /\bprincess\b/i, "Princess Captain's Circle"],
  ["cruise", /\broyal caribbean\b|\brcl\b|\brcci\b/i, "Royal Caribbean Crown & Anchor Society"], ["cruise", /\bvirgin voyages\b/i, "Virgin Voyages Sailing Club"],
  ["car", /\bavis\b/i, "Avis Preferred"], ["car", /\benterprise\b/i, "Enterprise Plus"], ["car", /\bhertz\b/i, "Hertz Gold Plus Rewards"], ["car", /\bnational\b/i, "National Emerald Club"],
];

export function programFor(segment: Segment): string | null {
  const provider = segment.provider ?? "";
  const hit = provider ? BRANDS.find(([kind, re]) => kind === segment.kind && re.test(provider)) : undefined;
  return hit ? hit[2] : null;
}

export type Membership =
  | { state: "found"; entry: LoyaltyEntry }
  | { state: "none"; program: string }
  | { state: "unmatched" }
  | null;

export function membershipFor(segment: Segment, traveler: Traveler, loyalty: LoyaltyEntry[]): Membership {
  const program = programFor(segment);
  if (!program) return null;
  if (segment.kind === "flight") return traveler.person_id === null ? { state: "unmatched" } : null;
  const booker = (segment.kind !== "hotel" && segment.kind !== "car") || (traveler.person_id !== null && traveler.person_id === segment.booked_by);
  if (traveler.person_id === null) return booker ? { state: "unmatched" } : null;
  const entry = loyalty.find((m) => m.person_id === traveler.person_id && m.program === program);
  return entry ? { state: "found", entry } : booker ? { state: "none", program } : null;
}

export const UNNAMED_TRAVELLER = "Unnamed traveller";

const travellerKey = (who: Traveler): string => (who.person_id === null ? `name:${who.name.trim().toLowerCase()}` : `person:${who.person_id}`);

export type TripTraveller = { key: string; name: string };

export function tripTravellers(segments: Segment[]): TripTraveller[] {
  const seen = new Map<string, TripTraveller>();
  for (const s of segments) {
    if (s.status === "cancelled") continue;
    for (const who of s.travelers) {
      const key = travellerKey(who);
      if (!seen.has(key)) seen.set(key, { key, name: who.name.trim() || UNNAMED_TRAVELLER });
    }
  }
  return [...seen.values()];
}

export const showTripTravellers = (everyone: TripTraveller[], viewer: number | null): boolean =>
  everyone.length > 1 || (everyone.length === 1 && (viewer === null || everyone[0].key !== `person:${viewer}`));

const LISTS_NO_TRAVELLERS: Segment["kind"][] = ["hotel", "car", "parking"];

export function showBookingTravellers(s: Segment, everyone: TripTraveller[]): boolean {
  if (s.kind === "flight" || s.kind === "cruise") return true;
  if (LISTS_NO_TRAVELLERS.includes(s.kind)) return false;
  if (s.status === "cancelled" || s.travelers.some((who) => who.seat)) return true;
  const here = new Set(s.travelers.map(travellerKey));
  return here.size !== everyone.length || everyone.some((who) => !here.has(who.key));
}

export function loyaltyNumbers(s: Segment, loyalty: LoyaltyEntry[]): LoyaltyEntry[] {
  const found = s.travelers.flatMap((who) => {
    const m = membershipFor(s, who, loyalty);
    return m?.state === "found" ? [m.entry] : [];
  });
  return found.filter((entry, i) => found.findIndex((e) => e.id === entry.id) === i);
}

export function headline(s: Segment): string {
  const route = [s.origin, s.destination].filter(Boolean).join(" → ");
  if (s.kind === "flight") return route || "Flight";
  if (s.kind === "train") return route || "Train";
  if (s.kind === "hotel") return s.origin || s.provider || "Hotel stay";
  if (s.kind === "parking") return s.origin || s.provider || "Parking";
  if (s.kind === "visit") return s.destination ? countryName(s.destination) : "A visit";
  if (s.kind === "cruise") return [s.details.ship || s.provider, s.origin].filter(Boolean).join(" · ") || "Cruise";
  return [s.provider, s.origin].filter(Boolean).join(" · ") || "Car rental";
}

const COUNTRIES = /^(usa|us|u\.s\.a\.|united states( of america)?)$/i;
const POSTAL_CODE = "\\d{5}(?:-\\d{4})?|[A-Z]{1,2}\\d[A-Z\\d]? ?\\d[A-Z]{2}|[A-Z]\\d[A-Z] ?\\d[A-Z]\\d";
const POSTAL_PART = new RegExp(`^(${POSTAL_CODE}|\\d{4,6})$`, "i");
const POSTAL_SUFFIX = new RegExp(`\\s+(${POSTAL_CODE})$`, "i");
const POSTAL_PREFIX = /^\d{4,6}\s+/;
const STREET_NUMBER = /^\d/;

function addressParts(address: string | undefined): string[] {
  const parts = (address ?? "").split(/[,\n]/).map((p) => p.trim()).filter(Boolean);
  if (parts.length > 1 && COUNTRIES.test(parts[parts.length - 1])) parts.pop();
  return parts.filter((p) => !POSTAL_PART.test(p));
}

export function cityState(address: string | undefined): string {
  const parts = addressParts(address);
  if (parts.length < 2) return "";
  const last = parts[parts.length - 1].replace(POSTAL_SUFFIX, "");
  if (parts.length === 2) return STREET_NUMBER.test(parts[0]) ? last : `${parts[0]}, ${last}`;
  const city = parts[parts.length - 2].replace(POSTAL_PREFIX, "");
  return `${city}, ${last}`;
}

const squash = (v: string | null | undefined): string => (v ?? "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();

export const samePlace = (a: string | null | undefined, b: string | null | undefined): boolean => squash(a) !== "" && squash(a) === squash(b);

export const extraAddress = (s: Pick<Segment, "kind" | "origin" | "details">): string | undefined =>
  s.kind === "car" && samePlace(s.details.address, s.origin) ? undefined : s.details.address;

export const placeOf = (address: string | undefined): string => cityState(address) || (address ?? "").trim();

export function upcomingTitle(s: Segment): string {
  return s.kind === "hotel" && s.hotel_brand ? s.hotel_brand : headline(s);
}

export function seatsInOrder(seats: string): string {
  return [...new Set(seats.split(",").map((x) => x.trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" })).join(", ");
}

export function subline(s: Segment, condensed = false): string {
  const d = s.details;
  const parts = s.kind === "flight" ? [[s.provider, d.flight_number].filter(Boolean).join(" "), d.aircraft, d.terminal && `Terminal ${d.terminal}`, d.seat && `Seat ${seatsInOrder(d.seat)}`, condensed ? null : d.cabin]
    : s.kind === "hotel" ? [condensed ? placeOf(d.address) : d.address, d.room]
      : s.kind === "car" ? [d.car_class, condensed ? placeOf(extraAddress(s)) : extraAddress(s)] : s.kind === "parking" ? [d.space_type, condensed ? placeOf(d.address) : d.address] : s.kind === "cruise" ? [s.details.ship ? s.provider : null, d.room && `Cabin ${d.room}`, d.deck && `Deck ${d.deck}`] : [s.provider, d.seat && `Seat ${seatsInOrder(d.seat)}`, d.cabin];
  return parts.filter(Boolean).join(" · ");
}

export const START_WORD: Record<Segment["kind"], string> = { flight: "Departs", hotel: "Check-in", car: "Pick-up", train: "Departs", cruise: "Embarks", parking: "Entry", visit: "From" };
export const END_WORD: Record<Segment["kind"], string> = { flight: "Arrives", hotel: "Check-out", car: "Drop-off", train: "Arrives", cruise: "Disembarks", parking: "Exit", visit: "To" };
export const CARD_MIDDLE_WORD: Record<Exclude<Segment["kind"], "flight">, string> = { hotel: "Nights", car: "Days", train: "From", cruise: "Nights", parking: "Days", visit: "Days" };
export const CARD_END_WORD: Record<Segment["kind"], string> = { ...END_WORD, car: "Return" };
const CARD_START_WORD = START_WORD;

export function cardFacts(s: Segment): [string, string][] {
  const from = s.start_local.slice(0, 10), to = s.end_local.slice(0, 10);
  const days = daysBetween(`${from}T00:00`, `${to}T00:00`);
  const date = (local: string) => { const p = dayParts(local.slice(0, 10)); return `${p.month} ${p.day}${yearOf(local) === new Date().getFullYear() ? "" : `, ${yearOf(local)}`}`; };
  const time = (local: string) => (untimed(s) ? "—" : clock(local));
  if (s.kind === "flight") return [[CARD_START_WORD.flight, time(s.start_local)], ["Flight", s.details.flight_number?.trim() || "—"], [CARD_END_WORD.flight, [time(s.end_local), untimed(s) ? "" : dayShift(s.start_local, s.end_local)].filter(Boolean).join(" ")]];
  if (s.kind === "train") return [[CARD_START_WORD.train, time(s.start_local)], [CARD_MIDDLE_WORD.train, s.origin ?? "—"], [CARD_END_WORD.train, time(s.end_local)]];
  if (s.kind === "hotel") return [[CARD_START_WORD.hotel, date(s.start_local)], [CARD_MIDDLE_WORD.hotel, String(days)], [CARD_END_WORD.hotel, date(s.end_local)]];
  if (s.kind === "cruise") return [[CARD_START_WORD.cruise, date(s.start_local)], [CARD_MIDDLE_WORD.cruise, String(days)], [CARD_END_WORD.cruise, date(s.end_local)]];
  if (s.kind === "parking") return [[CARD_START_WORD.parking, time(s.start_local)], [CARD_MIDDLE_WORD.parking, String(days)], [CARD_END_WORD.parking, date(s.end_local)]];
  if (s.kind === "car") return [[CARD_START_WORD.car, date(s.start_local)], [CARD_MIDDLE_WORD.car, String(Math.max(days, 1))], [CARD_END_WORD.car, date(s.end_local)]];
  return [[CARD_START_WORD[s.kind], date(s.start_local)], [CARD_MIDDLE_WORD[s.kind], String(Math.max(days, 1))], [CARD_END_WORD[s.kind], date(s.end_local)]];
}

export function when(word: string, ms: number): string {
  if (ms >= 60_000) return `${word} in ${until(ms)}`;
  return word === "Departs" ? "Departing now" : word === "Arrives" ? "Arriving now" : `${word} now`;
}

export const CHECK_IN_WINDOW_HOURS = 24;
const CHECK_IN_WINDOW_MS = CHECK_IN_WINDOW_HOURS * 3_600_000;

export function checkInOpen(s: Segment, now: number): boolean {
  const from = startAt(s);
  return s.kind === "flight" && s.status !== "cancelled" && !untimed(s) && !Number.isNaN(from) && from - CHECK_IN_WINDOW_MS <= now && now < from;
}

export function appWord(s: Segment, now: number, mobile: boolean): string {
  if (checkInOpen(s, now)) return "Check in";
  return mobile ? "Open in app" : "Manage booking";
}

export function vendorLink(s: Segment, mobile: boolean): { href: string; label: string } | null {
  if (!mobile || s.links.app || !s.links.open) return null;
  return { href: s.links.open, label: s.links.open_kind === "website" ? "Open website" : "Open in app" };
}

const PAST_WORD: Record<Segment["kind"], string> = { flight: "Landed", hotel: "Checked out", car: "Dropped off", train: "Arrived", cruise: "Disembarked", parking: "Exited", visit: "Visited" };

export function routeProgress(s: Segment, now: number): number {
  const from = startAt(s), to = endAt(s);
  if (untimed(s) || Number.isNaN(from) || Number.isNaN(to)) return 0;
  if (to <= from) return now >= to ? 1 : 0;
  return Math.min(1, Math.max(0, (now - from) / (to - from)));
}

export const shipProgress = (s: Segment, now: number): number => routeProgress(s, now);

const SHIP_TILE_REM = 2.25;

const shipAlong = (progress: number): number => (Number.isNaN(progress) ? 0 : Math.min(1, Math.max(0, progress)));

export const shipLeft = (progress: number): string => `calc((100% - ${SHIP_TILE_REM}rem) * ${shipAlong(progress)})`;

export const shipTrail = (progress: number): string => `calc((100% - ${SHIP_TILE_REM}rem) * ${shipAlong(progress)} + ${SHIP_TILE_REM / 2}rem)`;

export const LIVE_STALE_HOURS = 3;
const LIVE_STALE_MS = LIVE_STALE_HOURS * 3_600_000;

export const SEEN_BY_A_PHONE = "Seen by a phone on this trip";
export const LANDED_SEEN_BY_A_PHONE = `Landed · ${SEEN_BY_A_PHONE.toLowerCase()}`;

export type FlightEvidence = "landed" | "cancelled" | "diverted" | "delayed" | "departed" | "scheduled";

export function flightEvidence(live: Pick<FlightStatus, "state" | "fetched_at"> | null | undefined, now: number, online = true): FlightEvidence {
  if (!live) return "scheduled";
  if (live.state === "landed" || live.state === "cancelled" || live.state === "diverted") return live.state;
  if (!online) return "scheduled";
  const fetched = Date.parse(live.fetched_at);
  if (Number.isNaN(fetched) || now - fetched > LIVE_STALE_MS) return "scheduled";
  return live.state === "scheduled" ? "scheduled" : live.state;
}

const lead = (word: string, ms: number, soon: string): string => (ms >= 60_000 ? `${word} ${until(ms)}` : soon);

export const AIRBORNE_MAX = 0.95;

export function flightProgress(s: Segment, now: number, live?: FlightStatus | null, online = true): number {
  const evidence = flightEvidence(live, now, online);
  if (evidence === "landed") return 1;
  if (evidence === "cancelled") return 0;
  const booked = routeProgress(s, now);
  if (!live || evidence === "scheduled") return booked;
  const from = startAt(s), to = endAt(s);
  if (untimed(s) || Number.isNaN(from) || Number.isNaN(to)) return 0;
  const left = live.dep_actual ?? (evidence === "delayed" ? null : live.dep_estimated ?? live.dep_scheduled);
  const parsed = left ? instant(left, live.dep_zone) : evidence === "delayed" ? NaN : from;
  const leftAt = Number.isNaN(parsed) && evidence !== "delayed" ? from : parsed;
  if (Number.isNaN(leftAt) || leftAt > now) return 0;
  const expected = live.arr_estimated ?? live.arr_actual;
  const arrives = expected ? instant(expected, live.arr_zone) : NaN;
  const bookedLength = to - from;
  const end = arrives > leftAt ? arrives : bookedLength > 0 ? leftAt + bookedLength : NaN;
  const along = end > leftAt ? Math.min(1, Math.max(0, (now - leftAt) / (end - leftAt))) : 0;
  return Math.min(AIRBORNE_MAX, along);
}

export function passHeadline(s: Segment, now: number, live?: FlightStatus | null, online = true): string {
  const from = startAt(s), to = endAt(s);
  if (untimed(s) || Number.isNaN(from) || Number.isNaN(to)) return "Time not recorded";
  if (s.kind !== "flight") {
    if (now < from) return when(START_WORD[s.kind], from - now);
    return now < to ? when(END_WORD[s.kind], to - now) : PAST_WORD[s.kind];
  }
  const evidence = flightEvidence(live, now, online);
  if (evidence === "landed") return live?.seen_by_phone ? LANDED_SEEN_BY_A_PHONE : "Landed";
  if (evidence === "cancelled") return "Cancelled by the airline";
  if (evidence === "diverted") return "Diverted";
  if (live && evidence === "delayed") {
    const late = live.delay_minutes ? `Delayed ${live.delay_minutes} min` : "Delayed";
    const expected = live.dep_estimated ? instant(live.dep_estimated, live.dep_zone) : NaN;
    if (!Number.isNaN(expected) && expected > now) return `${late}, ${lead("expected to leave in", expected - now, "expected to leave now")}`;
    if (now < from) return `${late}, ${lead("scheduled departure in", from - now, "scheduled departure now")}`;
    return `${late}, not yet confirmed as departed`;
  }
  if (live && evidence === "departed") {
    const expected = live.arr_estimated ? instant(live.arr_estimated, live.arr_zone) : to;
    const arrival = Number.isNaN(expected) ? to : expected;
    return arrival > now ? `Departed, ${lead("expected to arrive in", arrival - now, "expected to arrive now")}` : "Departed, arrival not yet confirmed";
  }
  if (now < from - CHECK_IN_WINDOW_MS) return `Check-in opens in ${until(from - CHECK_IN_WINDOW_MS - now)}`;
  if (now < from) return `Check-in is open, ${from - now >= 60_000 ? `departs in ${until(from - now)}` : "departing now"}`;
  if (now >= to) return PAST_WORD.flight;
  return `Under way, ${to - now >= 60_000 ? `arrives in ${until(to - now)}` : "arriving now"}`;
}

const dayCount = (from: string, to: string): number => daysBetween(`${from}T00:00`, `${to}T00:00`);
const MONTH_DAY: Intl.DateTimeFormatOptions = { timeZone: "UTC", month: "short", day: "numeric" };
const monthDay = (day: string): string => asUtc(`${day}T00:00`).toLocaleDateString(locale(), MONTH_DAY);
const monthDayParts = (day: string): Intl.DateTimeFormatPart[] => new Intl.DateTimeFormat(locale(), MONTH_DAY).formatToParts(asUtc(`${day}T00:00`));
const partOf = (day: string, type: "month" | "day"): string => monthDayParts(day).find((p) => p.type === type)?.value ?? "";
const sameMonthRange = (start: string, end: string): string => monthDayParts(start).map((p) => (p.type === "day" ? `${p.value} – ${partOf(end, "day")}` : p.value)).join("");
const plural = (n: number, word: string): string => `${n} ${word}${n === 1 ? "" : "s"}`;

export type Stub = { month: string; day: string; note: string };

export function stubWords(trip: Pick<Trip, "start_date" | "end_date">, today: string): Stub {
  const { start_date: start, end_date: end } = trip;
  if (!start) return { month: "", day: "", note: "No dates" };
  const stub = { month: partOf(start, "month"), day: partOf(start, "day") };
  if (start.slice(0, 4) !== today.slice(0, 4)) return { ...stub, note: start.slice(0, 4) };
  if (!end || end === start) return { ...stub, note: "" };
  if (end.slice(0, 7) === start.slice(0, 7)) return { ...stub, note: `to ${partOf(end, "day")}` };
  return { ...stub, note: `to ${monthDay(end)}` };
}

export function tripRangeLabel(trip: Pick<Trip, "start_date" | "end_date">): string {
  const start = trip.start_date ?? trip.end_date;
  if (!start) return "No dates";
  const end = trip.start_date ? trip.end_date : null;
  if (!end || end === start) return monthDay(start);
  if (end.slice(0, 7) === start.slice(0, 7)) return sameMonthRange(start, end);
  return `${monthDay(start)} – ${monthDay(end)}`;
}

export function stripLabel(trip: Pick<Trip, "start_date" | "end_date">, today: string): string {
  const label = tripRangeLabel(trip).toUpperCase();
  return trip.start_date && trip.start_date.slice(0, 4) !== today.slice(0, 4) ? `${label}, ${trip.start_date.slice(0, 4)}` : label;
}

export function countdown(trip: Pick<Trip, "start_date">, today: string): string {
  const start = trip.start_date;
  if (!start) return "";
  if (start < today) return "Under way";
  if (start === today) return "Today";
  const days = dayCount(today, start);
  return days === 1 ? "Tomorrow" : `In ${days} days`;
}

export function nightsWords(trip: Pick<Trip, "start_date" | "end_date">): string {
  if (!trip.start_date || !trip.end_date) return "";
  const nights = dayCount(trip.start_date, trip.end_date);
  return nights > 0 ? plural(nights, "night") : "";
}

export const tripPeople = (trip: Trip): { id: number | null; name: string }[] =>
  tripTravellers(trip.segments).map((who) => ({ id: who.key.startsWith("person:") ? Number(who.key.slice(7)) : null, name: who.name }));

export type YearGroup = { year: number; trips: Trip[]; photos: number; totals: string };

export function pastByYear(past: Trip[], photoCounts: ReadonlyMap<number, number> = new Map()): YearGroup[] {
  const groups = new Map<number, Trip[]>();
  for (const t of past) {
    const year = Number((t.start_date ?? t.end_date ?? "0000").slice(0, 4));
    groups.set(year, [...(groups.get(year) ?? []), t]);
  }
  return [...groups.entries()].sort((a, b) => b[0] - a[0]).map(([year, trips]) => {
    const photos = trips.reduce((sum, t) => sum + (photoCounts.get(t.id) ?? 0), 0);
    return { year, trips, photos, totals: [plural(trips.length, "trip"), photos ? photoWords(photos) : ""].filter(Boolean).join(" · ") };
  });
}

const KIND_COUNT_WORDS: Record<Segment["kind"], [string, string]> = {
  flight: ["flight", "flights"], hotel: ["stay", "stays"], car: ["car", "cars"], train: ["train", "trains"], cruise: ["cruise", "cruises"], parking: ["parking", "parking"], visit: ["visit", "visits"],
};

export function bookingCounts(trip: Pick<Trip, "segments">): { total: number; kinds: Segment["kind"][]; words: string } {
  const live = trip.segments.filter((s) => s.status !== "cancelled");
  const held = live.length ? live : trip.segments;
  const kinds = KIND_ORDER.filter((k) => held.some((s) => s.kind === k));
  const words = kinds.map((k) => { const n = held.filter((s) => s.kind === k).length; return `${n} ${KIND_COUNT_WORDS[k][n === 1 ? 0 : 1]}`; }).join(" · ");
  return { total: held.length, kinds, words };
}

export const photoWords = (n: number): string => `${n.toLocaleString(locale())} photo${n === 1 ? "" : "s"}`;

export const cardRange = (trip: Pick<Trip, "start_date" | "end_date">): string => tripRangeLabel(trip).replace(" – ", "–");

export function bookingTravellers(bookings: Segment[]): { people: { id: number | null; name: string }[]; names: string } {
  const sameTraveller = (a: Traveler, b: Traveler) => (a.person_id != null ? b.person_id === a.person_id : b.person_id == null && b.name.trim().toLowerCase() === a.name.trim().toLowerCase());
  const people = bookings.flatMap((b) => b.travelers).filter((t, i, all) => all.findIndex((o) => sameTraveller(t, o)) === i).map((t) => ({ id: t.person_id, name: t.name }));
  const first = people.map((p) => p.name.trim().split(/\s+/)[0]).filter(Boolean);
  const names = first.length > 1 ? `${first.slice(0, -1).join(", ")} & ${first[first.length - 1]}` : (first[0] ?? "");
  return { people, names };
}

export function nameList(names: string[]): string {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

export function cardLabel(trip: Trip, photos: number, distance: string): string {
  const people = nameList(tripPeople(trip).map((p) => p.name).filter(Boolean));
  return [trip.name, cardRange(trip), nightsWords(trip), distance, photos > 0 ? photoWords(photos) : "", people].filter(Boolean).join(", ");
}
