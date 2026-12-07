import type { AirportLounges, Lounge, LoungeCorrection, LoungeCorrectionBody, LoungeSettings, Segment, SegmentLounges } from "../src/lib/api-types";

const AIRSIDE: Record<string, string[][]> = { LHR: [["2", "3"], ["5"]], JFK: [["7", "8"], ["4"]] };
const key = (terminal: string | null | undefined): string => (terminal ?? "").toLowerCase().replace(/terminal|[\s.]/g, "");

type Listed = Omit<Lounge, "accessible" | "via" | "other_terminal" | "security_again" | "corrected">;
const lounge = (name: string, terminal: string, side: "airside" | "landside", location: string, gates: string[], networks: string[], hours: string): Listed => ({ name, terminal, side, location, gates, networks, hours });

const LISTED: Record<string, Listed[]> = {
  LHR: [
    lounge("Admirals Club", "3", "airside", "Past security, up the escalator by the main shops", ["A10", "A18"], ["Admirals Club"], "5:00 am to 9:30 pm"),
    lounge("Plaza Lounge", "3", "airside", "Opposite the B gates, near the food hall", ["B32", "B40"], ["Priority Pass", "other: Plaza Premium"], "5:30 am to 10:00 pm"),
    lounge("Skyline Lounge", "3", "airside", "Level 2, by the A gates", ["A12", "A20"], ["Amex Centurion"], "6:00 am to 9:00 pm"),
    lounge("Garden Club", "3", "landside", "Before security, arrivals level", [], ["Priority Pass"], "6:00 am to 8:00 pm"),
    lounge("Terminal Five Club", "5", "airside", "Mezzanine above the B gates", ["B35"], ["Priority Pass", "United Club"], "4:30 am to 10:30 pm"),
  ],
  JFK: [
    lounge("Admirals Club", "8", "airside", "Beside gate 6, past the central atrium", ["6", "8"], ["Admirals Club"], "4:30 am to 11:00 pm"),
    lounge("Terrace Lounge", "8", "airside", "Upper level, by the food court", ["2", "4"], ["Priority Pass"], "5:00 am to 10:00 pm"),
    lounge("Summit Lounge", "4", "airside", "Concourse B, beside gate B20", ["B20", "B22"], ["Amex Centurion", "Delta Sky Club"], "5:00 am to 11:00 pm"),
    lounge("United Club", "7", "airside", "Next to gate 7", ["7", "9"], ["United Club"], "5:00 am to 9:00 pm"),
  ],
  SFO: [
    lounge("Harbor Lounge", "International", "airside", "Boarding area A, by the bay windows", ["A8", "A10"], ["Priority Pass"], "5:00 am to 10:00 pm"),
    lounge("Centurion Lounge", "3", "airside", "Near gate F10, upper level", ["F10", "F12"], ["Amex Centurion"], "5:00 am to 10:00 pm"),
    lounge("United Club", "3", "airside", "Concourse F, by gate F6", ["F6"], ["United Club", "Chase Sapphire Lounge"], "4:30 am to 10:30 pm"),
  ],
  MCO: [lounge("Sunrise Lounge", "B", "airside", "Airside 1, level 3", [], ["Priority Pass"], "5:30 am to 9:00 pm")],
  AKL: [lounge("Southern Cross Lounge", "International", "airside", "Past duty free, up one level", [], ["Priority Pass", "other: Qantas Club"], "Open for departures")],
  CDG: [lounge("Orangerie Salon", "2E", "airside", "Hall L, near gate L36", ["L36"], ["Priority Pass"], "6:00 am to 10:00 pm")],
};

export const KNOWN = ["Amex Centurion", "Admirals Club", "Chase Sapphire Lounge", "Priority Pass", "Capital One Lounge", "Delta Sky Club", "United Club"];
const HOUSEHOLD = ["Priority Pass", "Admirals Club"];

const OTHER = "other: ";
const corrections = new Map<string, string[]>();
const keyed = (iata: string, name: string, terminal: string | null | undefined): string => [iata, name.toLowerCase().replace(/[^a-z0-9]/g, ""), key(terminal)].join("|");

export function correctLounge(body: LoungeCorrectionBody): LoungeCorrection | null {
  const iata = body.iata.toUpperCase();
  const found = (LISTED[iata] ?? []).find((one) => one.name === body.name && (one.terminal ?? null) === (body.terminal ?? null));
  if (!found) return null;
  if (body.networks === null) corrections.delete(keyed(iata, found.name, found.terminal));
  else corrections.set(keyed(iata, found.name, found.terminal), KNOWN.filter((n) => body.networks?.includes(n)));
  return { iata, name: body.name, terminal: body.terminal, networks: corrections.get(keyed(iata, found.name, found.terminal)) ?? null };
}

export const loungeSettings: LoungeSettings = { ollama_ready: true, searxng_url: "http://searxng.home.invalid", enabled: true, known: KNOWN, networks: HOUSEHOLD };

export function loungesFor(segment: Segment, asOf: string): SegmentLounges {
  const iata = (segment.origin ?? "").toUpperCase();
  const read = new Date(Date.parse(`${asOf}T12:00:00Z`) - 2 * 86_400_000).toISOString();
  const terminal = segment.details?.terminal ?? null;
  const mine = key(terminal);
  const groups = AIRSIDE[iata] ?? [];
  const home = (t: string): number => groups.findIndex((g) => g.some((each) => key(each) === t));
  const shown = (LISTED[iata] ?? []).map((read): Lounge => {
    const fixed = corrections.get(keyed(iata, read.name, read.terminal));
    const one = fixed ? { ...read, networks: [...fixed, ...read.networks.filter((n) => n.startsWith(OTHER))] } : read;
    const via = one.networks.filter((n) => HOUSEHOLD.includes(n));
    const theirs = key(one.terminal);
    const other = mine !== "" && theirs !== "" && mine !== theirs;
    const apart = home(mine) >= 0 && home(theirs) >= 0 && home(mine) !== home(theirs);
    return { ...one, corrected: fixed !== undefined, accessible: via.length > 0, via, other_terminal: other, security_again: one.side === "landside" || (other && apart) };
  }).sort((a, b) => Number(b.accessible) - Number(a.accessible) || Number(a.security_again) - Number(b.security_again) || Number(a.other_terminal) - Number(b.other_terminal));
  const airport: AirportLounges = {
    iata, role: "departure", fetched_at: read, failed: false, failure: null, refreshing: false, lounges: shown,
    sources: [`https://example.com/lounges/${iata.toLowerCase()}`, "https://example.org/airport-guides/lounges"],
  };
  return { enabled: true, priority_pass: HOUSEHOLD.includes("Priority Pass"), terminal, gate: null, airports: [airport], nearest: null };
}
