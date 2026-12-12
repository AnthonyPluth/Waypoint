import { describe, expect, it } from "vitest";
import type { FlightStatus } from "./api-types";
import { bookingTimes, flightCardView, rowMeta } from "./flightcard";
import { flightLiveView } from "./flightlive";
import { heroView } from "./flighthero";
import { instant, LANDED_SEEN_BY_A_PHONE, passHeadline } from "./trips";
import { segment } from "../test/fixtures";

const DEN = "America/Denver";
const booked = segment({
  id: 3, provider: "Example Air", origin: "DEN", destination: "GJT", start_local: "2025-06-12T09:40", start_zone: DEN, end_local: "2025-06-12T10:52", end_zone: DEN,
  details: { flight_number: "EA 214" }, travelers: [],
});
const NOW = instant("2025-06-12T10:20", DEN);
const phoneStatus = (extra: Partial<FlightStatus> = {}): FlightStatus => ({
  segment_id: 3, state: "landed", origin: "DEN", destination: "GJT", dep_scheduled: "2025-06-12T09:40", dep_estimated: null, dep_actual: "2025-06-12T09:46", dep_zone: DEN,
  dep_terminal: null, dep_gate: null, arr_scheduled: "2025-06-12T10:52", arr_estimated: null, arr_actual: null, arr_zone: DEN, arr_terminal: null, arr_gate: null,
  arr_baggage: null, dep_check_in: null, delay_minutes: 6, fetched_at: new Date(NOW - 60_000).toISOString(), seen_by_phone: true, ...extra,
});
const input = (status: FlightStatus | undefined) => ({ segment: booked, status, liveOn: true, now: NOW, online: true, city: (code: string) => code });

describe("a landing that a phone saw", () => {
  it("says so in the headline of the flight page and shows no landing time", () => {
    const view = flightLiveView(input(phoneStatus()));
    expect(view.card.state).toBe("landed");
    expect(view.card.seenByPhone).toBe(true);
    expect(view.headline).toBe("Landed · seen by a phone on this trip");
    expect(view.headline).toBe(LANDED_SEEN_BY_A_PHONE);
    expect(view.card.name).toContain("landed, seen by a phone on this trip");
    expect(view.card.name).not.toContain("10:52");
  });

  it("leaves the unknown landing time out of the timeline and keeps the scheduled one", () => {
    const view = flightLiveView(input(phoneStatus()));
    const landed = view.steps[1];
    expect(landed.when).toBe("");
    expect(landed.at).toBe("");
    expect(landed.later).toBeUndefined();
    expect(landed.note).toBe(`Scheduled ${view.scheduledArrive}`);
    const real = flightLiveView(input(phoneStatus({ seen_by_phone: undefined, arr_actual: "2025-06-12T10:20" })));
    expect(real.steps[1].when).not.toBe("");
  });

  it("keeps the usual words for a real landing, early or not", () => {
    const real = flightLiveView(input(phoneStatus({ seen_by_phone: undefined, arr_actual: "2025-06-12T10:20" })));
    expect(real.card.seenByPhone).toBe(false);
    expect(real.headline).toBe("Landed 32 minutes early");
  });

  it("says so in the hero without a landing time", () => {
    const card = flightCardView(input(phoneStatus()));
    const hero = heroView(card, booked, (c) => c, NOW);
    expect(hero.big).toBe("Landed");
    expect(hero.quiet.text).toBe("Seen by a phone on this trip");
    expect(hero.landed).toBe(true);
  });

  it("shows no arrival time under the destination of the hero, and does show one for a real landing", () => {
    const seen = heroView(flightCardView(input(phoneStatus())), booked, (c) => c, NOW);
    expect(seen.route.arrivalKnown).toBe(false);
    const real = heroView(flightCardView(input(phoneStatus({ seen_by_phone: undefined, arr_actual: "2025-06-12T10:20" }))), booked, (c) => c, NOW);
    expect(real.route.arrivalKnown).toBe(true);
  });

  it("says so in a list row and the booking times without the booked arrival", () => {
    const card = flightCardView(input(phoneStatus()));
    expect(rowMeta(card, "2025-06-12", DEN)).toBe("Landed · seen by a phone on this trip");
    expect(bookingTimes(card, DEN).right).toBe("Landed");
  });

  it("says so in the pass headline and still counts as landed for the trip", () => {
    expect(passHeadline(booked, NOW, phoneStatus())).toBe("Landed · seen by a phone on this trip");
    expect(passHeadline(booked, NOW, phoneStatus({ seen_by_phone: undefined }))).toBe("Landed");
  });
});
