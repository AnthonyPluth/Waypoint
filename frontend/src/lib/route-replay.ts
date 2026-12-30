import { geoBounds, geoDistance, geoEqualEarth, type GeoProjection } from "d3-geo";
import type { Geometry } from "geojson";
import type { Segment, Trip, TripPlaces } from "./api-types";
import { countryName } from "./stats";
import { bookingCards, bookingName, clock, dayLabel, END_WORD, headline, instant, isPast, START_WORD, untimed } from "./trips";

export type Kind = Segment["kind"];
export type StopKind = "airport" | "stay" | "place" | "home";
export type Stop = { name: string; city: string; code: string | null; kind: StopKind; latitude: number; longitude: number; from: string; to: string; via: Kind | null };
export type Spot = { x: number; y: number };
export type Vehicle = "plane" | "car" | "boat";
export type Track = { points: Spot[]; along: number[] };
export type Leg = { d: string; flight: boolean; vehicle: Vehicle; from: Spot; control: Spot; to: Spot; road: Track | null };
export type Box = { x: number; y: number; w: number; h: number };
export type Moment = { word: string; local: string; timed: boolean };
export type PreviewStop = Stop & { moments: Moment[] };
export type Preview = { stops: PreviewStop[]; missing: string[] };
type Visit = PreviewStop & { exact?: boolean; rental?: boolean };
type Point = { name: string; city?: string; code?: string | null; kind?: StopKind; latitude: number; longitude: number; exact?: boolean };

export const MIN_SPAN_DEGREES = 10;
export const SAME_PLACE_KM = 30;
export const CROWDED_PX = 14;
export const NUDGE_PX = 13;
export const BOW = 0.22;
export const LOCAL_BOW = 0.1;
export const ZOOM_UNITS = 0.35;
export const MIN_ZOOM_SHARE = 0.25;
export const MIN_MS = 6000;
export const MAX_MS = 120000;
export const SINGLE_STOP_MS = 4000;
export const PER_STOP_MS = 2000;
export const SLOW_AFTER_STOPS = 6;
export const SLOW_PER_STOP_MS = 4000;
export const LABEL_HOLD_MS = 1750;
export const SCRUB_STEPS = 4000;
export const HEADING_UNITS = 6;

const EARTH_KM = 6371;
const key = (text: string | null | undefined): string => (text ?? "").trim().toLowerCase();
const head = (text: string): string => text.split(",")[0].trim();

export const replayMs = (stops: number): number => stops <= 1 ? SINGLE_STOP_MS : Math.min(MAX_MS, Math.max(MIN_MS, Math.min(stops, SLOW_AFTER_STOPS) * PER_STOP_MS + Math.max(0, stops - SLOW_AFTER_STOPS) * SLOW_PER_STOP_MS));

export const distanceKm = (a: Point, b: Point): number => geoDistance([a.longitude, a.latitude], [b.longitude, b.latitude]) * EARTH_KM;

function finder(places: TripPlaces) {
  const airports = new Map(places.airports.map((a) => [a.code.toUpperCase(), a]));
  const cities = new Map(places.cities.map((c) => [key(c.city), c]));
  const airportCities = new Map(places.airports.map((a) => [key(a.city), a]));
  const airport = (code: string | null): Point | null => {
    const found = airports.get((code ?? "").trim().toUpperCase());
    return found ? { name: found.city, code: found.code.toUpperCase(), kind: "airport", latitude: found.latitude, longitude: found.longitude } : null;
  };
  const city = (text: string | null): Point | null => {
    const found = cities.get(key(text)) ?? cities.get(key(head(text ?? ""))) ?? airportCities.get(key(text)) ?? airportCities.get(key(head(text ?? "")));
    return found && text ? { name: head(text), latitude: found.latitude, longitude: found.longitude } : null;
  };
  const stored = new Map(places.stays.map((p) => [p.segment_id, p]));
  const stay = (s: Segment, text: string | null): Point | null => {
    const found = stored.get(s.id);
    return found ? { name: head(text ?? "") || head(s.origin ?? "") || "Stay", latitude: found.latitude, longitude: found.longitude, exact: true } : null;
  };
  return { airport, city, stay };
}

const liveOf = (trip: Trip): Segment[] => trip.segments.filter((s) => s.status !== "cancelled");

const byCountries = (trip: Trip): boolean => {
  const live = liveOf(trip).filter((s) => s.kind !== "parking");
  return live.length > 0 && live.every((s) => s.kind === "visit");
};

const dateOrder = (a: Segment, b: Segment): number => a.start_local.localeCompare(b.start_local) || a.end_local.localeCompare(b.end_local) || a.id - b.id;

export function maxStops(trip: Trip): number {
  const countries = byCountries(trip);
  return liveOf(trip).reduce((n, s) => {
    if (s.kind === "visit") return countries ? n + 1 : n;
    if (s.kind === "parking") return n;
    if (s.kind === "flight" || s.kind === "train") return n + 2;
    if (s.kind === "cruise") return n + 2 + s.itinerary.length;
    return n + 1;
  }, 0);
}

export const isRoadTrip = (trip: Trip): boolean => !trip.segments.some((s) => s.status !== "cancelled" && (s.kind === "flight" || s.kind === "train" || s.kind === "cruise"));

export const worthLocating = (trip: Trip, today: string): boolean => isPast(trip, today) && maxStops(trip) >= 2;

const mappable = (trip: Trip): boolean => maxStops(trip) >= 2 || liveOf(trip).some((s) => s.kind === "hotel");

export const worthMapping = (trip: Trip, today: string): boolean => isPast(trip, today) && mappable(trip);

export const worthPreviewing = (trip: Trip, today: string): boolean => !isPast(trip, today) && mappable(trip);

type Side = "start" | "end";

const unique = (moments: Moment[]): Moment[] =>
  moments.filter((m, i) => moments.findIndex((o) => o.word === m.word && o.local === m.local && o.timed === m.timed) === i);

const momentsOf = (bookings: Segment[], ...sides: Side[]): Moment[] =>
  sides.flatMap((side) => unique(bookings.map((s) => ({
    word: side === "start" ? START_WORD[s.kind] : END_WORD[s.kind],
    local: side === "start" ? s.start_local : s.end_local,
    timed: s.kind !== "visit" && !untimed(s),
  }))));

const portMoments = (port: Segment["itinerary"][number]): Moment[] => [
  ...(port.arrive_local ? [{ word: "Arrives", local: port.arrive_local, timed: true }] : []),
  ...(port.depart_local ? [{ word: "Leaves", local: port.depart_local, timed: true }] : []),
];

const unplacedName = (s: Segment): string => (s.kind === "flight" || s.kind === "train" ? bookingName(s) : headline(s));

function visitsOf(trip: Trip, places: TripPlaces, bookings?: Map<number, Segment[]>): { visits: Visit[]; missing: string[] } {
  const { airport, city, stay } = finder(places);
  const countries = byCountries(trip);
  const live = liveOf(trip).filter((s) => s.kind !== "parking" && (s.kind !== "visit" || countries))
    .sort((a, b) => (countries ? dateOrder(a, b) : instant(a.start_local, a.start_zone) - instant(b.start_local, b.start_zone) || a.id - b.id));
  const flies = live.some((s) => s.kind === "flight");
  const out: Visit[] = [];
  const missing: string[] = [];
  for (const s of live) {
    const at = (...sides: Side[]): Moment[] => (bookings ? momentsOf(bookings.get(s.id) ?? [s], ...sides) : []);
    const before = out.length;
    const lost: (string | null)[] = [];
    const add = (p: Point | null, text: string | null, from: string, to: string, via: Kind | null, moments: Moment[], rental = false) => {
      if (p) out.push({ ...p, city: p.city ?? p.name, code: p.code ?? null, kind: p.kind ?? "place", from, to, via, moments, ...(rental ? { rental } : {}) });
      else lost.push(text);
    };
    if (s.kind === "flight") {
      add(airport(s.origin), s.origin, s.start_local, s.start_local, null, at("start"));
      add(airport(s.destination), s.destination, s.end_local, s.end_local, "flight", at("end"));
    } else if (s.kind === "visit") {
      add(stay(s, countryName(s.destination ?? "")), null, s.start_local, s.end_local, null, at("start", "end"));
    } else if (s.kind === "hotel") {
      const found = stay(s, s.destination) ?? city(s.destination);
      add(found && { ...found, kind: "stay", city: found.name, name: head(s.origin ?? "") || found.name }, null, s.start_local, s.end_local, null, at("start", "end"));
    } else if (s.kind === "car") {
      if (!flies) add(stay(s, s.destination ?? s.origin) ?? city(s.destination) ?? city(s.origin), null, s.start_local, s.end_local, null, at("start", "end"), true);
    } else if (s.kind === "train") {
      add(city(s.origin), s.origin, s.start_local, s.start_local, null, at("start"));
      add(stay(s, s.destination) ?? city(s.destination), s.destination, s.end_local, s.end_local, "train", at("end"));
    } else {
      add(stay(s, s.origin) ?? city(s.origin), s.origin, s.start_local, s.start_local, null, at("start"));
      for (const port of s.itinerary) add(city(port.name), port.name, port.arrive_local ?? s.start_local, port.depart_local ?? port.arrive_local ?? s.end_local, "cruise", portMoments(port));
      const returnsToEmbarkation = s.destination && key(s.destination) === key(s.origin) ? stay(s, s.destination) : null;
      add(returnsToEmbarkation ?? city(s.destination), s.destination, s.end_local, s.end_local, "cruise", at("end"));
    }
    if (bookings && lost.length) missing.push(...(out.length > before ? lost.map((text) => text?.trim() || unplacedName(s)) : [unplacedName(s)]));
  }
  return { visits: out.filter((v) => !v.rental || !out.some((o) => !o.rental && samePlace(v, o))), missing: [...new Set(missing)] };
}

const samePlace = (a: Point, b: Point): boolean =>
  a.exact && b.exact ? distanceKm(a, b) < SAME_PLACE_KM : key(a.name) === key(b.name) || distanceKm(a, b) < SAME_PLACE_KM;

const sameStop = (a: Visit, b: Visit): boolean => {
  if (a.kind === "airport" && b.kind === "airport") return a.code === b.code;
  if (a.kind === b.kind || a.kind === "place" || b.kind === "place") return samePlace(a, b);
  return false;
};

function wrapAtHome(merged: Visit[], trip: Trip, places: TripPlaces): void {
  const first = merged[0], last = merged.at(-1);
  if (!places.home || !first || !last || !isRoadTrip(trip)) return;
  const { city, latitude, longitude } = places.home;
  const at: Visit = { name: city, city, code: null, kind: "home", latitude, longitude, from: "", to: "", via: null, moments: [] };
  if (!samePlace(at, first)) merged.unshift({ ...at, from: first.from, to: first.from });
  if (!samePlace(at, last)) merged.push({ ...at, from: last.to, to: last.to });
}

export function stopsOf(trip: Trip, places: TripPlaces): Stop[] {
  const merged: Visit[] = [];
  for (const v of visitsOf(trip, places).visits) {
    const last = merged.at(-1);
    if (last && sameStop(last, v)) {
      const upgrade = last.kind === "place" && v.kind !== "place";
      const { from, to, via } = last;
      Object.assign(last, upgrade ? v : {});
      last.from = from < v.from ? from : v.from;
      last.to = to > v.to ? to : v.to;
      last.via = via ?? v.via;
    } else merged.push({ ...v });
  }
  wrapAtHome(merged, trip, places);
  return merged.map(({ moments: _moments, ...stop }) => stop);
}

const sameCall = (a: Visit, b: Visit): boolean =>
  a.kind === b.kind && (a.kind === "airport" ? a.code === b.code : a.kind === "place" && key(a.name) === key(b.name));

export function previewOf(trip: Trip, places: TripPlaces): Preview {
  const cards = bookingCards(liveOf(trip));
  const once = { ...trip, segments: cards.map((c) => c.lead) };
  const { visits, missing } = visitsOf(once, places, new Map(cards.map((c) => [c.lead.id, c.segments])));
  const merged: Visit[] = [];
  for (const v of visits) {
    const last = merged.at(-1);
    if (last && sameCall(last, v)) {
      last.moments = unique([...last.moments, ...v.moments]);
      last.to = v.to;
    } else merged.push({ ...v });
  }
  wrapAtHome(merged, once, places);
  return { stops: merged, missing };
}

export const momentText = (m: Moment): string => `${dayLabel(m.local)}${m.timed ? `, ${clock(m.local)}` : ""}`;

export const canReplay = (trip: Trip, today: string, places: TripPlaces | null): boolean =>
  places !== null && worthMapping(trip, today) && stopsOf(trip, places).length >= 1;

const locale = () => (typeof navigator !== "undefined" && navigator.language) || "en-US";

export function datesOf(from: string, to: string, year: number, weekday = false): string {
  const first = Date.parse(`${from.slice(0, 10)}T00:00:00Z`), last = Date.parse(`${to.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(first) || Number.isNaN(last)) return "";
  const sameYear = new Date(first).getUTCFullYear() === year && new Date(last).getUTCFullYear() === year;
  const format = new Intl.DateTimeFormat(locale(), { timeZone: "UTC", ...(weekday ? { weekday: "short" } : {}), month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
  return first === last ? format.format(first) : format.formatRange(first, last);
}

export const stopDates = (stop: Pick<Stop, "from" | "to">, year: number): string => datesOf(stop.from, stop.to, year);

export function stopTitle(stop: Stop): string {
  if (stop.kind === "airport") return `${stop.name} (${stop.code})`;
  if (stop.kind === "home") return stop.name;
  if (stop.kind === "stay") return key(stop.city) === key(stop.name) ? `Stay in ${stop.name}` : `Stay: ${stop.name}, ${stop.city}`;
  return stop.name;
}

export const previewTitle = (stop: Stop): string =>
  stop.kind === "stay" ? (key(stop.city) === key(stop.name) ? stop.name : `${stop.name}, ${stop.city}`) : stopTitle(stop);

export const stopLine = (stop: Stop, year: number): string => `${stopTitle(stop)}, ${stopDates(stop, year)}`;

const lonLat = (s: Pick<Point, "latitude" | "longitude">): [number, number] => [s.longitude, s.latitude];

const DRIVE_DECIMALS = 4;
type LatLon = Pick<Stop, "latitude" | "longitude">;

export const driveKey = (a: LatLon, b: LatLon): string =>
  `${a.latitude.toFixed(DRIVE_DECIMALS)},${a.longitude.toFixed(DRIVE_DECIMALS)}>${b.latitude.toFixed(DRIVE_DECIMALS)},${b.longitude.toFixed(DRIVE_DECIMALS)}`;

export function legsOf(stops: Stop[], projection: GeoProjection): Leg[] {
  const spots = positions(stops, projection);
  const out: Leg[] = [];
  for (let i = 1; i < stops.length; i++) {
    const from = spots[i - 1], to = spots[i];
    const flight = stops[i].via === "flight";
    const length = Math.hypot(to.x - from.x, to.y - from.y);
    const bow = length * (flight ? BOW : stops[i].via === null ? 0 : LOCAL_BOW);
    const control = length === 0 ? from : { x: (from.x + to.x) / 2 + ((to.y - from.y) / length) * bow, y: (from.y + to.y) / 2 - ((to.x - from.x) / length) * bow };
    const vehicle: Vehicle = flight ? "plane" : stops[i].via === "cruise" ? "boat" : "car";
    out.push({ vehicle, d: `M${from.x.toFixed(1)},${from.y.toFixed(1)} Q${control.x.toFixed(1)},${control.y.toFixed(1)} ${to.x.toFixed(1)},${to.y.toFixed(1)}`, flight, from, control, to, road: null });
  }
  return out;
}

export function planeAt(leg: Leg, t: number): { x: number; y: number; angle: number } {
  const u = 1 - t;
  const x = u * u * leg.from.x + 2 * u * t * leg.control.x + t * t * leg.to.x;
  const y = u * u * leg.from.y + 2 * u * t * leg.control.y + t * t * leg.to.y;
  const dx = 2 * u * (leg.control.x - leg.from.x) + 2 * t * (leg.to.x - leg.control.x);
  const dy = 2 * u * (leg.control.y - leg.from.y) + 2 * t * (leg.to.y - leg.control.y);
  return { x, y, angle: (Math.atan2(dy, dx) * 180) / Math.PI };
}

export function moverAt(leg: Leg, t: number): { x: number; y: number; angle: number } {
  if (!leg.road) return planeAt(leg, t);
  const { points, along } = leg.road;
  const total = along[along.length - 1];
  const at = (d: number): Spot => {
    const target = Math.min(total, Math.max(0, d));
    let k = 1;
    while (k < points.length - 1 && along[k] < target) k++;
    const span = along[k] - along[k - 1];
    const u = span === 0 ? 0 : (target - along[k - 1]) / span;
    return { x: points[k - 1].x + (points[k].x - points[k - 1].x) * u, y: points[k - 1].y + (points[k].y - points[k - 1].y) * u };
  };
  const here = total * Math.min(1, Math.max(0, t));
  const ahead = at(here + HEADING_UNITS), behind = at(here - HEADING_UNITS), now = at(here);
  return { x: now.x, y: now.y, angle: (Math.atan2(ahead.y - behind.y, ahead.x - behind.x) * 180) / Math.PI };
}

export function routeProjection(stops: Stop[], width: number, height: number, padding = { x: 100, y: 76 }, base: () => GeoProjection = geoEqualEarth): GeoProjection {
  const points = stops.map(lonLat);
  const geometries: Geometry[] = [{ type: "MultiPoint", coordinates: points }];
  for (let i = 1; i < points.length; i++) geometries.push({ type: "LineString", coordinates: [points[i - 1], points[i]] });
  const [[west, south], [east, north]] = geoBounds({ type: "GeometryCollection", geometries });
  const spanLon = ((east - west) % 360 + 360) % 360, spanLat = north - south;
  if (spanLon < MIN_SPAN_DEGREES || spanLat < MIN_SPAN_DEGREES) {
    const lon = west + spanLon / 2, lat = (north + south) / 2, half = MIN_SPAN_DEGREES / 2;
    geometries.push({ type: "MultiPoint", coordinates: [[lon - half, Math.max(-80, lat - half)], [lon + half, Math.min(80, lat + half)]] });
  }
  return base().fitExtent([[padding.x, padding.y], [width - padding.x, height - padding.y]], { type: "GeometryCollection", geometries });
}

export function positions(stops: Stop[], projection: GeoProjection): Spot[] {
  return stops.map((s) => {
    const at = projection(lonLat(s));
    return { x: at?.[0] ?? 0, y: at?.[1] ?? 0 };
  });
}

export function markerNudges(stops: Stop[], spots: Spot[], zoom: number): Spot[] {
  return spots.map((p, i) => {
    if (stops[i].kind !== "stay") return { x: 0, y: 0 };
    const crowd = spots.slice(0, i).filter((q) => Math.hypot(p.x - q.x, p.y - q.y) * zoom < CROWDED_PX).length;
    if (crowd === 0) return { x: 0, y: 0 };
    const angle = -Math.PI / 4 + (crowd - 1) * (Math.PI / 2);
    return { x: NUDGE_PX * Math.cos(angle), y: NUDGE_PX * Math.sin(angle) };
  });
}

export type NumberMark = { label: string; at: Spot; stops: number[] };

const MARK_SIZE = 24;
const MARK_GAP = 2;
const MARK_CHARACTER = 7.5;
const MARK_PADDING = 14;

const markWidth = (label: string): number => Math.max(MARK_SIZE, label.length * MARK_CHARACTER + MARK_PADDING);

export function numberLabel(stops: number[]): string {
  const runs: [number, number][] = [];
  for (const n of [...stops].sort((a, b) => a - b).map((i) => i + 1)) {
    const run = runs.at(-1);
    if (run && n === run[1] + 1) run[1] = n;
    else runs.push([n, n]);
  }
  return runs.map(([a, b]) => (a === b ? `${a}` : `${a}–${b}`)).join(", ");
}

export function numberMarks(spots: Spot[], scale: number): NumberMark[] {
  const made = (stops: number[]): NumberMark => ({
    label: numberLabel(stops),
    at: { x: stops.reduce((n, i) => n + spots[i].x, 0) / stops.length, y: stops.reduce((n, i) => n + spots[i].y, 0) / stops.length },
    stops,
  });
  const touch = (a: NumberMark, b: NumberMark): boolean =>
    Math.abs(a.at.x - b.at.x) * scale < (markWidth(a.label) + markWidth(b.label)) / 2 + MARK_GAP && Math.abs(a.at.y - b.at.y) * scale < MARK_SIZE + MARK_GAP;
  let marks = spots.map((_, i) => made([i]));
  for (;;) {
    const a = marks.findIndex((m, i) => marks.some((o, k) => k > i && touch(m, o)));
    if (a < 0) return marks;
    const b = marks.findIndex((m, k) => k > a && touch(marks[a], m));
    const both = made([...marks[a].stops, ...marks[b].stops].sort((x, y) => x - y));
    marks = marks.filter((_, i) => i !== a && i !== b);
    marks.splice(a, 0, both);
  }
}

export const legProgress = (leg: number, stops: number, progress: number): number => Math.min(1, Math.max(0, progress * (stops - 1) - leg));

export const reached = (stop: number, stops: number, progress: number): boolean => stop === 0 || progress * (stops - 1) >= stop - 1e-9;

export const activeStop = (stops: number, progress: number): number => Math.min(stops - 1, Math.max(0, Math.floor(progress * (stops - 1) + 1e-9)));

export function labelLit(stop: number, stops: number, progress: number, held: boolean): boolean {
  if (stop === stops - 1 || !reached(stop, stops, progress)) return false;
  if (held && progress < 1 && stop === activeStop(stops, progress)) return true;
  const hold = Math.min(0.85, LABEL_HOLD_MS / (replayMs(stops) / (stops - 1)));
  return progress * (stops - 1) - stop < hold;
}

export type LocalRun = { from: number; to: number };

export function localRuns(stops: Stop[]): LocalRun[] {
  const runs: LocalRun[] = [];
  for (let k = 0; k < stops.length - 1; k++) {
    if (stops[k].via !== "flight" || stops[k + 1].via === "flight") continue;
    let m = k + 1;
    while (m + 1 < stops.length && stops[m + 1].via !== "flight") m++;
    runs.push({ from: k, to: m });
    k = m - 1;
  }
  return runs;
}

const smooth = (t: number): number => {
  const c = Math.min(1, Math.max(0, t));
  return c * c * (3 - 2 * c);
};

function zoomOnto(spot: Spot, width: number, height: number, share: number): Box {
  const w = width * MIN_ZOOM_SHARE, h = height * MIN_ZOOM_SHARE;
  const x = Math.min(width - w, Math.max(0, spot.x - w / 2)), y = Math.min(height - h, Math.max(0, spot.y - h / 2));
  return { x: x * share, y: y * share, w: width + (w - width) * share, h: height + (h - height) * share };
}

export function cameraAt(stops: Stop[], spots: Spot[], width: number, height: number, progress: number, legs: Leg[] = []): Box {
  const full: Box = { x: 0, y: 0, w: width, h: height };
  if (stops.length === 1) return zoomOnto(spots[0], width, height, smooth(progress));
  const units = progress * (stops.length - 1);
  let best = 0;
  let target = full;
  for (const run of localRuns(stops)) {
    if (units < run.from || units > run.to) continue;
    const share = Math.min(smooth((units - run.from) / ZOOM_UNITS), smooth((run.to - units) / ZOOM_UNITS));
    if (share <= best) continue;
    const area = [...spots.slice(run.from, run.to + 1), ...legs.slice(run.from, run.to).flatMap((l) => l.road?.points ?? [])];
    const xs = area.map((p) => p.x), ys = area.map((p) => p.y);
    const w = Math.min(width, Math.max(width * MIN_ZOOM_SHARE, (Math.max(...xs) - Math.min(...xs)) * 1.6, ((Math.max(...ys) - Math.min(...ys)) * 1.6 * width) / height));
    const h = (w * height) / width;
    const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
    best = share;
    target = { x: Math.min(width - w, Math.max(0, cx - w / 2)), y: Math.min(height - h, Math.max(0, cy - h / 2)), w, h };
  }
  return { x: full.x + (target.x - full.x) * best, y: full.y + (target.y - full.y) * best, w: width + (target.w - width) * best, h: height + (target.h - height) * best };
}
