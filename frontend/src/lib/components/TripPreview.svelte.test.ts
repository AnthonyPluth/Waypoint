// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("$lib/mapkit", async (original) => ({ ...(await original<typeof import("$lib/mapkit")>()), loadMapkit: vi.fn() }));

import { api } from "$lib/api";
import type { Segment, TripPlaces } from "$lib/api-types";
import { app } from "$lib/app.svelte";
import { loadMapkit } from "$lib/mapkit";
import { fake, fakeMaps } from "../../test/fake-mapkit";
import { segment, state, trip } from "../../test/fixtures";
import RouteReplay from "./RouteReplay.svelte";

const la = "America/Los_Angeles", chicago = "America/Chicago";
const places: TripPlaces = {
  home: null,
  airports: [
    { code: "MSP", city: "Minneapolis", latitude: 44.8848, longitude: -93.2223 },
    { code: "SFO", city: "San Francisco", latitude: 37.6213, longitude: -122.379 },
    { code: "SEA", city: "Seattle", latitude: 47.4502, longitude: -122.3088 },
  ],
  cities: [{ city: "napa", latitude: 38.2975, longitude: -122.2869 }],
  stays: [],
};
const there = segment({ id: 1, origin: "MSP", destination: "SFO", start_local: "2025-12-05T08:00", start_zone: chicago, end_local: "2025-12-05T15:00", end_zone: la });
const onward = segment({ id: 2, origin: "SFO", destination: "SEA", details: { flight_number: "AA 102" }, start_local: "2025-12-05T13:00", start_zone: la, end_local: "2025-12-05T15:10", end_zone: la });
const before = Date.parse("2025-11-20T12:00:00Z"), during = Date.parse("2025-12-05T18:00:00Z"), after = Date.parse("2026-01-15T12:00:00Z");
const LINE = "The map couldn’t load";
const section = () => screen.queryByRole("region", { name: "Trip map" });
const shown = () => screen.findByRole("region", { name: "Trip map" });
const items = () => within(screen.getByRole("list", { name: "Stops in order" })).getAllByRole("listitem")
  .map((li) => [li.querySelector("p")!.textContent, ...[...li.querySelectorAll("dt")].map((dt) => `${dt.textContent} ${dt.nextElementSibling!.textContent}`)]);
const numbers = () => [...fake.last().annotations].map((a) => a.factory().getAttribute("data-stops"));
const settle = () => new Promise((r) => setTimeout(r, 20));
const paths = () => vi.mocked(api).mock.calls.map(([path]) => path);
const show = (segments: Segment[], now: number, extra: Record<string, unknown> = {}) => render(RouteReplay, { trip: trip(segments), now, preview: true, ...extra });

let maps: ReturnType<typeof fakeMaps>;

beforeEach(() => {
  vi.useFakeTimers({ now: before, toFake: ["Date"] });
  fake.reset();
  maps = fakeMaps();
  vi.mocked(api).mockReset();
  vi.mocked(api).mockResolvedValue(places as never);
  vi.mocked(loadMapkit).mockReset();
  vi.mocked(loadMapkit).mockImplementation(async () => maps);
  app.state = state({ mapkit: true });
  app.offline = false;
});
afterEach(() => { cleanup(); app.state = null; app.offline = false; vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("the map of a trip that isn't over", () => {
  it.each([["still to come", before], ["under way", during]])("shows a still map and its stops in order for a trip %s, with nothing to play", async (_, now) => {
    show([there, onward], now);
    await shown();
    expect(screen.getByRole("heading", { name: "Trip map" })).toBeTruthy();
    expect(screen.getByRole("img", { name: "Map of the trip’s stops, numbered as in the list below" })).toBeTruthy();
    expect(numbers()).toEqual(["1", "2", "3"]);
    expect(items()).toEqual([
      ["Minneapolis (MSP)", "Departs Fri, Dec 5, 8:00 AM"],
      ["San Francisco (SFO)", "Arrives Fri, Dec 5, 3:00 PM", "Departs Fri, Dec 5, 1:00 PM"],
      ["Seattle (SEA)", "Arrives Fri, Dec 5, 3:10 PM"],
    ]);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
    expect(screen.queryByTestId("trip-map-missing")).toBeNull();
    expect(paths()).toEqual(["/api/trips/1/places"]);
  });

  it("says nothing about times that can't both be right: it only shows them", async () => {
    show([there, onward], before);
    await shown();
    expect(section()!.textContent).not.toMatch(/impossible|overlap|check|warning/i);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is not shown for a trip that is over, which keeps its replay", async () => {
    show([there, onward], after);
    await settle();
    expect(section()).toBeNull();
    expect(paths()).toEqual([]);
    cleanup();
    render(RouteReplay, { trip: trip([there, onward]), now: after });
    expect(await screen.findByRole("region", { name: "Route replay" })).toBeTruthy();
    expect(section()).toBeNull();
  });

  it("names the bookings the map can't place in one line under the list", async () => {
    const lodge = segment({ id: 3, kind: "hotel", origin: "Nowhere Lodge", destination: "Nowhereville", start_local: "2025-12-05T16:00", start_zone: la, end_local: "2025-12-06T11:00", end_zone: la });
    const lost = segment({ id: 4, origin: "SEA", destination: "ZZZ", details: { flight_number: "AA 103" }, start_local: "2025-12-07T09:00", start_zone: la, end_local: "2025-12-07T11:00", end_zone: la });
    const parking = segment({ id: 5, kind: "parking", origin: "Lot 9", destination: null, start_local: "2025-12-05T06:00", start_zone: chicago, end_local: "2025-12-07T20:00", end_zone: chicago });
    show([there, onward, lodge, lost, parking], before);
    await shown();
    expect(screen.getByTestId("trip-map-missing").textContent).toBe("Not on the map: Nowhere Lodge; ZZZ");
  });

  it("asks nobody for a drive's road: it draws a straight line between the stays, Home included", async () => {
    const inn = segment({ id: 6, kind: "hotel", origin: "Vine Inn", destination: "Napa", start_local: "2025-12-05T16:00", start_zone: la, end_local: "2025-12-06T11:00", end_zone: la });
    vi.mocked(api).mockResolvedValue({ ...places, home: { city: "Oakland", latitude: 37.8044, longitude: -122.2712 } } as never);
    show([inn], before);
    await shown();
    await settle();
    expect(items().map(([name]) => name)).toEqual(["Oakland", "Vine Inn, Napa", "Oakland"]);
    expect([...fake.last().overlays].length).toBeGreaterThan(0);
    expect(fake.directions.calls).toHaveLength(0);
    expect(paths()).toEqual(["/api/trips/1/places"]);
  });

  it("follows an edit to a booking: the list, the numbers and the map", async () => {
    const view = show([there, onward], before);
    await shown();
    const first = fake.last();
    const moved = { ...onward, destination: "MSP", start_local: "2025-12-05T16:30", end_local: "2025-12-05T22:00", end_zone: chicago };
    await view.rerender({ trip: trip([there, moved]), now: before });
    await waitFor(() => expect(items()).toEqual([
      ["Minneapolis (MSP)", "Departs Fri, Dec 5, 8:00 AM"],
      ["San Francisco (SFO)", "Arrives Fri, Dec 5, 3:00 PM", "Departs Fri, Dec 5, 4:30 PM"],
      ["Minneapolis (MSP)", "Arrives Fri, Dec 5, 10:00 PM"],
    ]));
    expect(paths()).toHaveLength(2);
    expect(first.destroyed).toBe(true);
    expect(numbers()).toEqual(["1, 3", "2"]);
  });

  it("keeps the drawn map when the page reloads with nothing changed", async () => {
    const view = show([there, onward], before);
    await shown();
    await view.rerender({ trip: trip([{ ...there }, { ...onward }]), now: before + 1000 });
    await settle();
    expect(fake.maps).toHaveLength(1);
    expect(fake.last().destroyed).toBe(false);
  });

  it("goes when the stops can't be read again after an edit, rather than show the old ones", async () => {
    const view = show([there, onward], before);
    await shown();
    vi.mocked(api).mockRejectedValue(new Error("down"));
    await view.rerender({ trip: trip([there, { ...onward, destination: "MSP" }]), now: before });
    await waitFor(() => expect(section()).toBeNull());
  });
});

describe("when there is no map to show", () => {
  const nothing = async (asked: string[]) => {
    const onslot = vi.fn();
    const view = show([there, onward], before, { onslot });
    await settle();
    expect(section()).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(view.container.textContent).toBe("");
    expect(onslot).not.toHaveBeenCalledWith(true);
    expect(fake.maps).toHaveLength(0);
    expect(paths()).toEqual(asked);
  };

  it("shows nothing, list included, and asks for nothing without a MapKit key", async () => {
    app.state = state({ mapkit: false });
    await nothing([]);
    expect(loadMapkit).not.toHaveBeenCalled();
  });

  it("shows nothing while the server's answer isn't known", async () => {
    app.state = null;
    await nothing([]);
    expect(loadMapkit).not.toHaveBeenCalled();
  });

  it("shows nothing to a viewer who is offline, and doesn't ask Apple", async () => {
    app.offline = true;
    await nothing(["/api/trips/1/places"]);
    expect(loadMapkit).not.toHaveBeenCalled();
  });

  it("shows nothing when Apple's script doesn't load", async () => {
    vi.mocked(loadMapkit).mockResolvedValue(null);
    await nothing(["/api/trips/1/places"]);
  });

  it("shows nothing when no booking can be placed", async () => {
    vi.mocked(api).mockResolvedValue({ home: null, airports: [], cities: [], stays: [] } as never);
    await nothing(["/api/trips/1/places"]);
    expect(loadMapkit).not.toHaveBeenCalled();
  });

  it("replaces the section with the quiet line when the map fails later, and keeps its place on the page", async () => {
    const onslot = vi.fn();
    show([there, onward], before, { onslot });
    await shown();
    expect(onslot).toHaveBeenLastCalledWith(true);
    maps.fail();
    expect(await screen.findByText(LINE)).toBeTruthy();
    expect(section()).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    expect(onslot).toHaveBeenLastCalledWith(true);
  });
});
