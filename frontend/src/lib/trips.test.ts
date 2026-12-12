import { describe, expect, it, vi } from "vitest";
import { AIRBORNE_MAX, flightEvidence, flightProgress, bookingCards, appWord, checkInOpen, CHECK_IN_WINDOW_HOURS, passHeadline, routeProgress, shipProgress, shipLeft, shipTrail, clock, dayIn, dayShift, dayShiftWords, codesNow, currentTrip, featuredTrip, isCurrent, flightKey, headline, instant, isPast, membershipFor, nextUp, placeOf, programFor, vendorLink, splitTrips, matchesText, inYear, tripYears, START_WORD, tripKinds, END_WORD, subline, seatsInOrder, cityState, extraAddress, samePlace, upcomingTitle, tripDays, untimed, until, when, tripTravellers, stubWords, tripRangeLabel, stripLabel, countdown, nightsWords, pastByYear, tripPeople, showTripTravellers, showBookingTravellers, loyaltyNumbers, bookingCounts, UNNAMED_TRAVELLER, type Traveler, cardRange, cardLabel, nameList, bookingTravellers, bookingGroups, bookingDetail, dayLabel, zoneLabel } from "./trips";
import type { FlightStatus } from "./api-types";
import { membership, segment, trip } from "../test/fixtures";

const NY = "America/New_York", LON = "Europe/London", AKL = "Pacific/Auckland", LA = "America/Los_Angeles";
const at = (local: string, zone: string) => instant(local, zone);

describe("instant", () => {
  it("is the moment a wall-clock time at a place is, daylight saving included", () => {
    expect(at("2026-11-20T12:00", NY)).toBe(Date.UTC(2026, 10, 20, 17, 0));
    expect(at("2026-07-20T12:00", NY)).toBe(Date.UTC(2026, 6, 20, 16, 0));
    expect(at("2026-11-21T07:10", LON)).toBe(Date.UTC(2026, 10, 21, 7, 10));
    expect(at("2026-11-20T12:00", AKL)).toBe(Date.UTC(2026, 10, 19, 23, 0));
  });
  it("is NaN for text that isn't a local time", () => { expect(instant("tomorrow", NY)).toBeNaN(); });
});

describe("local times across zones", () => {
  it("never converts the place's time to the viewer's or the server's", () => {
    expect(clock("2026-11-20T19:00")).toBe("7:00 PM");
    expect(clock("2026-03-01T22:15")).toBe("10:15 PM");
  });
  it("tells the day in a zone", () => { expect(dayIn(Date.UTC(2026, 10, 21, 3, 0), NY)).toBe("2026-11-20"); });
});

describe("when", () => {
  it("says in how long, and never \"in now\" in the last minute", () => {
    expect(when("Departs", 5 * 3_600_000)).toBe("Departs in 5 h");
    expect(when("Departs", 20_000)).toBe("Departing now");
    expect(when("Arrives", 0)).toBe("Arriving now");
    expect(when("Check-in", 30_000)).toBe("Check-in now");
  });
});

describe("until", () => {
  it("counts down in the largest units that matter", () => {
    expect(until(20_000)).toBe("now");
    expect(until(45 * 60_000)).toBe("45 min");
    expect(until(5 * 3_600_000 + 20 * 60_000)).toBe("5 h 20 min");
    expect(until(3 * 3_600_000)).toBe("3 h");
    expect(until(26 * 3_600_000)).toBe("1 day 2 h");
    expect(until(48 * 3_600_000)).toBe("2 days");
  });
});

const out = segment({ id: 1 });
const stay = segment({ id: 2, kind: "hotel", provider: "Marriott", origin: "Harbour Hotel", destination: null, start_local: "2026-11-21T15:00", start_zone: LON, end_local: "2026-11-27T10:00", end_zone: LON, details: { address: "1 Quay Street, London" } });
const back = segment({ id: 3, origin: "LHR", destination: "JFK", start_local: "2026-11-27T11:30", start_zone: LON, end_local: "2026-11-27T14:35", end_zone: NY });
const london = trip([out, stay, back]);

describe("nextUp", () => {
  it("is the segment that starts soonest while none is under way", () => {
    const now = at("2026-11-18T09:00", NY);
    expect(nextUp([london], now)).toMatchObject({ state: "next", segment: { id: 1 } });
  });
  it("leads with a flight under way (in progress) over what comes later", () => {
    const now = at("2026-11-21T02:00", NY);
    expect(nextUp([london], now)).toMatchObject({ state: "now", segment: { id: 1 } });
  });
  it("never leads with a flight that has no times: there's nothing to count down to", () => {
    const now = at("2026-11-18T09:00", NY);
    const untimedFlight = segment({ id: 9, start_local: "2026-11-19T00:00", end_local: "2026-11-19T00:00", details: { time_unknown: "yes" } });
    expect(nextUp([trip([untimedFlight, ...london.segments])], now)).toMatchObject({ state: "next", segment: { id: 1 } });
    expect(nextUp([trip([untimedFlight])], now)).toBeNull();
  });
  it("lets a hotel stay under way give way to the next flight (next, not now)", () => {
    const now = at("2026-11-23T12:00", LON);
    expect(nextUp([london], now)).toMatchObject({ state: "next", segment: { id: 3 } });
  });
  describe("after the last flight home lands, with the next trip booked", () => {
    const flightHome = segment({ id: 20, origin: "LHR", destination: "JFK", start_local: "2026-11-27T11:30", start_zone: LON, end_local: "2026-11-27T14:35", end_zone: NY });
    const lot = segment({ id: 21, kind: "parking", provider: "Lot A", origin: "Lot A", destination: null, start_local: "2026-11-20T15:00", start_zone: NY, end_local: "2026-11-27T17:00", end_zone: NY, details: {} });
    const nextTrip = trip([segment({ id: 30, start_local: "2026-12-05T08:00", start_zone: NY, end_local: "2026-12-05T11:00", end_zone: NY })], { id: 2, name: "Trip to Denver" });
    const thisTrip = trip([lot, flightHome]);

    it("keeps this trip's parking under way until its exit time, ahead of the next trip", () => {
      expect(nextUp([thisTrip, nextTrip], at("2026-11-27T15:10", NY))).toMatchObject({ state: "now", segment: { id: 21 }, trip: { id: 1 } });
      expect(featuredTrip([thisTrip, nextTrip], nextUp([thisTrip, nextTrip], at("2026-11-27T15:10", NY)), "2026-11-27", at("2026-11-27T15:10", NY))).toMatchObject({ id: 1 });
    });

    it("moves on to the next trip once the parking exit time has passed", () => {
      expect(nextUp([thisTrip, nextTrip], at("2026-11-27T17:01", NY))).toMatchObject({ state: "next", segment: { id: 30 }, trip: { id: 2 } });
    });

    it("lets the next trip lead when this trip's booking ends after the next trip starts", () => {
      const longStay = segment({ id: 22, kind: "hotel", provider: "Inn", origin: "Inn", destination: null, start_local: "2026-11-01T15:00", start_zone: NY, end_local: "2026-12-31T10:00", end_zone: NY, details: {} });
      expect(nextUp([trip([longStay]), nextTrip], at("2026-11-27T15:10", NY))).toMatchObject({ state: "next", segment: { id: 30 } });
    });
  });
  it("shows the stay as under way when nothing else is left", () => {
    expect(nextUp([trip([stay])], at("2026-11-23T12:00", LON))).toMatchObject({ state: "now", segment: { id: 2 } });
  });
  it("skips cancelled segments and segments that are over, and is null when nothing is left", () => {
    const cancelled = segment({ id: 9, status: "cancelled", start_local: "2026-11-19T09:00", end_local: "2026-11-19T12:00", start_zone: NY, end_zone: NY });
    expect(nextUp([trip([cancelled, out])], at("2026-11-18T09:00", NY))?.segment.id).toBe(1);
    expect(nextUp([london], at("2026-12-01T09:00", NY))).toBeNull();
    expect(nextUp([], Date.now())).toBeNull();
  });
  describe("with parking and a rental under way", () => {
    const parking = segment({ id: 40, kind: "parking", provider: "Lot A", origin: "Lot A", destination: null, start_local: "2026-11-15T06:00", start_zone: NY, end_local: "2026-11-22T20:00", end_zone: NY, details: {} });
    const rental = segment({ id: 41, kind: "car", provider: "Hertz", origin: "JFK", destination: null, start_local: "2026-11-16T09:00", start_zone: NY, end_local: "2026-11-24T09:00", end_zone: NY, details: {} });
    const flight = segment({ id: 42, start_local: "2026-11-18T11:00", start_zone: NY, end_local: "2026-11-18T14:00", end_zone: LA, origin: "JFK", destination: "LAX" });
    const household = trip([parking, rental, flight], { id: 5 });
    const now = at("2026-11-18T09:00", NY);
    it("leads with the imminent flight and keeps both reservations alongside, returning soonest first", () => {
      const next = nextUp([household], now);
      expect(next).toMatchObject({ state: "next", segment: { id: 42 } });
      expect(next?.alongside.map((x) => x.segment.id)).toEqual([40, 41]);
    });
    it("leads with a flight under way, whatever started earlier", () => {
      const next = nextUp([household], at("2026-11-18T12:00", NY));
      expect(next).toMatchObject({ state: "now", segment: { id: 42 } });
      expect(next?.alongside.map((x) => x.segment.id)).toEqual([40, 41]);
    });
    it("does not let a reservation that started first hide a flight that departs sooner in another zone", () => {
      const other = trip([segment({ id: 50, trip_id: 6, start_local: "2026-11-18T15:00", start_zone: LON, end_local: "2026-11-18T17:00", end_zone: LON, origin: "LHR", destination: "CDG" })], { id: 6 });
      expect(nextUp([household, other], now)).toMatchObject({ state: "next", segment: { id: 50 } });
    });
    it("falls back to the reservation ending soonest once nothing else is left", () => {
      const next = nextUp([trip([parking, rental])], now);
      expect(next).toMatchObject({ state: "now", segment: { id: 40 } });
      expect(next?.alongside.map((x) => x.segment.id)).toEqual([41]);
    });
    it("lets a reservation that has not started count as coming, in order of start", () => {
      expect(nextUp([trip([parking, rental, flight])], at("2026-11-14T09:00", NY))).toMatchObject({ state: "next", segment: { id: 40 }, alongside: [] });
    });
  });
  it("looks across every trip", () => {
    const later = trip([segment({ id: 20, trip_id: 2, start_local: "2027-01-14T21:00", end_local: "2027-01-16T06:30" })], { id: 2, name: "Trip to Auckland" });
    expect(nextUp([later, london], at("2026-11-18T09:00", NY))?.trip.id).toBe(1);
    expect(nextUp([later, london], at("2026-12-01T09:00", NY))?.trip.id).toBe(2);
  });
});

describe("trips by when", () => {
  const past = trip([segment({ id: 30, start_local: "2026-08-25T08:00", end_local: "2026-08-30T20:00" })], { id: 3, name: "Past" });
  const undated = trip([], { id: 4, name: "Undated", start_date: null, end_date: null });
  it("splits upcoming (soonest first, undated last) from past (latest first)", () => {
    const { upcoming, past: gone } = splitTrips([undated, london, past], "2026-10-05");
    expect(upcoming.map((t) => t.id)).toEqual([1, 4]);
    expect(gone.map((t) => t.id)).toEqual([3]);
    expect(isPast(london, "2026-11-27")).toBe(false);
    expect(isPast(london, "2026-11-28")).toBe(true);
  });
  it("features the next up segment's trip, else the first still to come", () => {
    expect(featuredTrip([london, past], nextUp([london], at("2026-11-18T09:00", NY)), "2026-11-18", at("2026-11-18T09:00", NY))?.id).toBe(1);
    expect(featuredTrip([past], null, "2026-10-05", at("2026-10-05T09:00", NY))).toBeNull();
    expect(featuredTrip([past, london], null, "2026-10-05", at("2026-10-05T09:00", NY))?.id).toBe(1);
  });
});

describe("the current trip", () => {
  const flightOn = (id: number, from: string, fromZone: string, to: string, toZone: string, extra = {}) =>
    segment({ id, trip_id: 7, start_local: from, start_zone: fromZone, end_local: to, end_zone: toZone, ...extra });
  const stayOf = (id: number, from: string, to: string, zone = NY) =>
    segment({ id, trip_id: 7, kind: "hotel", origin: "Harbour Hotel", destination: null, start_local: from, start_zone: zone, end_local: to, end_zone: zone, details: {} });
  const mine = (segments: ReturnType<typeof segment>[], id = 7) => trip(segments.map((s) => ({ ...s, trip_id: id })), { id, name: `Trip ${id}` });

  it("starts on the first day, in the zone of the first booking", () => {
    const first = mine([flightOn(1, "2026-11-21T09:00", NY, "2026-11-21T12:00", NY)]);
    expect(isCurrent(first, at("2026-11-20T23:59", NY))).toBe(false);
    expect(isCurrent(first, at("2026-11-21T00:00", NY))).toBe(true);
    expect(isCurrent(first, at("2026-11-21T08:00", NY))).toBe(true);
  });
  it("starts by the calendar of the place it begins at, not the viewer's", () => {
    const abroad = mine([flightOn(1, "2026-11-21T09:00", AKL, "2026-11-21T20:00", AKL)]);
    expect(isCurrent(abroad, at("2026-11-21T00:30", AKL))).toBe(true);
    expect(isCurrent(abroad, at("2026-11-20T23:30", AKL))).toBe(false);
  });
  it("ends at the end of its last booking on the last day: still current before it, over after it", () => {
    const short = mine([flightOn(1, "2026-11-21T09:00", NY, "2026-11-21T12:00", NY)]);
    expect(isCurrent(short, at("2026-11-21T11:59", NY))).toBe(true);
    expect(isCurrent(short, at("2026-11-21T12:00", NY))).toBe(false);
    expect(isCurrent(short, at("2026-11-21T18:00", NY))).toBe(false);
  });
  it("stays current between bookings, with nothing left today", () => {
    const gap = mine([flightOn(1, "2026-11-20T09:00", NY, "2026-11-20T12:00", NY), flightOn(2, "2026-11-24T09:00", NY, "2026-11-24T12:00", NY)]);
    expect(isCurrent(gap, at("2026-11-22T10:00", NY))).toBe(true);
  });
  it("judges the end by the zone of the last booking when the trip crosses zones", () => {
    const across = mine([flightOn(1, "2026-11-20T22:00", NY, "2026-11-22T06:00", AKL)]);
    expect(isCurrent(across, at("2026-11-22T05:59", AKL))).toBe(true);
    expect(isCurrent(across, at("2026-11-22T06:00", AKL))).toBe(false);
    expect(isCurrent(across, at("2026-11-20T21:00", NY))).toBe(true);
  });
  it("ends a trip with only a stay at check-out time", () => {
    const only = mine([stayOf(1, "2026-11-20T15:00", "2026-11-23T11:00")]);
    expect(isCurrent(only, at("2026-11-21T20:00", NY))).toBe(true);
    expect(isCurrent(only, at("2026-11-23T10:59", NY))).toBe(true);
    expect(isCurrent(only, at("2026-11-23T11:01", NY))).toBe(false);
  });
  it("is over the day after it ended and not yet current the day before it starts", () => {
    const done = mine([flightOn(1, "2026-11-19T09:00", NY, "2026-11-20T12:00", NY)]);
    expect(isCurrent(done, at("2026-11-21T00:01", NY))).toBe(false);
    expect(isCurrent(mine([flightOn(1, "2026-11-22T09:00", NY, "2026-11-22T12:00", NY)]), at("2026-11-21T12:00", NY))).toBe(false);
  });
  it("ignores cancelled bookings and counts an untimed one until the end of its last day", () => {
    const cancelled = flightOn(2, "2026-11-20T09:00", NY, "2026-11-28T12:00", NY, { status: "cancelled" });
    expect(isCurrent(mine([flightOn(1, "2026-11-20T09:00", NY, "2026-11-21T12:00", NY), cancelled]), at("2026-11-22T10:00", NY))).toBe(false);
    const untimedStay = { ...stayOf(3, "2026-11-20T00:00", "2026-11-21T00:00"), details: { time_unknown: "yes" } };
    expect(isCurrent(mine([untimedStay]), at("2026-11-21T20:00", NY))).toBe(true);
    expect(isCurrent(mine([untimedStay]), at("2026-11-22T00:01", NY))).toBe(false);
  });
  it("picks the first booking by the moment it starts, not by the text of its local time", () => {
    const west = mine([flightOn(1, "2026-11-21T00:30", LA, "2026-11-20T23:30", "Pacific/Honolulu"), stayOf(2, "2026-11-20T23:50", "2026-11-25T11:00", "Pacific/Honolulu")]);
    expect(isCurrent(west, at("2026-11-20T23:00", LA))).toBe(false);
    expect(isCurrent(west, at("2026-11-21T00:45", LA))).toBe(true);
  });
  it("falls back to the trip's dates when it has no live booking", () => {
    expect(isCurrent(trip([], { start_date: "2000-01-01", end_date: "2100-01-01" }), at("2026-11-21T10:00", NY))).toBe(true);
    expect(isCurrent(trip([], { start_date: "2000-01-01", end_date: "2001-01-01" }), at("2026-11-21T10:00", NY))).toBe(false);
    expect(isCurrent(trip([], { start_date: null, end_date: null }), at("2026-11-21T10:00", NY))).toBe(false);
  });

  describe("featured on Upcoming", () => {
    const now = at("2026-11-21T10:00", NY);
    const staying = mine([stayOf(1, "2026-11-20T15:00", "2026-11-27T11:00")], 1);
    const soon = mine([flightOn(2, "2026-11-22T09:00", NY, "2026-11-22T12:00", NY)], 2);
    it("keeps the trip in progress first although another trip has a booking sooner", () => {
      const next = nextUp([staying, soon], now);
      expect(next?.trip.id).toBe(2);
      expect(featuredTrip([soon, staying], next, "2026-11-21", now)?.id).toBe(1);
    });
    it("prefers the current trip that holds the next booking, else the one that began first", () => {
      const other = mine([stayOf(3, "2026-11-19T15:00", "2026-11-29T11:00")], 3);
      const flying = mine([flightOn(4, "2026-11-21T12:00", NY, "2026-11-21T15:00", NY)], 4);
      expect(currentTrip([flying, staying, other], nextUp([flying, staying, other], now), now)?.id).toBe(4);
      expect(currentTrip([staying, other], null, now)?.id).toBe(3);
    });
    it("leaves nothing featured when the only trip's last booking ended earlier today", () => {
      const after = at("2026-11-27T11:30", NY);
      expect(featuredTrip([staying], nextUp([staying], after), "2026-11-27", after)).toBeNull();
      expect(featuredTrip([staying], nextUp([staying], at("2026-11-27T10:30", NY)), "2026-11-27", at("2026-11-27T10:30", NY))?.id).toBe(1);
    });
    it("moves on to the next trip once the current one has ended, and to none when all are over", () => {
      const over = at("2026-11-28T09:00", NY);
      expect(featuredTrip([staying, soon], nextUp([staying, soon], over), "2026-11-28", over)).toBeNull();
      expect(currentTrip([staying], null, over)).toBeNull();
    });
  });
});

describe("tripDays", () => {
  it("lists what happens each day, with a stay's check-out on its last day, and no empty days", () => {
    const days = tripDays(london);
    expect(days.map((d) => d.date)).toEqual(["2026-11-20", "2026-11-21", "2026-11-27"]);
    expect(days[2].items.map((i) => `${i.segment.id}:${i.role}`)).toEqual(["2:end", "3:start"]);
  });
});

describe("hotel brand and place", () => {
  it("reads the city and state from an address", () => {
    expect(cityState("1 Quay Street, London")).toBe("London");
    expect(cityState("100 Example Blvd, Fort Lauderdale, FL 33301, USA")).toBe("Fort Lauderdale, FL");
    expect(cityState("100 Example Blvd, Suite 4, Miami, FL 33101")).toBe("Miami, FL");
    expect(cityState("10 Rue Exemple, 75001 Paris, France")).toBe("Paris, France");
    expect(cityState("Somewhere")).toBe("");
    expect(cityState("100 Example Blvd, USA")).toBe("");
    expect(cityState(undefined)).toBe("");
  });

  it("gives City, State when the address has no street, with or without a postal code", () => {
    expect(cityState("Minneapolis, MN 55401")).toBe("Minneapolis, MN");
    expect(cityState("Minneapolis, MN, 55401")).toBe("Minneapolis, MN");
    expect(cityState("Minneapolis, Minnesota")).toBe("Minneapolis, Minnesota");
    expect(cityState("Fort Lauderdale, FL 33301, USA")).toBe("Fort Lauderdale, FL");
    expect(cityState("100 Example Ave, Minneapolis, Minnesota 55401")).toBe("Minneapolis, Minnesota");
    expect(cityState("100 Example Ave, Minneapolis, MN, 55401, USA")).toBe("Minneapolis, MN");
  });

  it("reads a newline-separated address, and a UK postcode", () => {
    expect(cityState("2001 Terminal Way\nSeattle, WA 98100")).toBe("Seattle, WA");
    expect(cityState("1 Quay Street\nLondon E1 0AA")).toBe("London");
    expect(cityState("12 Beach Road, Brighton, UK")).toBe("Brighton, UK");
  });

  it("falls back to the address as written when no city and state can be read", () => {
    expect(placeOf("Somewhere")).toBe("Somewhere");
    expect(placeOf("100 Example Blvd, USA")).toBe("100 Example Blvd, USA");
    expect(placeOf("1 Quay Street, London")).toBe("London");
    expect(placeOf(undefined)).toBe("");
  });

  it("shows the brand with its city, and the full name when there is no brand", () => {
    const place = segment({ kind: "hotel", origin: "Hyatt Place Example Beach Convention Center", hotel_brand: "Hyatt Place", details: { address: "100 Example Blvd, Fort Lauderdale, FL 33301, USA", room: "412" } });
    expect(upcomingTitle(place)).toBe("Hyatt Place");
    expect(subline(place, true)).toBe("Fort Lauderdale, FL · 412");
    expect(headline(place)).toBe("Hyatt Place Example Beach Convention Center");
    expect(subline(place)).toBe("100 Example Blvd, Fort Lauderdale, FL 33301, USA · 412");
    const plain = segment({ kind: "hotel", origin: "Harbour Hotel", details: { address: "1 Quay Street, London" } });
    expect(upcomingTitle(plain)).toBe("Harbour Hotel");
    expect(subline(plain, true)).toBe("London");
    expect(upcomingTitle(segment({ origin: "JFK", destination: "LHR", hotel_brand: "Hyatt Place" }))).toBe("JFK → LHR");
  });
});

describe("wording", () => {
  it("names a segment and describes it", () => {
    expect(headline(out)).toBe("JFK → LHR");
    expect(subline(out)).toBe("American Airlines AA 101 · Terminal 8");
    expect(subline({ ...out, details: { ...out.details, aircraft: "Boeing 737" } })).toBe("American Airlines AA 101 · Boeing 737 · Terminal 8");
    expect(headline(stay)).toBe("Harbour Hotel");
    expect(subline(stay)).toBe("1 Quay Street, London");
    expect(subline({ ...out, details: { ...out.details, seat: "12A", cabin: "Economy" } })).toBe("American Airlines AA 101 · Terminal 8 · Seat 12A · Economy");
    expect(subline({ ...out, details: { ...out.details, seat: "12A", cabin: "Economy" } }, true)).toBe("American Airlines AA 101 · Terminal 8 · Seat 12A");
    expect(subline({ ...stay, details: { address: "1 Quay Street, London", room: "412" } })).toBe("1 Quay Street, London · 412");
    expect(subline({ ...stay, details: { address: "1 Quay Street, London", room: "412" } }, true)).toBe("London · 412");
    expect(subline(stay, true)).toBe("London");
    expect(headline(segment({ kind: "car", provider: "Hertz", origin: "SFO airport" }))).toBe("Hertz · SFO airport");
    expect(headline(segment({ kind: "train", origin: "NYP", destination: "BOS" }))).toBe("NYP → BOS");
    expect(headline(segment({ kind: "hotel", origin: null, provider: null }))).toBe("Hotel stay");
    const ship = segment({ kind: "cruise", provider: "Example Cruise Line", origin: "Miami", details: { ship: "Example Voyager", room: "9214", deck: "9" } });
    expect(headline(ship)).toBe("Example Voyager · Miami");
    expect(subline(ship)).toBe("Example Cruise Line · Cabin 9214 · Deck 9");
    const rental = segment({ kind: "car", provider: "Example Rent", origin: "SFO airport", details: { car_class: "Midsize", address: "1 Rental Way, San Francisco, CA 94103" } });
    expect(subline(rental, true)).toBe("Midsize · San Francisco, CA");
    expect(subline(rental)).toBe("Midsize · 1 Rental Way, San Francisco, CA 94103");
    expect(subline(segment({ kind: "train", provider: "Example Rail", details: { seat: "4B" } }), true)).toBe("Example Rail · Seat 4B");
    expect(headline(segment({ kind: "cruise", origin: null, provider: null, details: {} }))).toBe("Cruise");
    expect([START_WORD.cruise, END_WORD.cruise]).toEqual(["Embarks", "Disembarks"]);
    const lot = segment({ kind: "parking", provider: "Example Parking", origin: "Example Long-Term Lot", details: { space_type: "Covered", address: "1 Terminal Road, Jamaica, NY" } });
    expect(headline(lot)).toBe("Example Long-Term Lot");
    expect(subline(lot)).toBe("Covered · 1 Terminal Road, Jamaica, NY");
    expect(headline(segment({ kind: "parking", origin: null, provider: null }))).toBe("Parking");
    expect([START_WORD.parking, END_WORD.parking]).toEqual(["Entry", "Exit"]);
  });
});

describe("loyalty on a booking", () => {
  const jane = { id: 1, person_id: 1, name: "Jane Doe", seat: null };
  it("knows the program a provider's name belongs to", () => {
    expect(programFor(out)).toBe("American AAdvantage");
    expect(programFor(stay)).toBe("Marriott Bonvoy");
    expect(programFor(segment({ kind: "car", provider: "Hertz" }))).toBe("Hertz Gold Plus Rewards");
    const cruise = (provider: string) => programFor(segment({ kind: "cruise", provider }));
    expect(cruise("Disney Cruise Line")).toBe("Disney Castaway Club");
    expect(cruise("Carnival Cruise Line")).toBe("Carnival Rewards (formerly VIFP Club)");
    expect([cruise("Royal Caribbean International"), cruise("RCL"), cruise("Royal Caribbean")]).toEqual(Array(3).fill("Royal Caribbean Crown & Anchor Society"));
    expect(cruise("Celebrity Cruises")).toBe("Celebrity Captain's Club");
    expect([cruise("Norwegian Cruise Line"), cruise("NCL")]).toEqual(Array(2).fill("Norwegian Latitudes Rewards"));
    expect(cruise("Princess Cruises")).toBe("Princess Captain's Circle");
    expect(cruise("Holland America Line")).toBe("Holland America Mariner Society");
    expect(cruise("MSC Cruises")).toBe("MSC Voyagers Club");
    expect(cruise("Virgin Voyages")).toBe("Virgin Voyages Sailing Club");
    expect(cruise("Cunard")).toBe("Cunard World Club");
    expect(cruise("Oceania Cruises")).toBe("Oceania Club");
    expect(cruise("Example Cruise Line")).toBeNull();
    expect(programFor(segment({ kind: "hotel", provider: "Disney Cruise Line" }))).toBeNull();
    expect(programFor(segment({ provider: "Example Air" }))).toBeNull();
    expect(programFor(segment({ provider: null }))).toBeNull();
    expect(programFor(segment({ kind: "train", provider: "Amtrak" }))).toBeNull();
    expect(programFor(segment({ kind: "hotel", provider: "International Inn" }))).toBeNull();
    expect(programFor(segment({ kind: "hotel", provider: "United Suites" }))).toBeNull();
    expect(programFor(segment({ kind: "car", provider: "National Car Rental" }))).toBe("National Emerald Club");
    expect(programFor(segment({ provider: "Americana Air" }))).toBeNull();
  });
  it("finds the traveller's number for it, or says they have none, or that the name isn't matched", () => {
    const mine = membership();
    expect(membershipFor(out, jane, [mine, membership({ id: 12, person_id: 2 })])).toBeNull();
    expect(membershipFor(out, jane, [membership({ program: "Delta SkyMiles" })])).toBeNull();
    expect(membershipFor(out, { id: 2, person_id: null, name: "DOE/MIA MISS", seat: null }, [mine])).toEqual({ state: "unmatched" });
    expect(membershipFor(segment({ provider: "Example Air" }), jane, [mine])).toBeNull();
  });
  it("finds a car renter's number for the rental brand, or says they have none", () => {
    const hertz = membership({ program: "Hertz Gold Plus Rewards" });
    const rental = segment({ kind: "car", provider: "Hertz", booked_by: 1 });
    expect(membershipFor(rental, jane, [hertz])).toEqual({ state: "found", entry: hertz });
    expect(membershipFor(rental, jane, [])).toEqual({ state: "none", program: "Hertz Gold Plus Rewards" });
  });
  it("asks a car renter's party for a number only of whoever booked, and shows one anyone has", () => {
    const hertz = membership({ program: "Hertz Gold Plus Rewards" });
    const rental = segment({ kind: "car", provider: "Hertz", booked_by: 1 });
    const sam = { id: 2, person_id: 2, name: "Sam Doe", seat: null };
    expect(membershipFor(rental, sam, [])).toBeNull();
    expect(membershipFor(rental, { id: 3, person_id: null, name: "DOE/MIA MISS", seat: null }, [])).toBeNull();
    const hers = membership({ id: 12, person_id: 2, program: "Hertz Gold Plus Rewards" });
    expect(membershipFor(rental, sam, [hertz, hers])).toEqual({ state: "found", entry: hers });
  });
  it("asks a hotel guest for a number only if they booked the room, and shows one anyone has", () => {
    const sam = { id: 2, person_id: 2, name: "Sam Doe", seat: null };
    const mia = { id: 3, person_id: null, name: "DOE/MIA MISS", seat: null };
    const room = segment({ kind: "hotel", provider: "Marriott", booked_by: 1 });
    const bonvoy = membership({ program: "Marriott Bonvoy" });
    expect(membershipFor(room, jane, [])).toEqual({ state: "none", program: "Marriott Bonvoy" });
    expect(membershipFor(room, jane, [bonvoy])).toEqual({ state: "found", entry: bonvoy });
    expect(membershipFor(room, sam, [])).toBeNull();
    expect(membershipFor(room, mia, [bonvoy])).toBeNull();
    const hers = membership({ id: 12, person_id: 2, program: "Marriott Bonvoy" });
    expect(membershipFor(room, sam, [bonvoy, hers])).toEqual({ state: "found", entry: hers });
    expect(membershipFor({ ...room, booked_by: null }, jane, [])).toBeNull();
    expect(membershipFor(segment({ provider: "American Airlines", booked_by: 1 }), sam, [])).toBeNull();
    expect(membershipFor(segment({ provider: "American Airlines", booked_by: 1 }), mia, [])).toEqual({ state: "unmatched" });
  });
});

describe("flightKey", () => {
  it("is one flight however its number is written", () => {
    for (const n of ["AA 4001", "AA4001", "aa 4001", "AA04001", "AA  4001", "AA-4001"]) expect(flightKey(n)).toBe("AA4001");
    expect(flightKey("B6 123")).toBe("B6123");
  });
  it("is null for what isn't a flight number", () => {
    expect(flightKey(undefined)).toBeNull();
    expect(flightKey("")).toBeNull();
    expect(flightKey("not a flight")).toBeNull();
  });
});

describe("bookingCards", () => {
  const mine = segment({ id: 1, confirmation: "AAAAAA", details: { flight_number: "AA 101" } });
  const theirs = segment({ id: 2, confirmation: "BBBBBB", details: { flight_number: "AA0101" }, travelers: [{ id: 5, person_id: 2, name: "Sam Doe", seat: null }] });

  it("makes one card of the same flight, date and airports on two bookings, keeping both", () => {
    const [card, ...rest] = bookingCards([mine, theirs]);
    expect(rest).toEqual([]);
    expect(card.segments.map((s) => s.confirmation)).toEqual(["AAAAAA", "BBBBBB"]);
    expect(card.lead).toBe(mine);
    expect(card.timesDiffer).toBe(false);
  });
  it("keeps other dates, flights and airports apart, and a booking alone is its own card", () => {
    const nextDay = segment({ id: 3, start_local: "2026-11-21T19:00", end_local: "2026-11-22T07:10", details: { flight_number: "AA 101" } });
    const otherFlight = segment({ id: 4, details: { flight_number: "AA 102" } });
    const otherLeg = segment({ id: 5, destination: "MAN", details: { flight_number: "AA 101" } });
    expect(bookingCards([mine, theirs, nextDay, otherFlight, otherLeg]).map((c) => c.segments.map((s) => s.id))).toEqual([[1, 2], [3], [4], [5]]);
    expect(bookingCards([mine]).map((c) => c.segments.length)).toEqual([1]);
  });
  it("groups a stay booked twice under one name and dates, but never different stays, rentals, nor flights with no number", () => {
    const twice = [segment({ id: 6, kind: "hotel", origin: "Camden Guesthouse", details: {} }), segment({ id: 7, kind: "hotel", origin: "camden guesthouse", details: {} })];
    expect(bookingCards(twice).map((c) => c.segments.length)).toEqual([2]);
    const stays = [segment({ id: 6, kind: "hotel", origin: "Camden Guesthouse", details: {} }), segment({ id: 7, kind: "hotel", origin: "Harbour Hotel", details: {} })];
    const unnumbered = [segment({ id: 8, details: {} }), segment({ id: 9, details: {} })];
    expect(bookingCards([...stays, ...unnumbered]).map((c) => c.segments.length)).toEqual([1, 1, 1, 1]);
  });
  it("says when the bookings disagree on the times, ignoring a cancelled one", () => {
    const moved = segment({ id: 2, confirmation: "BBBBBB", start_local: "2026-11-20T21:30", details: { flight_number: "AA 101" } });
    expect(bookingCards([mine, moved])[0].timesDiffer).toBe(true);
    const arrives = segment({ id: 2, confirmation: "BBBBBB", end_local: "2026-11-21T08:00", details: { flight_number: "AA 101" } });
    expect(bookingCards([mine, arrives])[0].timesDiffer).toBe(true);
    expect(bookingCards([mine, { ...moved, status: "cancelled" }])[0].timesDiffer).toBe(false);
  });
});

describe("a flight on two bookings, across the screens", () => {
  const second = segment({ id: 10, confirmation: "BBBBBB", details: { flight_number: "AA 101" } });
  const split = trip([out, second, stay, back]);
  it("is one item on its day", () => {
    const days = tripDays(split);
    expect(days[0].items.map((i) => `${i.segment.id}:${i.bookings.length}`)).toEqual(["1:2"]);
  });
  it("is one flight to lead with, listing both bookings", () => {
    expect(nextUp([split], at("2026-11-18T09:00", NY))).toMatchObject({ state: "next", segment: { id: 1 }, bookings: [{ id: 1 }, { id: 10 }] });
  });
});

describe("untimed", () => {
  it("is an imported flight whose file gave no times", () => {
    expect(untimed(segment({ details: { time_unknown: "yes" } }))).toBe(true);
    expect(untimed(segment({ details: { flight_number: "DL1001" } }))).toBe(false);
  });
});

describe("tripKinds", () => {
  it("lists what a trip holds once each, in a fixed order, and not what was cancelled", () => {
    const t = trip([segment({ id: 1, kind: "hotel" }), segment({ id: 2, kind: "flight" }), segment({ id: 3, kind: "flight" }), segment({ id: 4, kind: "car", status: "cancelled" }), segment({ id: 5, kind: "cruise" }), segment({ id: 6, kind: "parking" })]);
    expect(tripKinds(t)).toEqual(["flight", "hotel", "cruise", "parking"]);
  });
  it("still shows what a trip was when everything on it is cancelled, and nothing for an empty trip", () => {
    expect(tripKinds(trip([segment({ kind: "train", status: "cancelled" })]))).toEqual(["train"]);
    expect(tripKinds(trip([]))).toEqual([]);
  });
});

describe("the order of a day's items", () => {
  const hotel = segment({ id: 1, kind: "hotel", origin: "Harbour Hotel", start_local: "2026-11-05T15:00", end_local: "2026-11-08T11:00" });
  const car = segment({ id: 2, kind: "car", origin: "Miami Airport", provider: "Hertz", start_local: "2026-11-05T14:00", end_local: "2026-11-08T08:00" });
  const flight = segment({ id: 3, kind: "flight", origin: "MIA", destination: "MSP", start_local: "2026-11-08T09:30", end_local: "2026-11-08T12:45" });
  const last = (segments: Parameters<typeof trip>[0]) => tripDays(trip(segments)).at(-1)!.items.map((i) => `${i.segment.id}:${i.role}`);

  it("puts the check-out before the car's return and the car's return before the flight, whatever the times say", () => {
    expect(last([hotel, car, flight])).toEqual(["1:end", "2:end", "3:start"]);
  });
  it("keeps each item's own time, only changing where it sits", () => {
    const items = tripDays(trip([hotel, car, flight])).at(-1)!.items;
    expect(items[0].segment.end_local).toBe("2026-11-08T11:00");
  });
  it("leaves the order by time when nothing is leaving", () => {
    const stay = segment({ id: 4, kind: "hotel", start_local: "2026-11-05T15:00", end_local: "2026-11-08T11:00" });
    const pickup = segment({ id: 5, kind: "car", start_local: "2026-11-08T13:00", end_local: "2026-11-09T09:00" });
    const dinner = segment({ id: 6, kind: "train", start_local: "2026-11-08T18:00", end_local: "2026-11-08T19:00" });
    const onThe8th = tripDays(trip([stay, pickup, dinner])).find((d) => d.date === "2026-11-08")!.items.map((i) => `${i.segment.id}:${i.role}`);
    expect(onThe8th).toEqual(["4:end", "5:start", "6:start"]);
  });
  it("is not moved by a cancelled flight", () => {
    const cancelled = { ...flight, status: "cancelled" as const, start_local: "2026-11-08T07:00" };
    expect(last([hotel, { ...car, end_local: "2026-11-08T12:00" }, cancelled])).toEqual(["3:start", "1:end", "2:end"]);
  });
  it("leaves other days alone", () => {
    expect(tripDays(trip([hotel, car, flight])).map((d) => d.date)).toEqual(["2026-11-05", "2026-11-08"]);
  });
});

describe("the check-in button", () => {
  const flight = segment({ id: 9, start_local: "2026-11-20T19:00", start_zone: NY, end_local: "2026-11-21T07:10", end_zone: LON });
  const dep = at("2026-11-20T19:00", NY), HOUR = 3_600_000;
  it("says Check in from exactly 24 hours before departure until it departs", () => {
    expect(appWord(flight, dep - 24 * HOUR, true)).toBe("Check in");
    expect(appWord(flight, dep - 24 * HOUR, false)).toBe("Check in");
    expect(appWord(flight, dep - 1, true)).toBe("Check in");
  });
  it("keeps its old label before the window and from departure", () => {
    expect(appWord(flight, dep - 24 * HOUR - 1, true)).toBe("Open in app");
    expect(appWord(flight, dep - 24 * HOUR - 1, false)).toBe("Manage booking");
    expect(appWord(flight, dep, true)).toBe("Open in app");
    expect(appWord(flight, dep + HOUR, false)).toBe("Manage booking");
  });
  it("is only for a flight that is not cancelled and has times", () => {
    const now = dep - HOUR;
    expect(checkInOpen({ ...flight, status: "cancelled" }, now)).toBe(false);
    expect(checkInOpen({ ...flight, kind: "train" }, now)).toBe(false);
    expect(checkInOpen({ ...flight, details: { time_unknown: "yes" } }, now)).toBe(false);
  });
});

describe("the pass headline", () => {
  const flight = segment({ id: 9, start_local: "2026-11-20T19:00", start_zone: NY, end_local: "2026-11-21T07:10", end_zone: LON });
  const dep = at("2026-11-20T19:00", NY), arr = at("2026-11-21T07:10", LON), HOUR = 3_600_000;
  it("uses the same 24 hours as the check-in reminder", () => { expect(CHECK_IN_WINDOW_HOURS).toBe(24); });
  it("counts down to check-in more than 24 hours out", () => {
    expect(passHeadline(flight, dep - 30 * HOUR)).toBe("Check-in opens in 6 h");
    expect(passHeadline(flight, dep - 24 * HOUR - 60_000)).toBe("Check-in opens in 1 min");
  });
  it("is open from exactly 24 hours before departure", () => {
    expect(passHeadline(flight, dep - 24 * HOUR)).toBe("Check-in is open, departs in 1 day");
    expect(passHeadline(flight, dep - 24 * HOUR + 60_000)).toBe("Check-in is open, departs in 23 h 59 min");
    expect(passHeadline(flight, dep - 3 * HOUR)).toBe("Check-in is open, departs in 3 h");
  });
  it("says now rather than in now in the last minute", () => {
    expect(passHeadline(flight, dep - 20_000)).toBe("Check-in is open, departing now");
    expect(passHeadline(flight, arr - 20_000)).toBe("Under way, arriving now");
  });
  it("is under way from departure and landed from arrival", () => {
    expect(passHeadline(flight, dep)).toBe("Under way, arrives in 7 h 10 min");
    expect(passHeadline(flight, arr - 70 * 60_000)).toBe("Under way, arrives in 1 h 10 min");
    expect(passHeadline(flight, arr)).toBe("Landed");
    expect(passHeadline(flight, arr + 5 * HOUR)).toBe("Landed");
  });
  it("says so for a flight with no times", () => {
    expect(passHeadline(segment({ details: { time_unknown: "yes" } }), dep)).toBe("Time not recorded");
  });
  it("keeps the words stays, cars, trains and cruises already have", () => {
    expect(passHeadline(stay, at("2026-11-21T10:00", LON))).toBe("Check-in in 5 h");
    expect(passHeadline(stay, at("2026-11-23T10:00", LON))).toBe("Check-out in 4 days");
    expect(passHeadline(stay, at("2026-11-27T10:00", LON))).toBe("Checked out");
    expect(passHeadline(segment({ kind: "car" }), dep - HOUR)).toBe("Pick-up in 1 h");
    expect(passHeadline(segment({ kind: "train" }), dep + HOUR)).toBe("Arrives in 6 h 10 min");
    expect(passHeadline(segment({ kind: "cruise" }), arr + HOUR)).toBe("Disembarked");
    expect(passHeadline(segment({ kind: "parking" }), dep - HOUR)).toBe("Entry in 1 h");
    expect(passHeadline(segment({ kind: "parking" }), arr + HOUR)).toBe("Exited");
  });
});

describe("the route progress", () => {
  const flight = segment({ start_local: "2026-11-20T19:00", start_zone: NY, end_local: "2026-11-21T07:10", end_zone: LON });
  const dep = at("2026-11-20T19:00", NY), arr = at("2026-11-21T07:10", LON);
  it("waits at the origin, moves along the flight and rests at the destination", () => {
    expect(routeProgress(flight, dep - 5_000_000)).toBe(0);
    expect(routeProgress(flight, dep)).toBe(0);
    expect(routeProgress(flight, dep + (arr - dep) / 2)).toBe(0.5);
    expect(routeProgress(flight, arr)).toBe(1);
    expect(routeProgress(flight, arr + 5_000_000)).toBe(1);
  });
  it("counts a flight across the date line by instants, not by the clock", () => {
    const over = segment({ origin: "SYD", destination: "LAX", start_local: "2026-11-20T10:00", start_zone: "Australia/Sydney", end_local: "2026-11-20T06:00", end_zone: LA });
    const from = at("2026-11-20T10:00", "Australia/Sydney"), to = at("2026-11-20T06:00", LA);
    expect(to).toBeGreaterThan(from);
    expect(routeProgress(over, (from + to) / 2)).toBeCloseTo(0.5, 5);
  });
  it("keeps the plane at the origin for a segment with no times", () => {
    expect(routeProgress(segment({ details: { time_unknown: "yes" } }), dep + 3_600_000)).toBe(0);
    expect(routeProgress(segment({ start_local: "soon" }), dep)).toBe(0);
  });
});

describe("flightProgress", () => {
  const flight = segment({ start_local: "2026-11-20T19:00", start_zone: NY, end_local: "2026-11-21T07:10", end_zone: LON });
  const dep = at("2026-11-20T19:00", NY), arr = at("2026-11-21T07:10", LON);
  const live = (extra: Partial<FlightStatus> = {}, now = arr): FlightStatus => ({
    segment_id: 1, state: "delayed", origin: "JFK", destination: "LHR",
    dep_scheduled: "2026-11-20T19:00", dep_estimated: "2026-11-20T22:45", dep_actual: null, dep_zone: NY, dep_terminal: null, dep_gate: null,
    arr_scheduled: "2026-11-21T07:10", arr_estimated: "2026-11-21T10:55", arr_actual: null, arr_zone: LON, arr_terminal: null, arr_gate: null,
    arr_baggage: null, dep_check_in: null, delay_minutes: 225, fetched_at: new Date(now - 60_000).toISOString(), ...extra,
  });
  const estDep = at("2026-11-20T22:45", NY), estArr = at("2026-11-21T10:55", LON);
  it("keeps the plane at the origin for a delayed flight not yet confirmed as departed, even after the booked times", () => {
    expect(flightProgress(flight, arr + 1000, live({}, arr + 1000))).toBe(0);
    expect(flightProgress(flight, dep + 1000, live({}, dep + 1000))).toBe(0);
    expect(flightProgress(flight, arr + 1000, live({ dep_estimated: null }, arr + 1000))).toBe(0);
  });
  it("keeps the plane at the origin while a delay pushes the departure past now", () => {
    const now = dep + 3_600_000;
    expect(flightProgress(flight, now, live({}, now))).toBe(0);
  });
  it("places a departed flight between the actual or estimated departure and the estimated arrival", () => {
    const now = estDep + (estArr - estDep) / 2;
    expect(flightProgress(flight, now, live({ state: "departed" }, now))).toBeCloseTo(0.5, 5);
    const actual = at("2026-11-20T23:00", NY);
    const mid = actual + (estArr - actual) / 4;
    expect(flightProgress(flight, mid, live({ state: "departed", dep_actual: "2026-11-20T23:00" }, mid))).toBeCloseTo(0.25, 5);
  });
  it("moves both ends of the arc when the delay shifts departure and arrival", () => {
    const now = dep + (arr - dep) / 2;
    expect(flightProgress(flight, now, live({ state: "departed" }, now))).toBe(0);
    expect(routeProgress(flight, now)).toBe(0.5);
  });
  it("keeps the booked duration from the departure when a departed flight has no arrival time", () => {
    const now = estDep + (arr - dep) / 2;
    expect(flightProgress(flight, now, live({ state: "departed", arr_estimated: null }, now))).toBeCloseTo(0.5, 5);
  });
  it("still places a departed or diverted flight when the status has no departure times", () => {
    const now = dep + (arr - dep) / 2;
    const bare = { dep_actual: null, dep_estimated: null, dep_scheduled: null, arr_estimated: null };
    expect(flightProgress(flight, now, live({ state: "departed", ...bare }, now))).toBeCloseTo(0.5, 5);
    expect(flightProgress(flight, now, live({ state: "diverted", ...bare }, now))).toBeCloseTo(0.5, 5);
    expect(flightProgress(flight, now, live({ state: "departed", ...bare, dep_scheduled: "2026-11-20T19:00" }, now))).toBeCloseTo(0.5, 5);
    expect(flightProgress(flight, now, live({ state: "delayed", ...bare }, now))).toBe(0);
  });
  it("keeps the booked duration for a flight that leaves after its booked arrival with no arrival time", () => {
    const short = segment({ start_local: "2026-11-20T10:00", start_zone: NY, end_local: "2026-11-20T11:00", end_zone: NY });
    const left = at("2026-11-20T13:00", NY), now = left + 30 * 60_000;
    const status = live({ state: "departed", dep_estimated: null, dep_actual: "2026-11-20T13:00", arr_estimated: null }, now);
    expect(flightProgress(short, now, status)).toBeCloseTo(0.5, 5);
    expect(flightProgress(short, left + 3_600_000 * 2, { ...status, fetched_at: new Date(left + 3_600_000 * 2 - 60_000).toISOString() })).toBe(AIRBORNE_MAX);
  });
  it("keeps a departed or diverted flight short of the destination until it lands", () => {
    expect(flightProgress(flight, estArr + 3_600_000, live({ state: "departed" }, estArr + 3_600_000))).toBe(AIRBORNE_MAX);
    expect(flightProgress(flight, estArr + 3_600_000, live({ state: "diverted", dep_actual: "2026-11-20T22:50" }, estArr + 3_600_000))).toBe(AIRBORNE_MAX);
  });
  it("puts a landed flight at the destination and a cancelled one at the origin", () => {
    expect(flightProgress(flight, dep - 1000, live({ state: "landed" }, dep - 1000))).toBe(1);
    expect(flightProgress(flight, arr, live({ state: "cancelled" }))).toBe(0);
  });
  it("follows the booked times with no live status, when it is stale, or when offline", () => {
    const half = dep + (arr - dep) / 2;
    expect(flightProgress(flight, half)).toBe(0.5);
    expect(flightProgress(flight, half, null)).toBe(0.5);
    expect(flightProgress(flight, half, live({ state: "scheduled" }, half))).toBe(0.5);
    expect(flightProgress(flight, half, live({}, half - 4 * 3_600_000))).toBe(0.5);
    expect(flightProgress(flight, half, live({}, half), false)).toBe(0.5);
  });
  it("keeps the plane at the origin for a flight with no times", () => {
    expect(flightProgress(segment({ details: { time_unknown: "yes" } }), dep, live({ state: "departed" }, dep))).toBe(0);
  });
});

describe("shipProgress and shipLeft", () => {
  const ship = segment({ kind: "cruise", origin: "Miami", destination: "Miami", start_local: "2026-11-21T16:00", start_zone: NY, end_local: "2026-11-28T07:00", end_zone: NY });
  const from = at("2026-11-21T16:00", NY), to = at("2026-11-28T07:00", NY);
  it("keeps the ship at the dock before embarking, moves it with elapsed time and rests it at the end", () => {
    expect(shipProgress(ship, from - 3_600_000)).toBe(0);
    expect(shipProgress(ship, from + (to - from) / 2)).toBe(0.5);
    expect(shipProgress(ship, to + 3_600_000)).toBe(1);
  });
  it("keeps an untimed cruise at the start", () => {
    expect(shipProgress({ ...ship, details: { time_unknown: "yes" } }, from + (to - from) / 2)).toBe(0);
  });
  it("puts the tile's left edge at the line's start and its right edge at the line's end", () => {
    expect(shipLeft(0)).toBe("calc((100% - 2.25rem) * 0)");
    expect(shipLeft(0.5)).toBe("calc((100% - 2.25rem) * 0.5)");
    expect(shipLeft(1)).toBe("calc((100% - 2.25rem) * 1)");
  });
  it("runs the solid part from the line's start to the middle of the tile", () => {
    expect(shipTrail(0.5)).toBe("calc((100% - 2.25rem) * 0.5 + 1.125rem)");
    expect(shipTrail(1)).toBe("calc((100% - 2.25rem) * 1 + 1.125rem)");
    expect(shipTrail(7)).toBe(shipTrail(1));
    expect(shipTrail(Number.NaN)).toBe(shipTrail(0));
  });
  it("clamps a progress outside 0 to 1 and one that isn't a number", () => {
    expect(shipLeft(-1)).toBe(shipLeft(0));
    expect(shipLeft(3)).toBe(shipLeft(1));
    expect(shipLeft(Number.NaN)).toBe(shipLeft(0));
  });
});

describe("seatsInOrder", () => {
  it("puts seats in order by row, then letter, without repeats", () => {
    expect(seatsInOrder("35C, 36D, 36E, 35A, 35B")).toBe("35A, 35B, 35C, 36D, 36E");
    expect(seatsInOrder("10A, 9B, 9A, 9A")).toBe("9A, 9B, 10A");
  });
  it("leaves one seat, no seat and a seat without a letter as they are", () => {
    expect(seatsInOrder("14C")).toBe("14C");
    expect(seatsInOrder("31")).toBe("31");
    expect(seatsInOrder("")).toBe("");
  });
  it("orders the seats in a flight's subline", () => {
    expect(subline(segment({ kind: "flight", provider: "Example Air", details: { flight_number: "EA 1", seat: "12B, 12A" } }), true)).toContain("Seat 12A, 12B");
  });
});

describe("vendorLink", () => {
  const withOpen = (open: string | null, open_kind: "app" | "website" | null, app: string | null = null) =>
    segment({ links: { app, open, open_kind, boarding: null, boarding_by: null, directions: null, call: null } });
  it("is Open in app for an app link and Open website for a website one, on a phone", () => {
    expect(vendorLink(withOpen("https://www.marriott.com/", "app"), true)).toEqual({ href: "https://www.marriott.com/", label: "Open in app" });
    expect(vendorLink(withOpen("https://www.avis.com/", "website"), true)).toEqual({ href: "https://www.avis.com/", label: "Open website" });
  });
  it("is nothing on a computer, for a vendor with no link, or when the booking has its own link", () => {
    expect(vendorLink(withOpen("https://www.marriott.com/", "app"), false)).toBeNull();
    expect(vendorLink(withOpen(null, null), true)).toBeNull();
    expect(vendorLink(withOpen("https://www.marriott.com/", "app", "https://example.com/manage"), true)).toBeNull();
  });
});

describe("trip travellers", () => {
  const jane: Traveler = { id: 1, person_id: 1, name: "Jane Doe", seat: null };
  const sam: Traveler = { id: 2, person_id: 2, name: "Sam Doe", seat: null };
  const printed: Traveler = { id: 3, person_id: null, name: "DOE/MIA MISS", seat: null };
  const stay = (travelers: Traveler[], extra = {}) => segment({ id: 9, kind: "hotel", provider: "Local Inn", booked_by: 1, travelers, ...extra });

  it("lists everyone once, in order of first appearance", () => {
    const all = tripTravellers([
      segment({ id: 1, travelers: [sam, printed] }),
      stay([{ ...jane, id: 4 }, { ...sam, id: 5 }, { ...printed, id: 6, name: "doe/mia miss" }]),
    ]);
    expect(all.map((who) => who.name)).toEqual(["Sam Doe", "DOE/MIA MISS", "Jane Doe"]);
  });

  it("falls back for an unnamed traveller", () => {
    expect(tripTravellers([segment({ travelers: [{ id: 1, person_id: null, name: "  ", seat: null }] })]).map((who) => who.name)).toEqual([UNNAMED_TRAVELLER]);
  });

  it("shows the top line for several people or for one who is not the viewer", () => {
    const one = tripTravellers([segment({ travelers: [jane] })]);
    expect(showTripTravellers(one, 1)).toBe(false);
    expect(showTripTravellers(one, 2)).toBe(true);
    expect(showTripTravellers(one, null)).toBe(true);
    expect(showTripTravellers(tripTravellers([segment({ travelers: [jane, sam] })]), 1)).toBe(true);
    expect(showTripTravellers([], 1)).toBe(false);
  });

  it("keeps travellers on a flight and a cruise and never lists them on a hotel, rental car or parking booking", () => {
    const flight = segment({ id: 1, travelers: [jane, sam] });
    const all = tripTravellers([flight, stay([jane, sam])]);
    expect(showBookingTravellers(flight, all)).toBe(true);
    for (const travelers of [[jane, sam], [jane], []]) {
      expect(showBookingTravellers(segment({ kind: "cruise", provider: "Local Line", travelers }), all)).toBe(true);
    }
    for (const kind of ["hotel", "car", "parking"] as const) {
      expect(showBookingTravellers(segment({ kind, provider: "Local", travelers: [jane, sam] }), all)).toBe(false);
      expect(showBookingTravellers(segment({ kind, provider: "Local", travelers: [jane] }), all)).toBe(false);
      expect(showBookingTravellers(segment({ kind, provider: "Local", travelers: [] }), all)).toBe(false);
    }
  });

  it("keeps a train's rule: hidden for the trip's full set, shown for a smaller one or with a seat", () => {
    const all = tripTravellers([segment({ travelers: [jane, sam] })]);
    const train = (travelers: Traveler[]) => segment({ kind: "train", provider: "Local Rail", travelers });
    expect(showBookingTravellers(train([jane, sam]), all)).toBe(false);
    expect(showBookingTravellers(train([jane]), all)).toBe(true);
    expect(showBookingTravellers(train([{ ...jane, seat: "12A" }, sam]), all)).toBe(true);
  });

  it("gives each found loyalty number once, with no names, and nothing for a booking without a program", () => {
    const hotel = segment({ kind: "hotel", provider: "Marriott", booked_by: 1, travelers: [jane, sam] });
    const mine = membership({ id: 1, person_id: 1, kind: "hotel", program: "Marriott Bonvoy" });
    const theirs = membership({ id: 2, person_id: 2, kind: "hotel", program: "Marriott Bonvoy" });
    expect(loyaltyNumbers(hotel, [mine])).toEqual([mine]);
    expect(loyaltyNumbers(hotel, [mine, theirs])).toEqual([mine, theirs]);
    expect(loyaltyNumbers(hotel, [])).toEqual([]);
    expect(loyaltyNumbers(segment({ kind: "parking", travelers: [jane] }), [mine])).toEqual([]);
  });

  it("leaves out someone who is only on a cancelled booking, and still shows a cancelled train's travellers", () => {
    const live = segment({ id: 1, travelers: [jane] });
    const cancelled = stay([sam], { status: "cancelled" });
    const all = tripTravellers([live, cancelled]);
    expect(all.map((who) => who.name)).toEqual(["Jane Doe"]);
    expect(showBookingTravellers(cancelled, all)).toBe(false);
    expect(showBookingTravellers(segment({ kind: "train", provider: "Local Rail", status: "cancelled", travelers: [sam] }), all)).toBe(true);
  });
});


describe("a rental car's address beside its pick-up", () => {
  it("is the same place when the text matches, ignoring case and spacing", () => {
    expect(samePlace("Example  Rental", "example rental ")).toBe(true);
    expect(samePlace("1 Rental Way", "Example Rental")).toBe(false);
    expect(samePlace("", "")).toBe(false);
    expect(samePlace(undefined, "Example Rental")).toBe(false);
  });

  it("is left out for a car only when it repeats the pick-up", () => {
    const car = (address: string) => ({ kind: "car" as const, origin: "Example Rental", details: { address } });
    expect(extraAddress(car("Example Rental"))).toBeUndefined();
    expect(extraAddress(car("1 Rental Way"))).toBe("1 Rental Way");
    expect(extraAddress({ kind: "hotel", origin: "Example Rental", details: { address: "Example Rental" } })).toBe("Example Rental");
  });
});


describe("a flight headline by evidence", () => {
  const flight = segment({ id: 9, start_local: "2026-11-20T19:00", start_zone: NY, end_local: "2026-11-21T07:10", end_zone: LON });
  const dep = at("2026-11-20T19:00", NY), arr = at("2026-11-21T07:10", LON), HOUR = 3_600_000;
  const live = (extra: Partial<FlightStatus> = {}): FlightStatus => ({
    segment_id: 1, state: "delayed", origin: "JFK", destination: "LHR",
    dep_scheduled: "2026-11-20T19:00", dep_estimated: "2026-11-20T19:50", dep_actual: null, dep_zone: NY, dep_terminal: null, dep_gate: null,
    arr_scheduled: "2026-11-21T07:10", arr_estimated: "2026-11-21T08:05", arr_actual: null, arr_zone: LON, arr_terminal: null, arr_gate: null,
    arr_baggage: null, dep_check_in: null, delay_minutes: 50, fetched_at: new Date(dep - HOUR).toISOString(), ...extra,
  });
  const afterDeparture = dep + HOUR;

  it("says under way and landed from the clock when there is no live status", () => {
    expect(passHeadline(flight, dep + HOUR)).toMatch(/^Under way, arrives in/);
    expect(passHeadline(flight, arr - HOUR)).toMatch(/^Under way, arrives in/);
    expect(passHeadline(flight, arr + HOUR)).toBe("Landed");
  });
  it("qualifies a delayed flight instead of calling it under way", () => {
    expect(passHeadline(flight, dep - 2 * HOUR, live())).toBe("Delayed 50 min, expected to leave in 2 h 50 min");
    expect(passHeadline(flight, dep + 60_000 * 55, live({ fetched_at: new Date(dep + 60_000 * 50).toISOString() }))).toBe("Delayed 50 min, not yet confirmed as departed");
    expect(passHeadline(flight, afterDeparture, live({ dep_estimated: null, fetched_at: new Date(dep).toISOString() }))).toBe("Delayed 50 min, not yet confirmed as departed");
  });
  it("shows a live cancellation or diversion over the booked times", () => {
    expect(passHeadline(flight, arr + HOUR, live({ state: "cancelled" }))).toBe("Cancelled by the airline");
    expect(passHeadline(flight, dep - 2 * HOUR, live({ state: "cancelled" }))).toBe("Cancelled by the airline");
    expect(passHeadline(flight, afterDeparture, live({ state: "diverted", fetched_at: new Date(dep).toISOString() }))).toBe("Diverted");
  });
  it("says landed or departed only when live status does", () => {
    expect(passHeadline(flight, arr + HOUR, live({ state: "landed" }))).toBe("Landed");
    expect(passHeadline(flight, arr + 24 * HOUR, live({ state: "landed", fetched_at: new Date(arr).toISOString() }))).toBe("Landed");
    expect(passHeadline(flight, afterDeparture, live({ state: "departed", fetched_at: new Date(dep).toISOString() }))).toBe("Departed, expected to arrive in 7 h 5 min");
    expect(passHeadline(flight, arr + 2 * HOUR, live({ state: "departed", arr_estimated: null, fetched_at: new Date(arr + HOUR).toISOString() }))).toBe("Departed, arrival not yet confirmed");
  });
  it("falls back to the schedule when live status is stale, unavailable or offline", () => {
    const stale = live({ state: "departed", fetched_at: new Date(dep - 4 * HOUR).toISOString() });
    expect(flightEvidence(stale, dep + HOUR)).toBe("scheduled");
    expect(passHeadline(flight, dep + HOUR, stale)).toBe(`Under way, arrives in ${until(arr - dep - HOUR)}`);
    expect(passHeadline(flight, arr + HOUR, undefined)).toBe("Landed");
    expect(passHeadline(flight, arr + HOUR, null)).toBe("Landed");
    const fresh = live({ state: "departed", fetched_at: new Date(dep).toISOString() });
    expect(passHeadline(flight, dep + HOUR, fresh, false)).toBe(passHeadline(flight, dep + HOUR));
    expect(passHeadline(flight, arr + HOUR, live({ state: "landed" }), false)).toBe("Landed");
    expect(flightEvidence(live({ fetched_at: "not a date" }), dep)).toBe("scheduled");
  });
  it("treats an on-time live status as no more than the schedule", () => {
    expect(passHeadline(flight, arr + HOUR, live({ state: "scheduled", fetched_at: new Date(arr).toISOString() }))).toBe("Landed");
  });
  it("keeps a terminal airline status for good, whatever the clock, its age or the connection", () => {
    const old = new Date(dep - 30 * 24 * HOUR).toISOString();
    for (const online of [true, false]) {
      expect(passHeadline(flight, dep - 5 * HOUR, live({ state: "landed", fetched_at: old }), online)).toBe("Landed");
      expect(passHeadline(flight, arr + 40 * 24 * HOUR, live({ state: "cancelled", fetched_at: old }), online)).toBe("Cancelled by the airline");
      expect(passHeadline(flight, arr + 40 * 24 * HOUR, live({ state: "diverted", fetched_at: old }), online)).toBe("Diverted");
    }
  });
  it("never takes a non-terminal airline status as proof for the past", () => {
    for (const state of ["scheduled", "delayed", "departed"] as const) {
      const only = live({ state, fetched_at: new Date(dep + HOUR).toISOString() });
      expect(flightEvidence(only, arr + 10 * HOUR)).toBe("scheduled");
      expect(passHeadline(flight, arr + 10 * HOUR, only)).toBe("Landed");
      expect(passHeadline(flight, dep + 5 * HOUR, live({ state, fetched_at: new Date(dep - 20 * HOUR).toISOString() }))).toMatch(/^Under way, arrives in/);
    }
  });
  it("pins the wording before and during the check-in reminder window", () => {
    expect(passHeadline(flight, dep - 30 * HOUR)).toBe("Check-in opens in 6 h");
    expect(passHeadline(flight, dep - 3 * HOUR)).toBe("Check-in is open, departs in 3 h");
  });
});

describe("dayShift", () => {
  it("is empty on the same calendar day, however late the clock", () => {
    expect(dayShift("2026-11-20T06:00", "2026-11-20T23:59")).toBe("");
    expect(dayShift(null, "2026-11-20T19:00")).toBe("");
    expect(dayShift("2026-11-20T19:00", null)).toBe("");
  });
  it("counts overnight arrivals as +1 and +2 days by the dates at each place", () => {
    expect(dayShift("2026-11-20T22:00", "2026-11-21T06:00")).toBe("+1 day");
    expect(dayShift("2026-11-20T22:00", "2026-11-22T06:00")).toBe("+2 days");
    expect(dayShiftWords("2026-11-20T22:00", "2026-11-22T06:00")).toBe("2 days later on the calendar than departure");
  });
  it("counts a date-line crossing that lands on an earlier date as −1 day", () => {
    expect(dayShift("2026-11-21T01:00", "2026-11-20T19:00")).toBe("−1 day");
    expect(dayShiftWords("2026-11-21T01:00", "2026-11-20T19:00")).toBe("1 day earlier on the calendar than departure");
  });
  it("is not moved by a daylight-saving change on the night", () => {
    expect(dayShift("2026-03-07T23:30", "2026-03-08T07:00")).toBe("+1 day");
    expect(dayShift("2026-11-01T00:30", "2026-11-01T07:00")).toBe("");
  });
});

describe("finding a trip", () => {
  const lisbon = trip([segment({ provider: "TAP Air Portugal" })], { name: "Spring in Lisbon", destination: "Lisbon, Portugal", start_date: "2024-12-28", end_date: "2025-01-03" });
  it("matches every word against the name, the destination and the providers, ignoring case", () => {
    expect(matchesText(lisbon, "")).toBe(true);
    expect(matchesText(lisbon, "  spring LISBON ")).toBe(true);
    expect(matchesText(lisbon, "portugal tap")).toBe(true);
    expect(matchesText(lisbon, "lisbon paris")).toBe(false);
    expect(matchesText(trip([segment({ provider: null })], { name: "Home", destination: null }), "null")).toBe(false);
  });
  it("counts a trip in each year it spans, and lists the years newest first", () => {
    expect(inYear(lisbon, 2024)).toBe(true);
    expect(inYear(lisbon, 2025)).toBe(true);
    expect(inYear(lisbon, 2023)).toBe(false);
    expect(inYear(trip([], { start_date: null, end_date: null }), 2025)).toBe(false);
    expect(tripYears([lisbon, trip([], { start_date: null, end_date: null }), trip([], { start_date: "2022-05-01", end_date: null })])).toEqual([2025, 2024, 2022]);
  });
});

describe("trip card wording", () => {
  const dates = (start_date: string | null, end_date: string | null) => ({ start_date, end_date });
  it("writes the stub and the strip", () => {
    expect(stubWords(dates("2026-10-18", "2026-10-27"), "2026-10-05")).toEqual({ month: "Oct", day: "18", note: "to 27" });
    expect(stubWords(dates("2026-10-30", "2026-11-02"), "2026-10-05").note).toBe("to Nov 2");
    expect(stubWords(dates("2026-10-18", "2026-10-18"), "2026-10-05").note).toBe("");
    expect(stubWords(dates("2027-01-02", "2027-01-05"), "2026-10-05").note).toBe("2027");
    expect(stubWords(dates(null, null), "2026-10-05")).toEqual({ month: "", day: "", note: "No dates" });
    expect(stripLabel(dates("2026-10-18", "2026-10-27"), "2026-10-05")).toBe("OCT 18 – 27");
    expect(stripLabel(dates("2027-01-02", "2027-01-05"), "2026-10-05")).toBe("JAN 2 – 5, 2027");
    expect(stripLabel(dates(null, null), "2026-10-05")).toBe("NO DATES");
    expect(tripRangeLabel(dates(null, "2026-03-04"))).toBe("Mar 4");
  });
  it("follows the viewer's locale for the order of month and day", () => {
    const language = vi.spyOn(navigator, "language", "get").mockReturnValue("en-GB");
    expect(tripRangeLabel(dates("2026-10-18", "2026-10-27"))).toBe("18 – 27 Oct");
    expect(tripRangeLabel(dates("2026-10-30", "2026-11-02"))).toBe("30 Oct – 2 Nov");
    expect(stubWords(dates("2026-10-30", "2026-11-02"), "2026-10-05")).toEqual({ month: "Oct", day: "30", note: "to 2 Nov" });
    language.mockReturnValue("fr-FR");
    expect(tripRangeLabel(dates("2026-10-18", "2026-10-27"))).toBe("18 – 27 oct.");
    language.mockRestore();
  });
  it("counts down from the viewer's day", () => {
    const from = (start: string | null) => countdown({ start_date: start }, "2026-10-05");
    expect([from("2026-10-03"), from("2026-10-05"), from("2026-10-06"), from("2026-10-07"), from("2026-12-14"), from(null)]).toEqual(["Under way", "Today", "Tomorrow", "In 2 days", "In 70 days", ""]);
  });
  it("counts nights, and says nothing for a day trip or no dates", () => {
    expect(nightsWords(dates("2026-10-18", "2026-10-19"))).toBe("1 night");
    expect(nightsWords(dates("2026-10-18", "2026-10-27"))).toBe("9 nights");
    expect(nightsWords(dates("2026-10-18", "2026-10-18"))).toBe("");
    expect(nightsWords(dates(null, null))).toBe("");
  });
  it("names the people on a trip once, keeping their ids", () => {
    expect(tripPeople(trip([segment({ id: 1 }), segment({ id: 2 })]))).toEqual([{ id: 1, name: "Jane Doe" }]);
  });
  const twoYears = () => [trip([segment({ start_local: "2026-01-04T09:00", end_local: "2026-01-06T09:00" })], { id: 1 }), trip([segment({ id: 2, kind: "hotel", start_local: "2025-12-30T09:00", end_local: "2026-01-02T09:00" })], { id: 2 }), trip([segment({ id: 3, start_local: "2026-02-04T09:00", end_local: "2026-02-06T09:00" })], { id: 3 })];
  it("groups past trips under the year they started, newest first", () => {
    const groups = pastByYear(twoYears());
    expect(groups.map((g) => [g.year, g.trips.map((t) => t.id), g.totals])).toEqual([[2026, [1, 3], "2 trips"], [2025, [2], "1 trip"]]);
  });
  it("adds each year's photo total from the counts it is given", () => {
    const groups = pastByYear(twoYears(), new Map([[1, 100], [3, 68], [2, 1]]));
    expect(groups.map((g) => [g.year, g.photos, g.totals])).toEqual([[2026, 168, "2 trips · 168 photos"], [2025, 1, "1 trip · 1 photo"]]);
  });
  it("leaves photos out of a year's totals when none are counted", () => {
    expect(pastByYear(twoYears(), new Map([[1, 0]])).map((g) => g.totals)).toEqual(["2 trips", "1 trip"]);
  });
  it("writes a card's dates with no spaces round the dash, and lists the people with 'and'", () => {
    expect(cardRange({ start_date: "2026-09-03", end_date: "2026-09-10" })).toBe("Sep 3–10");
    expect(cardRange({ start_date: "2025-12-29", end_date: "2026-01-03" })).toBe("Dec 29–Jan 3");
    expect(cardRange({ start_date: "2026-09-03", end_date: "2026-09-03" })).toBe("Sep 3");
    expect(nameList([])).toBe("");
    expect(nameList(["Ada Brook"])).toBe("Ada Brook");
    expect(nameList(["Ada Brook", "June Brook"])).toBe("Ada Brook and June Brook");
    expect(nameList(["Ada Brook", "June Brook", "Tom Brook"])).toBe("Ada Brook, June Brook and Tom Brook");
  });
  it("writes the travellers of bookings once each, by first name", () => {
    const jane = { id: 1, person_id: 1, name: "Jane Doe", seat: null }, sam = { id: 2, person_id: 2, name: "Sam Doe", seat: null }, mia = { id: 3, person_id: null, name: " mia Doe ", seat: null };
    const bookings = [segment({ travelers: [jane, sam] }), segment({ travelers: [{ ...jane, id: 4 }, mia, { ...mia, id: 5, name: "MIA DOE" }] })];
    expect(bookingTravellers(bookings).people).toEqual([{ id: 1, name: "Jane Doe" }, { id: 2, name: "Sam Doe" }, { id: null, name: " mia Doe " }]);
    expect(bookingTravellers(bookings).names).toBe("Jane, Sam & mia");
    expect(bookingTravellers([segment({ travelers: [jane, sam] })]).names).toBe("Jane & Sam");
    expect(bookingTravellers([segment({ travelers: [jane] })]).names).toBe("Jane");
    expect(bookingTravellers([segment({ travelers: [] })])).toEqual({ people: [], names: "" });
  });
  it("names a card by its parts, leaving out the ones it hasn't got", () => {
    const lisbon = trip([segment({ start_local: "2026-09-03T09:00", end_local: "2026-09-10T10:00", travelers: [{ id: 1, person_id: 1, name: "Ada Brook", seat: null }, { id: 2, person_id: 2, name: "June Brook", seat: null }] })], { id: 9, name: "Lisbon + Alentejo", start_date: "2026-09-03", end_date: "2026-09-10" });
    expect(cardLabel(lisbon, 168, "534 mi")).toBe("Lisbon + Alentejo, Sep 3–10, 7 nights, 534 mi, 168 photos, Ada Brook and June Brook");
    expect(cardLabel(lisbon, 1, "")).toBe("Lisbon + Alentejo, Sep 3–10, 7 nights, 1 photo, Ada Brook and June Brook");
    expect(cardLabel(lisbon, 0, "")).toBe("Lisbon + Alentejo, Sep 3–10, 7 nights, Ada Brook and June Brook");
  });
});

describe("bookingCounts", () => {
  it("counts the live bookings by kind, in the kinds' order, and says each in the singular or plural", () => {
    const stay = (id: number, status: "confirmed" | "cancelled" = "confirmed") => segment({ id, kind: "hotel", status });
    const found = bookingCounts(trip([segment({ id: 1 }), segment({ id: 2 }), stay(3), stay(4), stay(5), segment({ id: 6, kind: "car" }), stay(7, "cancelled")]));
    expect(found.total).toBe(6);
    expect(found.kinds).toEqual(["flight", "hotel", "car"]);
    expect(found.words).toBe("2 flights · 3 stays · 1 car");
  });

  it("counts a trip whose every booking is cancelled by all of them", () => {
    const found = bookingCounts(trip([segment({ id: 1, status: "cancelled" })]));
    expect(found).toEqual({ total: 1, kinds: ["flight"], words: "1 flight" });
  });

  it("is empty for a trip with no bookings", () => {
    expect(bookingCounts(trip([]))).toEqual({ total: 0, kinds: [], words: "" });
  });
});

describe("bookingGroups", () => {
  const stay = segment({ id: 2, kind: "hotel", origin: "Lodge", start_local: "2026-06-12T15:00", end_local: "2026-06-15T11:00" });
  const out = segment({ id: 1, kind: "flight", start_local: "2026-06-12T09:40", end_local: "2026-06-12T10:52" });
  const back = segment({ id: 3, kind: "flight", origin: "FLG", destination: "DEN", start_local: "2026-06-19T18:15", end_local: "2026-06-19T20:55", details: { flight_number: "AA 9" } });
  const car = segment({ id: 4, kind: "car", start_local: "2026-06-12T11:30", end_local: "2026-06-19T16:00" });
  const parking = segment({ id: 5, kind: "parking", start_local: "2026-06-12T06:00", end_local: "2026-06-19T22:00" });
  const sameDayCar = segment({ id: 6, kind: "car", start_local: "2026-06-14T09:00", end_local: "2026-06-14T17:00" });

  it("puts Whole trip first, one group per day in date order, and Other last", () => {
    const undated = segment({ id: 8, kind: "visit", start_local: "", end_local: "" });
    const groups = bookingGroups([undated, parking, back, stay, car, out]);
    expect(groups.map((g) => g.key)).toEqual(["whole", "2026-06-12", "2026-06-19", "other"]);
    expect(groups.map((g) => g.cards.map((c) => c.lead.id))).toEqual([[4], [5, 1, 2], [3], [8]]);
  });
  it("lists a stay on its check-in day only", () => {
    expect(bookingGroups([stay, out]).flatMap((g) => g.cards).length).toBe(2);
    expect(bookingGroups([stay]).map((g) => g.key)).toEqual(["2026-06-12"]);
  });
  it("puts parking on its start day, and a one-day car on its day", () => {
    expect(bookingGroups([parking, sameDayCar]).map((g) => [g.key, g.heading])).toEqual([["2026-06-12", dayLabel("2026-06-12T00:00")], ["2026-06-14", dayLabel("2026-06-14T00:00")]]);
  });
  it("orders parking among the day's bookings by its start time", () => {
    const early = { ...parking, start_local: "2026-06-12T06:00" };
    const late = { ...parking, id: 9, start_local: "2026-06-12T10:00" };
    expect(bookingGroups([stay, late, out, early]).map((g) => g.cards.map((c) => c.lead.id))).toEqual([[5, 1, 9, 2]]);
  });
  it("keeps Other for a booking with no usable date, and drops it when none", () => {
    const undated = { ...parking, id: 10, start_local: "", end_local: "" };
    expect(bookingGroups([parking, undated]).map((g) => g.key)).toEqual(["2026-06-12", "other"]);
    expect(bookingGroups([parking]).map((g) => g.key)).toEqual(["2026-06-12"]);
  });
  it("has no empty groups", () => {
    expect(bookingGroups([])).toEqual([]);
    expect(bookingGroups([out]).map((g) => g.heading)).toEqual([dayLabel("2026-06-12T00:00")]);
  });
  it("keeps one booking's legs on one row", () => {
    const leg = { ...back, id: 7, details: { flight_number: "AA 9" } };
    expect(bookingGroups([back, leg]).flatMap((g) => g.cards)).toHaveLength(1);
  });
});

describe("bookingDetail for parking", () => {
  const park = (start: string, end: string) => segment({ id: 5, kind: "parking", start_local: start, end_local: end });
  const card = (s: ReturnType<typeof segment>) => bookingCards([s])[0];

  it("reads Park and the days, as a stay reads Check in and the nights", () => {
    expect(bookingDetail(card(park("2026-12-07T05:00", "2026-12-11T22:00")), false)).toBe("Park · 4 days");
    expect(bookingDetail(card(park("2026-12-07T05:00", "2026-12-08T22:00")), false)).toBe("Park · 1 day");
  });
  it("reads the times for a same-day booking", () => {
    expect(bookingDetail(card(park("2026-12-07T05:00", "2026-12-07T22:00")), false)).toBe("Park · 5:00 AM – 10:00 PM");
  });
  it("reads the dates and days when shown flat", () => {
    expect(bookingDetail(card(park("2026-12-07T05:00", "2026-12-11T22:00")), true)).toBe("Dec 7–11 · 4 days");
  });
  it("leaves a stay as it was", () => {
    const stay = segment({ id: 2, kind: "hotel", origin: "Lodge", start_local: "2026-12-07T15:00", end_local: "2026-12-11T11:00" });
    expect(bookingDetail(card(stay), false)).toBe("Check in · 4 nights");
  });
});

describe("zoneLabel", () => {
  it("says nothing for the viewer's own zone, or one on the same clock", () => {
    expect(zoneLabel("America/Chicago", "2026-12-07T07:04", "America/Chicago")).toBe("");
    expect(zoneLabel("America/Menominee", "2026-12-07T07:04", "America/Chicago")).toBe("");
  });

  it("names another zone by its short abbreviation for that date", () => {
    expect(zoneLabel("America/Phoenix", "2026-12-07T10:00", "America/Chicago")).toBe("MST");
    expect(zoneLabel("America/Los_Angeles", "2026-07-07T10:00", "America/Chicago")).toBe("PDT");
    expect(zoneLabel("America/Denver", "2026-07-07T10:00", "America/Chicago")).toBe("MDT");
    expect(zoneLabel("America/Chicago", "2026-12-07T10:00", "America/New_York")).toBe("CST");
  });

  it("falls back to the city when the zone has no letter abbreviation", () => {
    expect(zoneLabel("Asia/Karachi", "2026-12-07T10:00", "America/Chicago")).toBe("Karachi time");
    expect(zoneLabel("America/Argentina/Buenos_Aires", "2026-12-07T10:00", "America/Chicago")).toBe("Buenos Aires time");
  });
});

describe("codesNow", () => {
  const lot = segment({ id: 7, kind: "parking", provider: "Lot A", origin: "Lot A", destination: null, start_local: "2026-11-20T06:00", start_zone: NY, end_local: "2026-11-27T17:00", end_zone: NY, details: {}, gate_code: { state: "ready", day: "2026-11-01" } });
  const trips = [trip([lot])];

  it("offers the code from three hours before entry to two hours after", () => {
    expect(codesNow(trips, at("2026-11-20T02:59", NY))).toEqual([]);
    expect(codesNow(trips, at("2026-11-20T03:00", NY))).toEqual([{ segment: lot, moment: "entry" }]);
    expect(codesNow(trips, at("2026-11-20T07:59", NY))).toEqual([{ segment: lot, moment: "entry" }]);
    expect(codesNow(trips, at("2026-11-20T08:00", NY))).toEqual([]);
  });

  it("offers it again from twelve hours before the exit until the exit time", () => {
    expect(codesNow(trips, at("2026-11-27T04:59", NY))).toEqual([]);
    expect(codesNow(trips, at("2026-11-27T05:00", NY))).toEqual([{ segment: lot, moment: "exit" }]);
    expect(codesNow(trips, at("2026-11-27T17:00", NY))).toEqual([]);
  });

  it("offers nothing without a ready code, for a cancelled booking, with no times or for another kind", () => {
    const when = at("2026-11-20T05:00", NY);
    expect(codesNow([trip([{ ...lot, gate_code: { state: "choose", day: "2026-11-01" } }])], when)).toEqual([]);
    expect(codesNow([trip([{ ...lot, status: "cancelled" }])], when)).toEqual([]);
    expect(codesNow([trip([{ ...lot, details: { time_unknown: "yes" } }])], when)).toEqual([]);
    expect(codesNow([trip([{ ...lot, kind: "hotel" }])], when)).toEqual([]);
  });
});
