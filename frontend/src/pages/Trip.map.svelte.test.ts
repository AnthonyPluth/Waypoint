// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("$lib/mapkit", async (original) => ({ ...(await original<typeof import("$lib/mapkit")>()), loadMapkit: vi.fn() }));

import { api } from "$lib/api";
import type { Trip, TripPlaces } from "$lib/api-types";
import { app, route } from "$lib/app.svelte";
import { flightStatus } from "$lib/flightstatus.svelte";
import { loadMapkit } from "$lib/mapkit";
import { fake, fakeMaps } from "../test/fake-mapkit";
import { segment, state, trip } from "../test/fixtures";
import TripPage from "./Trip.svelte";

const london = "Europe/London";
const out = segment({ id: 1 });
const stay = segment({ id: 2, kind: "hotel", origin: "Harbour Hotel", destination: "London", details: {}, start_local: "2026-11-21T15:00", start_zone: london, end_local: "2026-11-27T10:00", end_zone: london });
const places: TripPlaces = {
  home: null,
  airports: [{ code: "JFK", city: "New York", latitude: 40.6413, longitude: -73.7781 }, { code: "LHR", city: "London", latitude: 51.47, longitude: -0.4543 }],
  cities: [{ city: "london", latitude: 51.5074, longitude: -0.1278 }],
  stays: [],
};
const summary = { days: 7, nights: 6, distance_km: 5570, flight_km: 5570, road_km: 0, road_estimated: false, states: [], countries: ["United Kingdom"], photos: { total: 0, inferred: 0 }, kinds: { flight: 1, hotel: 1, car: 0, train: 0, cruise: 0, parking: 0, visit: 0 } };
let held: Trip;
let maps: ReturnType<typeof fakeMaps>;

const bookings = () => screen.findByTestId("trip-bookings");
const map = () => screen.findByRole("region", { name: "Trip map" });
const headings = (box: HTMLElement) => [...box.children].map((child) => child.getAttribute("aria-label") ?? child.querySelector("h2")?.textContent);

beforeEach(() => {
  vi.useFakeTimers({ now: Date.UTC(2026, 10, 16, 12), toFake: ["Date"] });
  fake.reset();
  maps = fakeMaps();
  held = trip([out, stay]);
  vi.mocked(loadMapkit).mockReset();
  vi.mocked(loadMapkit).mockImplementation(async () => maps);
  vi.mocked(api).mockReset();
  vi.mocked(api).mockImplementation((async (path: string) => {
    if (path === "/api/people") return { people: [] };
    if (path === "/api/loyalty") return { loyalty: [], programs: {} };
    if (path === "/api/distance-unit") return { distance_unit: "mi" };
    if (path === "/api/flight-status") return { enabled: false, month: "2026-11", used: 0, limit: 400, paused: null, sources: [], statuses: [] };
    if (path.endsWith("/summary")) return summary;
    if (path.endsWith("/places")) return places;
    return held;
  }) as never);
  app.state = state({ mapkit: true });
  route.page = "trip"; route.sub = "1"; route.query = ""; location.hash = "#trip/1";
});
afterEach(() => { cleanup(); app.state = null; flightStatus.list = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("the trip map on the page of a trip that isn't over", () => {
  it("comes last on a phone, after every booking, and sits under Next up on a wide page", async () => {
    render(TripPage);
    await map();
    const box = await bookings();
    expect(headings(box)).toEqual(["Next up", "Then", "Trip map"]);
    expect(box.className).toContain("@[52rem]:grid-cols-2");
    expect(box.className).toContain("@[52rem]:grid-rows-[auto_1fr]");
    expect(within(box).getByRole("region", { name: "Then" }).className).toContain("@[52rem]:row-span-2");
  });

  it("follows the bookings in one column when nothing is up next", async () => {
    held = trip([{ ...stay, details: { time_unknown: "yes" } }]);
    render(TripPage);
    await map();
    const box = await bookings();
    expect(headings(box)).toEqual(["Then", "Trip map"]);
    expect(box.className).not.toContain("grid-cols-2");
    expect(box.className).not.toContain("grid-rows");
  });

  it("leaves the page as it was, with no gap under Next up, when there is no map", async () => {
    app.state = state({ mapkit: false });
    render(TripPage);
    const box = await bookings();
    await new Promise((r) => setTimeout(r, 20));
    expect(headings(box)).toEqual(["Next up", "Then"]);
    expect(box.className).not.toContain("grid-rows");
    expect(within(box).getByRole("region", { name: "Then" }).className).not.toContain("row-span");
    expect(vi.mocked(api).mock.calls.map(([path]) => path)).not.toContain("/api/trips/1/places");
  });

  it("keeps the quiet line where the map was when the map fails", async () => {
    render(TripPage);
    await map();
    maps.fail();
    const line = await screen.findByText("The map couldn’t load");
    const box = await bookings();
    expect(box.lastElementChild!.contains(line)).toBe(true);
    await waitFor(() => expect(box.className).toContain("grid-rows"));
  });

  it("asks for no driving routes, stored or Apple's", async () => {
    held = trip([stay, segment({ ...stay, id: 3, origin: "Riverside Inn", destination: "New York", start_local: "2026-11-27T15:00", end_local: "2026-11-29T10:00" })]);
    vi.mocked(api).mockImplementation(((given) => async (path: string, opts: never) => (path.endsWith("/places") ? { ...places, cities: [...places.cities, { city: "new york", latitude: 40.71, longitude: -74 }] } : given(path, opts)))(vi.mocked(api).getMockImplementation()!) as never);
    render(TripPage);
    await map();
    await new Promise((r) => setTimeout(r, 20));
    expect(fake.last().overlays.size).toBeGreaterThan(0);
    expect(fake.directions.calls).toHaveLength(0);
    expect(vi.mocked(api).mock.calls.filter(([path]) => path.includes("driving-routes"))).toEqual([]);
  });
});
