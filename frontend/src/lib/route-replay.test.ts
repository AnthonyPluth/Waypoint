import { readFileSync } from "node:fs";
import { geoDistance } from "d3-geo";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Trip, TripPlaces } from "./api-types";
import { MIN_ZOOM_SHARE, SINGLE_STOP_MS, activeStop, cameraAt, canReplay, legProgress, labelLit, legsOf, localRuns, markerNudges, maxStops, momentText, NUDGE_PX, numberLabel, numberMarks, planeAt, positions, previewOf, previewTitle, reached, replayMs, routeProjection, stopDates, stopLine, stopsOf, worthLocating, worthMapping, worthPreviewing, type Preview, type Stop } from "./route-replay";
import { segment, trip } from "../test/fixtures";
import { isDrive } from "./driving-routes";

const places: TripPlaces = {
  home: null,
  airports: [
    { code: "MSP", city: "Minneapolis", latitude: 44.8848, longitude: -93.2223 },
    { code: "SFO", city: "San Francisco", latitude: 37.6213, longitude: -122.379 },
    { code: "OAK", city: "Oakland", latitude: 37.7213, longitude: -122.2208 },
  ],
  cities: [
    { city: "san francisco", latitude: 37.6213, longitude: -122.379 },
    { city: "napa", latitude: 38.2975, longitude: -122.2869 },
  ],
  stays: [],
};
const out = segment({ id: 1, origin: "MSP", destination: "SFO", start_local: "2025-12-05T08:00", start_zone: "America/Chicago", end_local: "2025-12-05T10:30", end_zone: "America/Los_Angeles" });
const stay = segment({ id: 2, kind: "hotel", origin: "Bayview Inn", destination: "San Francisco", start_local: "2025-12-05T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-11T11:00", end_zone: "America/Los_Angeles" });
const back = segment({ id: 3, origin: "SFO", destination: "MSP", start_local: "2025-12-11T13:00", start_zone: "America/Los_Angeles", end_local: "2025-12-11T18:50", end_zone: "America/Chicago" });
const names = (stops: Stop[]) => stops.map((s) => s.name);

describe("stopsOf", () => {
  it("puts the stops in time order and keeps the hotel and the return flight as stops of their own", () => {
    const stops = stopsOf(trip([back, stay, out]), places);
    expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Bayview Inn", "San Francisco", "Minneapolis"]);
    expect(stops.map((s) => s.kind)).toEqual(["airport", "airport", "stay", "airport", "airport"]);
    expect(stops.map((s) => [s.from.slice(0, 10), s.to.slice(0, 10)])).toEqual([["2025-12-05", "2025-12-05"], ["2025-12-05", "2025-12-05"], ["2025-12-05", "2025-12-11"], ["2025-12-11", "2025-12-11"], ["2025-12-11", "2025-12-11"]]);
    expect(stops.map((s) => s.via)).toEqual([null, "flight", null, null, "flight"]);
  });

  it("merges only consecutive duplicates: a connection's airport once, a hotel never into an airport", () => {
    const hop = segment({ id: 4, origin: "SFO", destination: "OAK", start_local: "2025-12-05T12:00", start_zone: "America/Los_Angeles", end_local: "2025-12-05T13:00", end_zone: "America/Los_Angeles" });
    expect(names(stopsOf(trip([out, hop]), places))).toEqual(["Minneapolis", "San Francisco", "Oakland"]);
    const kinds = stopsOf(trip([out, stay]), places).map((s) => s.kind);
    expect(kinds).toEqual(["airport", "airport", "stay"]);
  });

  it("skips stops with no coordinates and keeps the rest in order", () => {
    const unknown = segment({ id: 4, kind: "hotel", origin: "Nowhere Inn", destination: "Nowhereville", start_local: "2025-12-06T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-07T11:00", end_zone: "America/Los_Angeles" });
    const noWhere = segment({ id: 5, kind: "hotel", origin: "Quay Lodge", destination: null, start_local: "2025-12-07T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-08T11:00", end_zone: "America/Los_Angeles" });
    const rental = segment({ id: 6, kind: "car", origin: "SFO airport", destination: "SFO airport", start_local: "2025-12-05T12:00", start_zone: "America/Los_Angeles", end_local: "2025-12-11T12:00", end_zone: "America/Los_Angeles" });
    const lost = segment({ id: 7, origin: "ZZZ", destination: "SFO", start_local: "2025-12-12T08:00", start_zone: "America/Los_Angeles", end_local: "2025-12-12T09:00", end_zone: "America/Los_Angeles" });
    expect(names(stopsOf(trip([out, unknown, noWhere, rental, stay, lost]), places))).toEqual(["Minneapolis", "San Francisco", "Bayview Inn", "San Francisco"]);
  });

  describe("a rental car at a place the trip already visits", () => {
    const la = "America/Los_Angeles";
    const napa = segment({ id: 4, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-05T16:00", start_zone: la, end_local: "2025-12-11T11:00", end_zone: la });
    const rental = segment({ id: 5, kind: "car", origin: "San Francisco", destination: "San Francisco", start_local: "2025-12-05T11:00", start_zone: la, end_local: "2025-12-11T12:00", end_zone: la });
    const dates = (stops: Stop[]) => stops.map((s) => [s.from.slice(0, 10), s.to.slice(0, 10)]);

    it("is not a stop and does not stretch the airport's dates over the days the car is held", () => {
      const stops = stopsOf(trip([out, rental, napa, back]), places);
      expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Vine Inn", "San Francisco", "Minneapolis"]);
      expect(dates(stops)).toEqual([["2025-12-05", "2025-12-05"], ["2025-12-05", "2025-12-05"], ["2025-12-05", "2025-12-11"], ["2025-12-11", "2025-12-11"], ["2025-12-11", "2025-12-11"]]);
    });

    it("gives the same stops when the hotel is booked to start before the car", () => {
      const early = { ...napa, start_local: "2025-12-05T09:00" };
      const stops = stopsOf(trip([out, rental, early, back]), places);
      expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Vine Inn", "San Francisco", "Minneapolis"]);
      expect(dates(stops)[3]).toEqual(["2025-12-11", "2025-12-11"]);
    });

    it("still makes a stop of a car picked up somewhere the trip has no other booking, on a trip without flights", () => {
      const depot = segment({ id: 6, kind: "car", origin: "Napa", destination: "Napa", start_local: "2025-12-12T09:00", start_zone: la, end_local: "2025-12-12T18:00", end_zone: la });
      const stops = stopsOf(trip([stay, depot]), places);
      expect(names(stops)).toEqual(["Bayview Inn", "Napa"]);
      expect(stops.map((s) => s.kind)).toEqual(["stay", "place"]);
    });

    it("never makes a stop of a car on a trip with a flight, even where nothing else is booked", () => {
      const depot = segment({ id: 6, kind: "car", origin: "Napa", destination: "Napa", start_local: "2025-12-12T09:00", start_zone: la, end_local: "2025-12-12T18:00", end_zone: la });
      expect(names(stopsOf(trip([out, depot]), places))).toEqual(["Minneapolis", "San Francisco"]);
      expect(names(stopsOf(trip([out, stay, depot, back]), places))).toEqual(["Minneapolis", "San Francisco", "Bayview Inn", "San Francisco", "Minneapolis"]);
    });

    it("keeps the car as the drive between the stops of a trip with a flight", () => {
      const depot = segment({ id: 6, kind: "car", origin: "Napa", destination: "Napa", start_local: "2025-12-06T09:00", start_zone: la, end_local: "2025-12-06T18:00", end_zone: la });
      const stops = stopsOf(trip([out, depot, napa, back]), places);
      expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Vine Inn", "San Francisco", "Minneapolis"]);
      expect(legsOf(stops, routeProjection(stops, 960, 520)).map((l) => l.vehicle)).toEqual(["plane", "car", "car", "plane"]);
    });

    it("counts only a flight that is not cancelled: a trip whose flights are all cancelled keeps its car stop", () => {
      const depot = segment({ id: 6, kind: "car", origin: "Napa", destination: "Napa", start_local: "2025-12-12T09:00", start_zone: la, end_local: "2025-12-12T18:00", end_zone: la });
      const called = { ...out, status: "cancelled" as const };
      expect(names(stopsOf(trip([called, stay, depot]), places))).toEqual(["Bayview Inn", "Napa"]);
    });
  });

  it("leaves out cancelled bookings and parking", () => {
    const cancelled = segment({ id: 4, kind: "hotel", status: "cancelled", origin: "Vine Inn", destination: "Napa", start_local: "2025-12-06T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-07T11:00", end_zone: "America/Los_Angeles" });
    const lot = segment({ id: 5, kind: "parking", origin: "Napa Lot", destination: "Napa", start_local: "2025-12-04T15:00", start_zone: "America/Chicago", end_local: "2025-12-05T07:00", end_zone: "America/Chicago" });
    expect(names(stopsOf(trip([out, cancelled, lot]), places))).toEqual(["Minneapolis", "San Francisco"]);
  });

  it("treats a stay in a nearby city as a separate stop and a train as other travel", () => {
    const napa = segment({ id: 4, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-06T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-08T11:00", end_zone: "America/Los_Angeles" });
    const stops = stopsOf(trip([out, napa]), places);
    expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Vine Inn"]);
    expect(stops[2].via).toBeNull();
    const ride = segment({ id: 5, kind: "train", origin: "Napa", destination: "San Francisco", start_local: "2025-12-08T12:00", start_zone: "America/Los_Angeles", end_local: "2025-12-08T14:00", end_zone: "America/Los_Angeles" });
    const all = stopsOf(trip([out, napa, ride]), places);
    expect(names(all)).toEqual(["Minneapolis", "San Francisco", "Vine Inn", "San Francisco"]);
    expect(all[3].via).toBe("train");
  });

  it("places a stay in a town with no airport at its stored point", () => {
    const town = segment({ id: 4, kind: "hotel", origin: "Mill Inn", destination: "Longmont", start_local: "2025-12-06T15:00", start_zone: "America/Denver", end_local: "2025-12-08T11:00", end_zone: "America/Denver" });
    expect(names(stopsOf(trip([out, town]), places))).toEqual(["Minneapolis", "San Francisco"]);
    const stops = stopsOf(trip([out, town]), { ...places, stays: [{ segment_id: 4, latitude: 40.1672, longitude: -105.1019, precision: "city" }] });
    expect(names(stops)).toEqual(["Minneapolis", "San Francisco", "Mill Inn"]);
    expect([stops[2].latitude, stops[2].longitude]).toEqual([40.1672, -105.1019]);
  });

  it("keeps two stays in one city as two stops when their stored points are far apart, and as one when they are near", () => {
    const first = segment({ id: 4, kind: "hotel", origin: "North Inn", destination: "Boulder", start_local: "2025-12-06T15:00", start_zone: "America/Denver", end_local: "2025-12-07T11:00", end_zone: "America/Denver" });
    const second = segment({ id: 5, kind: "hotel", origin: "South Inn", destination: "Boulder", start_local: "2025-12-07T15:00", start_zone: "America/Denver", end_local: "2025-12-08T11:00", end_zone: "America/Denver" });
    const far = { ...places, stays: [{ segment_id: 4, latitude: 40.0251, longitude: -105.3487, precision: "zip" as const }, { segment_id: 5, latitude: 39.5, longitude: -104.9, precision: "zip" as const }] };
    expect(names(stopsOf(trip([first, second]), far))).toEqual(["North Inn", "South Inn"]);
    const near = { ...places, stays: [{ segment_id: 4, latitude: 40.0251, longitude: -105.3487, precision: "zip" as const }, { segment_id: 5, latitude: 40.0402, longitude: -105.2514, precision: "zip" as const }] };
    expect(names(stopsOf(trip([first, second]), near))).toEqual(["North Inn"]);
  });

  it("uses a stored point before the city lookup, and the city lookup when there is none", () => {
    const napa = segment({ id: 4, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-06T15:00", start_zone: "America/Los_Angeles", end_local: "2025-12-08T11:00", end_zone: "America/Los_Angeles" });
    const withPoint = { ...places, stays: [{ segment_id: 4, latitude: 38.5, longitude: -122.5, precision: "zip" as const }] };
    expect(stopsOf(trip([out, napa]), withPoint).at(-1)?.latitude).toBe(38.5);
    expect(stopsOf(trip([out, napa]), places).at(-1)?.latitude).toBe(38.2975);
  });

  it("places a car, a train arrival and a cruise embarkation at their stored points, and a port of call by its city", () => {
    const la = "America/Los_Angeles";
    const car = segment({ id: 4, kind: "car", origin: "Depot One", destination: "Depot Two", start_local: "2025-12-06T09:00", start_zone: la, end_local: "2025-12-06T18:00", end_zone: la });
    const ride = segment({ id: 5, kind: "train", origin: "Napa", destination: "Sacramento", start_local: "2025-12-07T09:00", start_zone: la, end_local: "2025-12-07T11:00", end_zone: la });
    const cruise = segment({ id: 6, kind: "cruise", origin: "Pier 9", destination: "Pier 9", start_local: "2025-12-09T16:00", start_zone: la, end_local: "2025-12-13T07:00", end_zone: la,
      itinerary: [{ name: "Napa", zone: la, arrive_local: "2025-12-11T08:00", depart_local: "2025-12-11T17:00" }] });
    const stays = [
      { segment_id: 4, latitude: 36.6, longitude: -121.9, precision: "zip" as const },
      { segment_id: 5, latitude: 38.58, longitude: -121.49, precision: "city" as const },
      { segment_id: 6, latitude: 33.77, longitude: -118.19, precision: "city" as const },
    ];
    const stops = stopsOf(trip([car, ride, cruise]), { ...places, stays });
    expect(stops.map((s) => [s.latitude, s.longitude])).toEqual([[36.6, -121.9], [38.2975, -122.2869], [38.58, -121.49], [33.77, -118.19], [38.2975, -122.2869], [33.77, -118.19]]);
    expect(names(stops)).toEqual(["Depot Two", "Napa", "Sacramento", "Pier 9", "Napa", "Pier 9"]);
    expect(stops.map((s) => s.via)).toEqual([null, null, "train", null, "cruise", "cruise"]);
  });

  it("reads a cruise's ports in order", () => {
    const cruise = segment({ id: 4, kind: "cruise", origin: "San Francisco", destination: "San Francisco", start_local: "2025-12-06T16:00", start_zone: "America/Los_Angeles", end_local: "2025-12-13T07:00", end_zone: "America/Los_Angeles",
      itinerary: [{ name: "Napa", zone: "America/Los_Angeles", arrive_local: "2025-12-08T08:00", depart_local: "2025-12-08T17:00" }, { name: "Nowhere", zone: "UTC", arrive_local: "2025-12-09T08:00", depart_local: null }] });
    const stops = stopsOf(trip([cruise]), places);
    expect(names(stops)).toEqual(["San Francisco", "Napa", "San Francisco"]);
    expect(stops[1].via).toBe("cruise");
  });

  describe("a cruise that returns to a port that is not a known city", () => {
    const la = "America/Los_Angeles";
    const cruise = segment({ id: 7, kind: "cruise", origin: "Pier 9", destination: "Pier 9", start_local: "2025-12-09T16:00", start_zone: la, end_local: "2025-12-13T07:00", end_zone: la,
      itinerary: [{ name: "Napa", zone: la, arrive_local: "2025-12-11T08:00", depart_local: "2025-12-11T17:00" }] });
    const withPier = { ...places, stays: [{ segment_id: 7, latitude: 33.77, longitude: -118.19, precision: "city" as const }] };

    it("ends at the return port, reached by cruise, after the last port of call", () => {
      const stops = stopsOf(trip([cruise]), withPier);
      expect(names(stops)).toEqual(["Pier 9", "Napa", "Pier 9"]);
      expect(stops.map((s) => s.via)).toEqual([null, "cruise", "cruise"]);
      expect(stops[2].latitude).toBe(33.77);
    });

    it("gives the leg back to the port a boat and the leg on to a hotel a car", () => {
      const inn = segment({ id: 8, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-13T15:00", start_zone: la, end_local: "2025-12-14T11:00", end_zone: la });
      const set = stopsOf(trip([cruise, inn]), withPier);
      expect(names(set)).toEqual(["Pier 9", "Napa", "Pier 9", "Vine Inn"]);
      expect(legsOf(set, routeProjection(set, 960, 520)).map((l) => l.vehicle)).toEqual(["boat", "boat", "car"]);
    });

    it("does not use the embarkation point for a different disembarkation port", () => {
      const oneWay = { ...cruise, destination: "Pier 12" };
      expect(names(stopsOf(trip([oneWay]), withPier))).toEqual(["Pier 9", "Napa"]);
    });

    it("still reads a return to a known city as before", () => {
      const home = { ...cruise, origin: "Pier 9", destination: "Napa" };
      const stops = stopsOf(trip([home]), withPier);
      expect(names(stops)).toEqual(["Pier 9", "Napa"]);
      expect(stops.at(-1)?.latitude).toBe(38.2975);
    });
  });
});

describe("the text of a stop", () => {
  const stops = stopsOf(trip([out, stay, back]), places);

  it("names the city and the dates there, in the place's own days", () => {
    expect(stopLine(stops[0], 2025)).toBe("Minneapolis (MSP), Dec 5");
    expect(stopLine(stops[2], 2025)).toMatch(/^Stay: Bayview Inn, San Francisco, Dec 5\s*[–-]\s*11$/);
    expect(stopLine(stops[4], 2025)).toBe("Minneapolis (MSP), Dec 11");
  });

  it("adds the year only when it is not the current one", () => {
    expect(stopDates(stops[0], 2026)).toBe("Dec 5, 2025");
    expect(stopDates({ ...stops[0], from: "bad", to: "bad" }, 2025)).toBe("");
  });
});

describe("whether a trip can be replayed", () => {
  const past = trip([out, stay, back]);

  it("needs the trip to have ended and a located stop", () => {
    expect(past.end_date).toBe("2025-12-11");
    expect(canReplay(past, "2026-01-01", places)).toBe(true);
    expect(canReplay(past, "2025-12-11", places)).toBe(false);
    expect(canReplay(past, "2025-12-01", places)).toBe(false);
    expect(canReplay(past, "2026-01-01", null)).toBe(false);
    expect(canReplay(trip([stay]), "2026-01-01", places)).toBe(true);
    expect(canReplay(trip([stay]), "2025-12-05", places)).toBe(false);
    expect(canReplay(trip([out]), "2026-01-01", { home: null, airports: [places.airports[0]], cities: [], stays: [] })).toBe(true);
    expect(canReplay(trip([out]), "2026-01-01", { home: null, airports: [], cities: [], stays: [] })).toBe(false);
  });

  it("counts the most stops a trip could have before asking for coordinates", () => {
    expect(maxStops(trip([stay]))).toBe(1);
    expect(maxStops(trip([out, stay]))).toBe(3);
    expect(maxStops(trip([segment({ id: 9, kind: "parking" })]))).toBe(0);
    expect(worthLocating(trip([stay]), "2027-01-01")).toBe(false);
    expect(worthLocating(trip([out]), "2027-01-01")).toBe(true);
    expect(worthLocating(trip([out]), "2025-12-05")).toBe(false);
  });

  it("does not replay a single stay that is cancelled or cannot be placed", () => {
    expect(canReplay(trip([{ ...stay, status: "cancelled" }]), "2026-01-01", places)).toBe(false);
    expect(canReplay(trip([stay]), "2026-01-01", { home: null, airports: [], cities: [], stays: [] })).toBe(false);
  });

  it("maps a trip that has ended and holds a single stay, which replays as a zoom onto it", () => {
    expect(worthMapping(trip([stay]), "2027-01-01")).toBe(true);
    expect(worthMapping(trip([stay]), "2025-12-05")).toBe(false);
    expect(worthMapping(trip([{ ...stay, status: "cancelled" }]), "2027-01-01")).toBe(false);
    expect(worthMapping(trip([segment({ id: 9, kind: "parking" })]), "2027-01-01")).toBe(false);
    expect(worthMapping(trip([out]), "2027-01-01")).toBe(true);
    expect(worthLocating(trip([stay]), "2027-01-01")).toBe(false);
  });
});

describe("the camera and the timeline", () => {
  const stops = stopsOf(trip([out, stay, back]), places);
  const far: Stop[] = [{ ...stops[0], name: "Auckland", latitude: -37, longitude: 174.8 }, { ...stops[1], latitude: 37.6, longitude: -122.4 }];

  it("fits every stop inside the map", () => {
    for (const set of [stops, far]) {
      const projection = routeProjection(set, 960, 520);
      for (const p of positions(set, projection)) {
        expect(p.x).toBeGreaterThanOrEqual(0);
        expect(p.x).toBeLessThanOrEqual(960);
        expect(p.y).toBeGreaterThanOrEqual(0);
        expect(p.y).toBeLessThanOrEqual(520);
      }
    }
  });

  it("does not zoom in past a regional view for stops close together", () => {
    const near: Stop[] = [{ ...stops[1], name: "A", latitude: 37.7, longitude: -122.4 }, { ...stops[1], name: "B", latitude: 37.74, longitude: -122.38 }];
    const [a, b] = positions(near, routeProjection(near, 960, 520));
    expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeLessThan(200);
  });

  it("draws one arc between each pair of stops, flights apart from other travel", () => {
    const napa = { ...stops[1], name: "Napa", latitude: 38.3, longitude: -122.3, via: null };
    const set = [...stops.slice(0, 2), napa];
    const legs = legsOf(set, routeProjection(set, 960, 520));
    expect(legs.map((l) => l.flight)).toEqual([true, false]);
    expect(legs.every((l) => l.d.startsWith("M"))).toBe(true);
  });

  it("draws the return flight as its own arc, bowed away from the way out, with a stay marker beside the airport", () => {
    const set = stopsOf(trip([out, stay, back]), places);
    const projection = routeProjection(set, 960, 520);
    const legs = legsOf(set, projection);
    expect(legs).toHaveLength(4);
    expect(legs.map((l) => l.flight)).toEqual([true, false, false, true]);
    const there = legs[0], home = legs[3];
    expect(home.d).not.toBe(there.d);
    const axis = (c: { x: number; y: number }) => Math.sign((there.to.x - there.from.x) * (c.y - there.from.y) - (there.to.y - there.from.y) * (c.x - there.from.x));
    expect(axis(there.control)).toBe(-axis(home.control));
    const spots = positions(set, projection);
    expect(spots[2]).toEqual(spots[1]);
    const [, beside] = markerNudges(set, spots, 1).slice(1, 3);
    expect(Math.hypot(beside.x, beside.y)).toBeGreaterThan(5);
  });

  it("moves a plane along a flight arc, pointing the way it flies", () => {
    const set = stopsOf(trip([out, back]), places);
    const [there, home] = legsOf(set, routeProjection(set, 960, 520));
    const start = planeAt(there, 0), end = planeAt(there, 1), mid = planeAt(there, 0.5);
    expect([start.x, start.y]).toEqual([there.from.x, there.from.y]);
    expect(end.x).toBeCloseTo(there.to.x);
    expect(end.y).toBeCloseTo(there.to.y);
    expect(mid.x).toBeCloseTo((there.from.x + 2 * there.control.x + there.to.x) / 4);
    const heading = (a: number) => Math.cos((a * Math.PI) / 180);
    expect(Math.sign(heading(planeAt(there, 0.5).angle))).toBe(Math.sign(there.to.x - there.from.x));
    expect(Math.sign(heading(planeAt(home, 0.5).angle))).toBe(Math.sign(home.to.x - home.from.x));
    expect(Math.sign(heading(planeAt(there, 0.5).angle))).not.toBe(Math.sign(heading(planeAt(home, 0.5).angle)));
  });

  it("lights a stop's label as the path reaches it, holds it, then lets every one go, the last included", () => {
    expect([0, 0.05, 0.3, 0.6].map((p) => labelLit(0, 3, p, false))).toEqual([true, true, false, false]);
    expect([0.2, 0.5, 0.6, 0.9].map((p) => labelLit(1, 3, p, false))).toEqual([false, true, true, false]);
    expect(labelLit(1, 3, 0.9, false)).toBe(false);
    expect(labelLit(1, 3, 0.9, true)).toBe(true);
    expect([0.5, 1].map((p) => labelLit(2, 3, p, false))).toEqual([false, false]);
    expect(labelLit(2, 3, 1, true)).toBe(false);
  });

  it("spreads the legs evenly over the playback", () => {
    expect([0, 0.25, 0.5, 0.75, 1].map((p) => legProgress(0, 3, p))).toEqual([0, 0.5, 1, 1, 1]);
    expect([0, 0.25, 0.5, 0.75, 1].map((p) => legProgress(1, 3, p))).toEqual([0, 0, 0, 0.5, 1]);
    expect([0, 0.49, 0.5, 1].map((p) => reached(1, 3, p))).toEqual([false, false, true, true]);
    expect(reached(0, 3, 0)).toBe(true);
    expect([0, 0.49, 0.5, 0.99, 1].map((p) => activeStop(3, p))).toEqual([0, 0, 1, 1, 2]);
  });

  it("holds together at one stop, with no legs and nothing to divide by", () => {
    const one = stopsOf(trip([stay]), places);
    expect(one).toHaveLength(1);
    expect(legsOf(one, routeProjection(one, 960, 520))).toEqual([]);
    expect([0, 0.5, 1].map((p) => activeStop(1, p))).toEqual([0, 0, 0]);
    expect([0, 0.5, 1].map((p) => reached(0, 1, p))).toEqual([true, true, true]);
    expect([0, 0.5, 1].map((p) => labelLit(0, 1, p, false))).toEqual([false, false, false]);
    expect([0, 0.5, 1].map((p) => legProgress(0, 1, p))).toEqual([0, 0, 0]);
    expect(replayMs(1)).toBe(SINGLE_STOP_MS);
    expect(replayMs(1)).toBeLessThan(replayMs(2));
  });

  it("plays for between six seconds and a minute, two seconds a stop", () => {
    expect([2, 3, 4, 6, 9, 12, 20, 30, 40].map(replayMs)).toEqual([6000, 6000, 8000, 12000, 24000, 36000, 68000, 108000, 120000]);
  });

  it("gives a 25-stop trip's labels their full hold, one at a time", () => {
    const stops = 25;
    const lit = (p: number) => Array.from({ length: stops - 1 }, (_, i) => labelLit(i, stops, p, false));
    for (let i = 0; i < stops - 1; i++) {
      expect(labelLit(i, stops, (i + 0.01) / (stops - 1), false)).toBe(true);
      expect(labelLit(i, stops, (i + 0.45) / (stops - 1), false)).toBe(true);
      expect(labelLit(i, stops, (i + 0.5) / (stops - 1), false)).toBe(false);
    }
    for (let step = 0; step < 1000; step++) expect(lit(step / 1000).filter(Boolean).length).toBeLessThanOrEqual(1);
  });
});

describe("the local legs and the camera", () => {
  const la = "America/Los_Angeles";
  const hotelNear = segment({ id: 4, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-06T15:00", start_zone: la, end_local: "2025-12-08T11:00", end_zone: la });
  const cruise = segment({ id: 5, kind: "cruise", origin: "San Francisco", destination: "San Francisco", start_local: "2025-12-09T16:00", start_zone: la, end_local: "2025-12-13T07:00", end_zone: la,
    itinerary: [{ name: "Napa", zone: la, arrive_local: "2025-12-11T08:00", depart_local: "2025-12-11T17:00" }] });

  it("gives a car to a leg on the ground, a boat to a cruise leg and a plane to a flight", () => {
    const set = stopsOf(trip([out, hotelNear, cruise]), places);
    const legs = legsOf(set, routeProjection(set, 960, 520));
    expect(legs.map((l) => l.vehicle)).toEqual(["plane", "car", "car", "boat", "boat"]);
    expect(legs.every((l) => l.d.startsWith("M"))).toBe(true);
  });

  it("draws a drive as a straight line, and keeps a bow for a train and a cruise", () => {
    const at = (name: string, longitude: number, via: Stop["via"]): Stop => ({ name, city: name, code: null, kind: "place", latitude: 38, longitude, from: "2025-12-05", to: "2025-12-05", via });
    const set = [at("A", -122, null), at("B", -121, null), at("C", -120, "train"), at("D", -119, "cruise")];
    const legs = legsOf(set, routeProjection(set, 960, 520));
    const bow = (l: (typeof legs)[number]) => Math.hypot(l.control.x - (l.from.x + l.to.x) / 2, l.control.y - (l.from.y + l.to.y) / 2);
    expect(legs.map((l) => l.vehicle)).toEqual(["car", "car", "boat"]);
    expect(bow(legs[0])).toBe(0);
    expect(bow(legs[1])).toBeGreaterThan(1);
    expect(bow(legs[2])).toBeGreaterThan(1);
    expect(legs[0].road).toBeNull();
  });

  it("finds the local run after each flight, up to the next flight", () => {
    const set = stopsOf(trip([out, stay, back]), places);
    expect(localRuns(set)).toEqual([{ from: 1, to: 3 }]);
    expect(localRuns(stopsOf(trip([out, back]), places))).toEqual([]);
  });

  it("zooms in after a flight lands, holds, and is back at the whole map before the next flight and at both ends", () => {
    const set = stopsOf(trip([out, hotelNear, back]), places);
    const projection = routeProjection(set, 960, 520);
    const spots = positions(set, projection);
    const at = (p: number) => cameraAt(set, spots, 960, 520, p);
    const whole = { x: 0, y: 0, w: 960, h: 520 };
    expect(at(0)).toEqual(whole);
    expect(at(1)).toEqual(whole);
    const units = set.length - 1;
    const held = at((1 + 0.5) / units);
    expect(held.w).toBeLessThan(960 * 0.5);
    expect(held.h / held.w).toBeCloseTo(520 / 960);
    expect(at(1 / units + 0.01).w).toBeGreaterThan(held.w);
    expect(at((units - 1) / units).w).toBeCloseTo(960);
    expect(held.x).toBeGreaterThanOrEqual(0);
    expect(held.x + held.w).toBeLessThanOrEqual(960);
  });
});

describe("the camera at a single stop", () => {
  const one = stopsOf(trip([stay]), places);
  const projection = routeProjection(one, 960, 520);
  const spots = positions(one, projection);
  const at = (p: number) => cameraAt(one, spots, 960, 520, p);

  it("starts on the whole map and zooms in onto the stay, keeping the map's shape and staying inside it", () => {
    expect(at(0)).toEqual({ x: 0, y: 0, w: 960, h: 520 });
    const end = at(1);
    expect(end.w).toBeCloseTo(960 * MIN_ZOOM_SHARE);
    expect(end.h / end.w).toBeCloseTo(520 / 960);
    expect(end.x).toBeLessThanOrEqual(spots[0].x);
    expect(end.x + end.w).toBeGreaterThanOrEqual(spots[0].x);
    expect(end.y).toBeLessThanOrEqual(spots[0].y);
    expect(end.y + end.h).toBeGreaterThanOrEqual(spots[0].y);
    expect(end.x).toBeGreaterThanOrEqual(0);
    expect(end.x + end.w).toBeLessThanOrEqual(960);
    expect(at(0.5).w).toBeGreaterThan(end.w);
    expect(at(0.5).w).toBeLessThan(960);
  });
});

describe("a past trip made of countries", () => {
  const visit = (id: number, destination: string, first: string, last: string) =>
    segment({ id, kind: "visit", origin: null, destination, start_local: `${first}T00:00`, start_zone: "America/Guayaquil", end_local: `${last}T00:00`, end_zone: "America/Guayaquil" });
  const located: TripPlaces = {
    ...places,
    stays: [
      { segment_id: 11, latitude: -1.4, longitude: -78.5, precision: "city" },
      { segment_id: 12, latitude: -9.2, longitude: -75.0, precision: "city" },
      { segment_id: 13, latitude: -1.4, longitude: -78.5, precision: "city" },
    ],
  };
  const ecuador = visit(11, "EC", "2005-03-01", "2005-03-10");
  const peru = visit(12, "PE", "2005-03-11", "2005-03-20");
  const again = visit(13, "EC", "2005-03-21", "2005-03-25");

  it("has one stop per country in date order, and one that comes back is marked as back", () => {
    const stops = stopsOf(trip([again, peru, ecuador]), located);
    expect(names(stops)).toEqual(["Ecuador", "Peru", "Ecuador"]);
    expect(stops.map((s) => [s.from.slice(0, 10), s.to.slice(0, 10)])).toEqual([["2005-03-01", "2005-03-10"], ["2005-03-11", "2005-03-20"], ["2005-03-21", "2005-03-25"]]);
  });

  it("is offered at two or more located countries and not at one", () => {
    const past = trip([ecuador, peru], { end_date: "2005-03-20" });
    expect(maxStops(past)).toBe(2);
    expect(worthLocating(past, "2026-01-01")).toBe(true);
    expect(canReplay(past, "2026-01-01", located)).toBe(true);
    expect(canReplay(past, "2026-01-01", { ...located, stays: [located.stays[0]] })).toBe(true);
    expect(canReplay(past, "2026-01-01", { ...located, stays: [] })).toBe(false);
    const single = trip([ecuador], { end_date: "2005-03-10" });
    expect(maxStops(single)).toBe(1);
    expect(worthLocating(single, "2026-01-01")).toBe(false);
    expect(canReplay(single, "2026-01-01", located)).toBe(false);
  });

  it("leaves out a cancelled country, and leaves a visit out of a trip that has other bookings", () => {
    expect(names(stopsOf(trip([ecuador, { ...peru, status: "cancelled" }]), located))).toEqual(["Ecuador"]);
    expect(names(stopsOf(trip([out, stay, ecuador]), located))).toEqual(["Minneapolis", "San Francisco", "Bayview Inn"]);
    expect(maxStops(trip([out, ecuador]))).toBe(2);
  });
});

type SharedCase = { name: string; trip: Trip; places: TripPlaces; today: string; stops: [string, string, string | null, number, number][]; drives: number[][]; max_stops: number; worth_locating: boolean; names: boolean };

const shared: SharedCase[] = JSON.parse(readFileSync(new URL("../../../tests/fixtures/route_stops.json", import.meta.url), "utf8"));

describe("the stops and drives the server warms (tests/fixtures/route_stops.json, the same cases tests/test_route_warming.py asserts)", () => {
  it("has cases", () => {
    expect(shared.length).toBeGreaterThan(10);
  });

  for (const c of shared) {
    it(c.name, () => {
      const stops = stopsOf(c.trip, c.places);
      expect(stops.map((s) => [s.kind, c.names ? s.name : null, s.via, s.latitude, s.longitude])).toEqual(c.stops.map(([kind, name, ...rest]) => [kind, c.names ? name : null, ...rest]));
      const drives = stops.flatMap((s, i) => (i > 0 && isDrive(stops[i - 1], s) ? [[stops[i - 1].latitude, stops[i - 1].longitude, s.latitude, s.longitude]] : []));
      expect(drives).toEqual(c.drives);
      expect(maxStops(c.trip)).toBe(c.max_stops);
      expect(worthLocating(c.trip, c.today)).toBe(c.worth_locating);
    });
  }
});

describe("a stay near its arrival airport on a long route", () => {
  const stopAt = (name: string, kind: Stop["kind"], latitude: number, longitude: number, via: Stop["via"]): Stop =>
    ({ name, city: name, code: kind === "airport" ? name.slice(0, 3).toUpperCase() : null, kind, latitude, longitude, from: "2025-12-05T08:00", to: "2025-12-05T10:00", via });
  const set = [stopAt("Seattle", "airport", 47.45, -122.31, null), stopAt("Denver", "airport", 39.86, -104.67, "flight"), stopAt("Boulder Inn", "stay", 40.02, -105.27, null)];
  const projection = routeProjection(set, 960, 520);
  const kmBetween = (a: { x: number; y: number }, b: { latitude: number; longitude: number }) => {
    const [lon, lat] = projection.invert!([a.x, a.y])!;
    return geoDistance([lon, lat], [b.longitude, b.latitude]) * 6371;
  };

  it("keeps the stay about 20 km from the airport, so it is crowded in the whole-route view", () => {
    expect(geoDistance([-104.67, 39.86], [-105.27, 40.02]) * 6371).toBeGreaterThan(40);
    const near = [set[0], set[1], { ...set[2], latitude: 39.99, longitude: -104.85 }];
    expect(geoDistance([-104.67, 39.86], [-104.85, 39.99]) * 6371).toBeLessThan(25);
    const spots = positions(near, routeProjection(near, 960, 520));
    expect(Math.hypot(spots[2].x - spots[1].x, spots[2].y - spots[1].y)).toBeLessThan(14);
  });

  const near = [set[0], set[1], { ...set[2], latitude: 39.99, longitude: -104.85 }];
  const nearProjection = routeProjection(near, 960, 520);
  const nearKm = (a: { x: number; y: number }) => {
    const [lon, lat] = nearProjection.invert!([a.x, a.y])!;
    return geoDistance([lon, lat], [near[2].longitude, near[2].latitude]) * 6371;
  };

  it("hands the stay's own place to the legs and the camera", () => {
    const spots = positions(near, nearProjection);
    expect(nearKm(spots[2])).toBeLessThan(1);
    const legs = legsOf(near, nearProjection);
    expect(legs[1].to).toEqual(spots[2]);
    expect(nearKm(legs[1].to)).toBeLessThan(1);
    const held = cameraAt(near, spots, 960, 520, 0.75, legs);
    expect(spots[2].x).toBeGreaterThanOrEqual(held.x);
    expect(spots[2].x).toBeLessThanOrEqual(held.x + held.w);
    expect(spots[2].y).toBeGreaterThanOrEqual(held.y);
    expect(spots[2].y).toBeLessThanOrEqual(held.y + held.h);
  });

  it("never draws the marker more than NUDGE_PX screen pixels from its place at any zoom, and not at all once zoomed in", () => {
    const spots = positions(near, nearProjection);
    for (const zoom of [1, 1.5, 2, 3, 4, 8, 16, 64]) {
      for (const n of markerNudges(near, spots, zoom)) expect(Math.hypot(n.x, n.y)).toBeLessThanOrEqual(NUDGE_PX + 1e-9);
    }
    expect(Math.hypot(markerNudges(near, spots, 1)[2].x, markerNudges(near, spots, 1)[2].y)).toBeCloseTo(NUDGE_PX);
    expect(markerNudges(near, spots, 4)[2]).toEqual({ x: 0, y: 0 });
    expect(kmBetween(spots[2], near[2])).toBeLessThan(1);
  });
});

describe("the stops of a trip that isn't over, to check it by", () => {
  beforeEach(() => { vi.useFakeTimers({ now: Date.parse("2025-11-20T12:00:00Z"), toFake: ["Date"] }); });
  afterEach(() => { vi.useRealTimers(); });

  const ny = "America/New_York", la = "America/Los_Angeles", chicago = "America/Chicago";
  const across: TripPlaces = {
    ...places,
    airports: [
      ...places.airports,
      { code: "JFK", city: "New York", latitude: 40.6413, longitude: -73.7781 },
      { code: "LAX", city: "Los Angeles", latitude: 33.9416, longitude: -118.4085 },
      { code: "SEA", city: "Seattle", latitude: 47.4502, longitude: -122.3088 },
    ],
  };
  const read = (preview: Preview) => preview.stops.map((s) => [previewTitle(s), ...s.moments.map((m) => `${m.word} ${momentText(m)}`)]);
  const flight = (id: number, origin: string, start: string, startZone: string, destination: string, end: string, endZone: string, extra = {}) =>
    segment({ id, origin, destination, start_local: start, start_zone: startZone, end_local: end, end_zone: endZone, details: { flight_number: `ZZ ${id}` }, ...extra });

  it("gives an arrival and a departure of their own at every stop, each at that place's clock", () => {
    expect(read(previewOf(trip([back, stay, out]), places))).toEqual([
      ["Minneapolis (MSP)", "Departs Fri, Dec 5, 8:00 AM"],
      ["San Francisco (SFO)", "Arrives Fri, Dec 5, 10:30 AM"],
      ["Bayview Inn, San Francisco", "Check-in Fri, Dec 5, 3:00 PM", "Check-out Thu, Dec 11, 11:00 AM"],
      ["San Francisco (SFO)", "Departs Thu, Dec 11, 1:00 PM"],
      ["Minneapolis (MSP)", "Arrives Thu, Dec 11, 6:50 PM"],
    ]);
  });

  it("keeps an arrival after the next departure from the same airport as it is, where the replay's dates would swap them", () => {
    const first = flight(1, "JFK", "2025-12-05T09:00", ny, "LAX", "2025-12-05T15:00", la);
    const next = flight(2, "LAX", "2025-12-05T13:00", la, "SEA", "2025-12-05T15:55", la);
    const [, la1, ...rest] = read(previewOf(trip([first, next]), across));
    expect(la1).toEqual(["Los Angeles (LAX)", "Arrives Fri, Dec 5, 3:00 PM", "Departs Fri, Dec 5, 1:00 PM"]);
    expect(rest).toHaveLength(1);
    const replayed = stopsOf(trip([first, next]), across)[1];
    expect([replayed.from, replayed.to]).toEqual(["2025-12-05T13:00", "2025-12-05T15:00"]);
  });

  it("shows a same-day overlap across time zones at each place's own clock", () => {
    const first = flight(1, "JFK", "2025-12-05T09:00", ny, "LAX", "2025-12-05T12:10", la);
    const next = flight(2, "LAX", "2025-12-05T11:20", la, "MSP", "2025-12-05T16:45", chicago);
    expect(read(previewOf(trip([next, first]), across))).toEqual([
      ["New York (JFK)", "Departs Fri, Dec 5, 9:00 AM"],
      ["Los Angeles (LAX)", "Arrives Fri, Dec 5, 12:10 PM", "Departs Fri, Dec 5, 11:20 AM"],
      ["Minneapolis (MSP)", "Arrives Fri, Dec 5, 4:45 PM"],
    ]);
  });

  it("puts a flight that leaves before the one that brings you first, so the order shows it", () => {
    const first = flight(1, "JFK", "2025-12-05T09:00", ny, "LAX", "2025-12-05T12:10", la);
    const early = flight(2, "LAX", "2025-12-05T05:30", la, "MSP", "2025-12-05T11:00", chicago);
    expect(read(previewOf(trip([first, early]), across)).map(([name]) => name)).toEqual(["Los Angeles (LAX)", "Minneapolis (MSP)", "New York (JFK)", "Los Angeles (LAX)"]);
  });

  it("keeps two stays in one city apart, where the replay joins them", () => {
    const second = { ...stay, id: 4, origin: "Hillside Inn", start_local: "2025-12-11T15:00", end_local: "2025-12-12T11:00" };
    expect(names(stopsOf(trip([stay, second]), places))).toHaveLength(1);
    expect(read(previewOf(trip([stay, second]), places))).toEqual([
      ["Bayview Inn, San Francisco", "Check-in Fri, Dec 5, 3:00 PM", "Check-out Thu, Dec 11, 11:00 AM"],
      ["Hillside Inn, San Francisco", "Check-in Thu, Dec 11, 3:00 PM", "Check-out Fri, Dec 12, 11:00 AM"],
    ]);
  });

  it("shows a flight that two people booked once, and both times when the bookings disagree", () => {
    const hers = flight(1, "MSP", "2025-12-05T08:00", chicago, "SFO", "2025-12-05T10:30", la);
    const his = { ...hers, id: 2, confirmation: "PL9K4T" };
    expect(read(previewOf(trip([hers, his]), places))).toEqual([["Minneapolis (MSP)", "Departs Fri, Dec 5, 8:00 AM"], ["San Francisco (SFO)", "Arrives Fri, Dec 5, 10:30 AM"]]);
    const later = { ...his, end_local: "2025-12-05T10:50" };
    expect(read(previewOf(trip([hers, later]), places))).toEqual([["Minneapolis (MSP)", "Departs Fri, Dec 5, 8:00 AM"], ["San Francisco (SFO)", "Arrives Fri, Dec 5, 10:30 AM", "Arrives Fri, Dec 5, 10:50 AM"]]);
  });

  it("gives only the day where the time isn't known", () => {
    const guess = { ...out, details: { ...out.details, time_unknown: "yes" } };
    expect(read(previewOf(trip([guess]), places))).toEqual([["Minneapolis (MSP)", "Departs Fri, Dec 5"], ["San Francisco (SFO)", "Arrives Fri, Dec 5"]]);
  });

  it("gives a cruise's ports their arrival and departure, or the one that is known", () => {
    const cruise = segment({ id: 4, kind: "cruise", origin: "San Francisco", destination: "San Francisco", start_local: "2025-12-06T16:00", start_zone: la, end_local: "2025-12-13T07:00", end_zone: la,
      itinerary: [{ name: "Napa", zone: la, arrive_local: "2025-12-08T08:00", depart_local: "2025-12-08T17:00" }, { name: "Nowhere", zone: "UTC", arrive_local: "2025-12-09T08:00", depart_local: null }] });
    const preview = previewOf(trip([cruise]), places);
    expect(read(preview)).toEqual([
      ["San Francisco", "Embarks Sat, Dec 6, 4:00 PM"],
      ["Napa", "Arrives Mon, Dec 8, 8:00 AM", "Leaves Mon, Dec 8, 5:00 PM"],
      ["San Francisco", "Disembarks Sat, Dec 13, 7:00 AM"],
    ]);
    expect(preview.missing).toEqual(["Nowhere"]);
  });

  it("starts and ends a road trip at Home, with no time there", () => {
    const home = { city: "Oakland", latitude: 37.8044, longitude: -122.2712 };
    const inn = segment({ id: 4, kind: "hotel", origin: "Vine Inn", destination: "Napa, CA", start_local: "2025-12-05T16:00", start_zone: la, end_local: "2025-12-11T11:00", end_zone: la });
    expect(read(previewOf(trip([inn]), { ...places, home }))).toEqual([["Oakland"], ["Vine Inn, Napa", "Check-in Fri, Dec 5, 4:00 PM", "Check-out Thu, Dec 11, 11:00 AM"], ["Oakland"]]);
  });

  describe("what isn't on the map", () => {
    const nowhere = segment({ id: 4, kind: "hotel", origin: "Nowhere Inn", destination: "Nowhereville", start_local: "2025-12-06T15:00", start_zone: la, end_local: "2025-12-07T11:00", end_zone: la });
    const missing = (...segments: Parameters<typeof trip>[0]) => previewOf(trip(segments), places).missing;

    it("names a stay, a car and a train the map can't place", () => {
      const car = segment({ id: 5, kind: "car", provider: "Rent-a-Van", origin: "Depot One", destination: "Depot One", start_local: "2025-12-08T09:00", start_zone: la, end_local: "2025-12-08T18:00", end_zone: la });
      const ride = segment({ id: 6, kind: "train", origin: "Hither", destination: "Yon", start_local: "2025-12-09T09:00", start_zone: la, end_local: "2025-12-09T11:00", end_zone: la });
      expect(missing(stay, nowhere, car, ride)).toEqual(["Nowhere Inn", "Rent-a-Van · Depot One", "Hither to Yon"]);
    });

    it("names only the airport it can't place, and the whole flight when it can place neither", () => {
      expect(missing(out, flight(7, "SFO", "2025-12-12T08:00", la, "ZZZ", "2025-12-12T09:00", la))).toEqual(["ZZZ"]);
      expect(missing(out, flight(7, "YYY", "2025-12-12T08:00", la, "ZZZ", "2025-12-12T09:00", la))).toEqual(["YYY to ZZZ"]);
    });

    it("names a booking once, however many people have it", () => {
      expect(missing(out, flight(7, "YYY", "2025-12-12T08:00", la, "ZZZ", "2025-12-12T09:00", la), flight(8, "YYY", "2025-12-12T08:00", la, "ZZZ", "2025-12-12T09:00", la, { details: { flight_number: "ZZ 7" } }))).toEqual(["YYY to ZZZ"]);
    });

    it("doesn't name what the map leaves out on purpose", () => {
      const car = segment({ id: 5, kind: "car", origin: "Depot One", destination: "Depot One", start_local: "2025-12-05T12:00", start_zone: la, end_local: "2025-12-11T12:00", end_zone: la });
      const parking = segment({ id: 6, kind: "parking", origin: "Lot 9", destination: null, start_local: "2025-12-05T06:00", start_zone: chicago, end_local: "2025-12-11T20:00", end_zone: chicago });
      const visit = segment({ id: 7, kind: "visit", origin: null, destination: "CA", start_local: "2025-12-06T00:00", start_zone: la, end_local: "2025-12-07T00:00", end_zone: la });
      expect(missing(out, stay, back, car, parking, visit, { ...nowhere, status: "cancelled" })).toEqual([]);
    });

    it("has nothing to say about a car parked at a place the trip already visits", () => {
      const car = segment({ id: 5, kind: "car", origin: "San Francisco", destination: "San Francisco", start_local: "2025-12-05T16:00", start_zone: la, end_local: "2025-12-11T10:00", end_zone: la });
      expect(previewOf(trip([stay, car]), places)).toMatchObject({ missing: [], stops: [{ name: "Bayview Inn" }] });
    });
  });

  it("is for a trip under way or still to come, with two places or a stay to show", () => {
    const whole = trip([out, stay, back]);
    expect(["2025-11-01", "2025-12-05", "2025-12-08", "2025-12-11"].map((day) => worthPreviewing(whole, day))).toEqual([true, true, true, true]);
    expect(worthPreviewing(whole, "2025-12-12")).toBe(false);
    expect(["2025-12-11", "2025-12-12"].map((day) => worthMapping(whole, day))).toEqual([false, true]);
    expect(worthPreviewing(trip([]), "2025-11-01")).toBe(false);
    expect(worthPreviewing(trip([{ ...stay, status: "cancelled" }]), "2025-11-01")).toBe(false);
  });

  it("gives the replay the stops it always had, with nothing of the list's in them", () => {
    for (const stop of stopsOf(trip([out, stay, back]), places)) expect(stop).not.toHaveProperty("moments");
  });
});

describe("the numbers on the map", () => {
  it("writes neighbours as a range and the rest one by one", () => {
    expect(numberLabel([0])).toBe("1");
    expect(numberLabel([5, 0])).toBe("1, 6");
    expect(numberLabel([1, 2, 3, 4])).toBe("2–5");
    expect(numberLabel([0, 3, 4, 7])).toBe("1, 4–5, 8");
  });

  it("gives stops that are apart a number each, where they are", () => {
    const spots = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 0, y: 40 }];
    expect(numberMarks(spots, 1)).toEqual([{ label: "1", at: spots[0], stops: [0] }, { label: "2", at: spots[1], stops: [1] }, { label: "3", at: spots[2], stops: [2] }]);
  });

  it("puts stops whose numbers would cover each other under one mark between them, at the size it is drawn", () => {
    const spots = [{ x: 0, y: 0 }, { x: 40, y: 0 }, { x: 300, y: 0 }];
    expect(numberMarks(spots, 1).map((m) => m.label)).toEqual(["1", "2", "3"]);
    const small = numberMarks(spots, 0.5);
    expect(small.map((m) => m.label)).toEqual(["1–2", "3"]);
    expect(small[0].at).toEqual({ x: 20, y: 0 });
  });

  it("joins a stop that a joined, wider mark now covers, and leaves none covering another", () => {
    const marks = numberMarks([{ x: 0, y: 0 }, { x: 4, y: 0 }, { x: 34, y: 0 }, { x: 500, y: 0 }], 1);
    expect(marks.map((m) => m.label)).toEqual(["1–3", "4"]);
    expect(numberMarks([], 1)).toEqual([]);
  });
});
