import type { AiSuggestion, Person, ReviewCandidate, SegmentBody } from "./api-types";
import { amountText, formatMoney } from "./money";
import { carAddress, DEFAULT_CURRENCY, DETAILS, differs, KINDS as FORM_KINDS, priceOf, type Kind } from "./segment-form";
import { clock, dayLabel, END_WORD, START_WORD } from "./trips";

const SECOND_LEVEL = new Set(["co", "com", "org", "net", "ac", "gov"]);

export function providerFrom(domain: string): string {
  const labels = domain.split(".").filter(Boolean);
  const name = labels.length >= 3 && SECOND_LEVEL.has(labels.at(-2) ?? "") ? labels.at(-3) : labels.at(-2) ?? labels[0] ?? "";
  return (name ?? "").split(/[-_]/).filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join(" ");
}

const TITLES = new Set(["mr", "mrs", "ms", "miss", "mstr", "master", "mx", "dr", "prof", "sir", "lady"]);

export function nameKey(name: string): string {
  const lower = name.toLowerCase();
  const [last, first] = lower.includes("/") ? lower.split("/", 2) : [null, lower];
  return `${first ?? ""} ${last ?? ""}`.split(/\W+/).filter((t) => t && !TITLES.has(t)).join(" ");
}

export function personFor(people: { id: number; display_name: string; legal_name: string | null; aliases: string[] }[], name: string): number | null {
  const wanted = nameKey(name);
  const found = wanted ? people.filter((p) => [p.display_name, p.legal_name ?? "", ...p.aliases].some((n) => n && nameKey(n) === wanted)) : [];
  return found.length === 1 ? found[0].id : null;
}

export const KINDS: [string, string][] = FORM_KINDS.filter(([key]) => key !== "visit").map(([key, name]) => [key, key === "hotel" ? "Hotel stay" : name]);

export const SHOWN: Record<string, string[]> = { flight: ["flight_number", "cabin"], hotel: ["address", "phone"], car: ["phone"], train: ["address"], parking: ["address"], cruise: ["address", "phone", "room", "ship", "deck"] };

export const detailLabel = (kind: string, key: string): string => DETAILS[kind as Kind].find(([k]) => k === key)?.[1] ?? key;

export type BookingDraft = {
  pick: number; suggested: boolean; parsed: boolean; kind: string; provider: string; confirmation: string; origin: string; destination: string; start: string; end: string;
  startZone: string; endZone: string; details: Record<string, string>; read: string[]; travelers: { name: string; seat: string }[]; sources: Record<string, string>;
  cost: string; currency: string; addressField: boolean; startDay: string; endDay: string;
};

const detailsOf = (s: AiSuggestion): Record<string, string> => ({ address: s.address ?? "", phone: s.phone ?? "", room: s.room ?? "", ship: s.ship ?? "", deck: s.deck ?? "", flight_number: s.flight_number ?? "", cabin: s.cabin ?? "" });

export const suggestedDraft = (senderDomain: string, s: AiSuggestion, pick: number): BookingDraft => ({
  pick, suggested: true, parsed: !!s.parsed, kind: s.kind, provider: s.provider ?? providerFrom(senderDomain), confirmation: s.confirmation ?? "", origin: s.origin,
  destination: s.destination ?? "", start: s.start_local.slice(0, 16), end: s.end_local.slice(0, 16), startZone: s.start_zone ?? "", endZone: s.end_zone ?? "", details: s.kind === "car" && s.address?.trim() === s.origin.trim() ? { ...detailsOf(s), address: "" } : detailsOf(s),
  read: Object.entries(detailsOf(s)).filter(([, v]) => v).map(([k]) => k), travelers: (s.travelers ?? []).map((t) => ({ ...t })), sources: s.sources ?? {},
  cost: s.price_minor && s.price_currency ? amountText(s.price_minor, s.price_currency) : "", currency: s.price_currency ?? DEFAULT_CURRENCY,
  addressField: s.kind === "car" && differs(s.address, s.origin), startDay: s.start_date ?? "", endDay: s.end_date ?? "" });

export const handDraft = (senderDomain: string): BookingDraft => ({ pick: 0, suggested: false, parsed: false, kind: "flight", provider: providerFrom(senderDomain), confirmation: "", origin: "", destination: "", start: "", end: "", startZone: "", endZone: "", details: {}, read: [], travelers: [], sources: {}, cost: "", currency: DEFAULT_CURRENCY, addressField: false, startDay: "", endDay: "" });

export const clearedFor = (kind: string): Partial<BookingDraft> => ({ kind, origin: "", destination: "", startZone: "", endZone: "", details: {}, read: [], sources: {}, addressField: false });

export type Held = { s: AiSuggestion; pick: number };

export function readings(suggestions: AiSuggestion[]): { main: Held; other?: Held }[] {
  const all: Held[] = suggestions.map((s, n) => ({ s, pick: n + 1 }));
  const out: { main: Held; other?: Held }[] = [];
  const seen = new Set<number>();
  for (const one of all) {
    if (seen.has(one.pick)) continue;
    const mark = one.s.alternative;
    const beside = mark === undefined ? [] : all.filter((x) => x.s.alternative === mark);
    const [first, second] = [beside.find((x) => x.s.parsed), beside.find((x) => !x.s.parsed)];
    if (first && second && beside.length === 2 && first.s.kind === second.s.kind) {
      seen.add(first.pick);
      seen.add(second.pick);
      out.push({ main: first, other: second });
    } else {
      seen.add(one.pick);
      out.push({ main: one });
    }
  }
  return out;
}

export const placeLabels = (kind: string): [string, string] => kind === "flight" ? ["From (airport code)", "To (airport code)"] : kind === "hotel" ? ["Hotel", ""] : kind === "parking" ? ["Lot", ""] : kind === "car" ? ["Pick-up", "Drop-off"] : kind === "cruise" ? ["Embarkation port", "Disembarkation port"] : ["From (station)", "To (station)"];

export const startLabel = (kind: string): string => (kind === "hotel" ? "Check-in" : kind === "parking" ? "Entry" : kind === "car" ? "Pick-up time" : "Departs");
export const endLabel = (kind: string): string => (kind === "hotel" ? "Check-out" : kind === "parking" ? "Exit" : kind === "car" ? "Drop-off time" : "Arrives");

export const fingerprint = (d: BookingDraft): string => JSON.stringify([d.kind, d.provider, d.confirmation, d.origin, d.destination, d.start, d.end, d.startZone, d.endZone,
  Object.entries(d.details).filter(([, v]) => v.trim()).sort(([a], [b]) => a.localeCompare(b)), d.travelers.map((t) => [t.name, t.seat.trim()]), d.cost, d.currency]);

export function bodyOf(d: BookingDraft, people: Person[]): SegmentBody | string {
  const flight = d.kind === "flight";
  const details = Object.fromEntries((SHOWN[d.kind] ?? []).map((key) => [key, (d.details[key] ?? "").trim()] as const).filter(([, v]) => v));
  const stay = d.kind === "hotel" || d.kind === "parking";
  const pickup = carAddress(d.details["address"], d.origin, undefined);
  if (d.kind === "car" && pickup) details["address"] = pickup;
  if (d.cost.trim() && (!/^[A-Za-z]{3}$/.test(d.currency.trim()) || priceOf(d) === null)) return "Enter the cost as an amount like 1240.00 and a three-letter currency code like USD";
  if (stay && !d.startZone.trim() && !details["address"]) return `Enter the ${d.kind === "hotel" ? "hotel" : "lot"}’s time zone (for example America/New_York), or its address to work it out from`;
  return { kind: d.kind as "flight" | "hotel" | "car" | "train" | "cruise" | "parking", start_local: d.start, end_local: d.end, provider: d.provider, confirmation: d.confirmation, origin: d.origin,
    destination: d.kind === "car" && !d.destination.trim() ? d.origin : d.destination, ...(Object.keys(details).length && { details }), ...(priceOf(d) && { price: priceOf(d) }),
    ...(flight && d.travelers.length && { travelers: d.travelers.map((t) => { const id = personFor(people, t.name); return { ...(id === null ? { person_id: null, name: t.name } : { person_id: id }), seat: t.seat.trim() || null }; }) }),
    ...(flight ? {} : stay ? { start_zone: d.startZone.trim() || null } : d.kind === "cruise" ? { start_zone: d.startZone, end_zone: d.endZone || d.startZone } : { ...(d.startZone && { start_zone: d.startZone }), ...(d.endZone && { end_zone: d.endZone }) }) };
}

const AIRPORT = /^[A-Za-z]{3}$/;
export const NOT_FOUND = "Not found in the email";
const LACKING = "Missing. Fill it in to add this booking.";
const NO_CODE = "Enter the airport’s three-letter code, like JFK.";

const lackingTime = (day: string): string => (day ? `Missing the time. The day in the email is ${dayLabel(`${day}T00:00`)}.` : LACKING);

export const daysWithoutTimes = (d: BookingDraft): Record<string, string> => ({
  ...(!d.start && d.startDay && { start: lackingTime(d.startDay) }), ...(!d.end && d.endDay && { end: lackingTime(d.endDay) }) });

export function missingIn(d: BookingDraft): Record<string, string> {
  const out: Record<string, string> = {};
  const stay = d.kind === "hotel" || d.kind === "parking";
  const airport = (code: string) => (!code.trim() ? LACKING : AIRPORT.test(code.trim()) ? "" : NO_CODE);
  const origin = d.kind === "flight" ? airport(d.origin) : d.origin.trim() ? "" : LACKING;
  if (origin) out.origin = origin;
  const destination = d.kind === "flight" ? airport(d.destination) : "";
  if (destination) out.destination = destination;
  if (!d.start) out.start = lackingTime(d.startDay);
  if (!d.end) out.end = lackingTime(d.endDay);
  if (stay && !d.startZone.trim() && !(d.details.address ?? "").trim()) out.address = "Missing. Add the address, or choose the time zone.";
  if (d.kind === "cruise" && !d.startZone.trim()) out.startZone = LACKING;
  return out;
}

export type SummaryRow = { field: string; label: string; lines: string[]; missing?: boolean; note?: string };

const moment = (local: string): string => `${dayLabel(local)}, ${clock(local)}`;

export function titleOf(d: BookingDraft): string {
  const [from, to] = [d.origin.trim(), d.destination.trim()];
  if (d.kind === "flight" || d.kind === "train") {
    const [a, b] = d.kind === "flight" ? [from.toUpperCase(), to.toUpperCase()] : [from, to];
    if (a && b) return `${a} → ${b}`;
    return a ? `From ${a}` : b ? `To ${b}` : d.kind === "flight" ? "Flight" : "Train";
  }
  if (d.kind === "cruise") return [d.details.ship?.trim() || d.provider.trim(), from].filter(Boolean).join(" · ") || "Cruise";
  if (d.kind === "car") return [d.provider.trim(), from].filter(Boolean).join(" · ") || "Car rental";
  return from || d.provider.trim() || (d.kind === "parking" ? "Parking" : "Hotel stay");
}

export function summaryOf(d: BookingDraft, showCosts: boolean): SummaryRow[] {
  const missing = missingIn(d);
  const kind = d.kind as Kind;
  const title = titleOf(d);
  const flight = kind === "flight";
  const rows: SummaryRow[] = [];
  const known = (field: string, label: string, ...lines: (string | undefined)[]) => {
    const said = lines.map((l) => (l ?? "").trim()).filter(Boolean);
    if (said.length) rows.push({ field, label, lines: said });
    return said.length > 0;
  };
  const place = (field: string, label: string, value: string, shown: boolean) => {
    if (missing[field]) rows.push({ field, label, lines: value.trim() ? [value.trim()] : [], missing: true });
    else if (!shown) known(field, label, value);
  };
  const time = (field: "start" | "end", label: string, local: string, day: string, where = "") => {
    if (local) known(field, label, moment(local), where);
    else rows.push({ field, label, lines: [], missing: true, ...(day && { note: `${dayLabel(`${day}T00:00`)}, no time` }) });
  };
  if (flight && d.suggested && !d.details.flight_number?.trim()) rows.push({ field: "flight_number", label: "Flight number", lines: [], note: NOT_FOUND });
  const [fromWord, toWord] = kind === "hotel" ? ["Hotel", ""] : kind === "parking" ? ["Lot", ""] : kind === "car" ? ["Pick-up place", ""] : ["From", "To"];
  place("origin", fromWord, d.origin, true);
  if (flight) place("destination", toWord, d.destination, true);
  time("start", START_WORD[kind], d.start, d.startDay, kind === "car" ? d.origin : "");
  time("end", END_WORD[kind], d.end, d.endDay, kind === "car" ? d.destination.trim() || d.origin : kind === "cruise" ? d.destination : "");
  if (kind === "hotel" || kind === "parking") place("address", "Address", d.details.address ?? "", false);
  else if (kind === "car" ? d.addressField : !flight) known("address", kind === "car" ? "Pick-up address" : detailLabel(kind, "address"), d.details.address);
  if (missing.startZone) rows.push({ field: "startZone", label: "Time zone", lines: [], missing: true });
  if (d.suggested && !d.provider.trim()) rows.push({ field: "provider", label: flight ? "Airline" : "Booked with", lines: [], note: NOT_FOUND });
  else if (!flight && !title.startsWith(d.provider.trim())) known("provider", "Booked with", d.provider);
  if (!known("confirmation", "Confirmation", d.confirmation) && d.suggested) rows.push({ field: "confirmation", label: "Confirmation", lines: [], note: NOT_FOUND });
  known("travelers", d.travelers.length > 1 ? "Travellers" : "Traveller", ...d.travelers.map((t) => [t.name, t.seat.trim() && `seat ${t.seat.trim()}`].filter(Boolean).join(" · ")));
  for (const key of ["cabin", "room", "deck", "phone"]) if (flight ? key === "cabin" : (SHOWN[kind] ?? []).includes(key)) known(key, detailLabel(kind, key), d.details[key]);
  if (showCosts && d.cost.trim()) {
    const price = priceOf(d);
    known("cost", "Price", price ? formatMoney(price.amount_minor, price.currency) : `${d.cost} ${d.currency}`);
  }
  return rows;
}

type Compared = BookingDraft & { base: string };

export type Confirming = {
  key: number; draft: Compared & { other?: Compared }; state: "open" | "added" | "skipped"; editing: boolean; tried: boolean; busy: boolean; error: string;
  same: ReviewCandidate | null; joined: boolean; segmentId: number | null; tripId: number | null;
};

let made = 0;
const compared = (d: BookingDraft): Compared => ({ ...d, base: fingerprint(d) });

export const confirming = (draft: BookingDraft, other?: BookingDraft): Confirming => ({
  key: ++made, draft: { ...compared(draft), ...(other && { other: compared(other) }) }, state: "open", editing: false, tried: false, busy: false, error: "",
  same: null, joined: false, segmentId: null, tripId: null });
