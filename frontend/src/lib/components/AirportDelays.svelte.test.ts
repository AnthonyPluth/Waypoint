// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));

import { clockWords, delayWords } from "$lib/airportdelays";
import { api } from "$lib/api";
import type { AirportDelay, AirportDelayList, FlightStatusList } from "$lib/api-types";
import { app } from "$lib/app.svelte";
import { flightStatus, LIVE_EVERY } from "$lib/flightstatus.svelte";
import { segment } from "../../test/fixtures";
import AirportDelays from "./AirportDelays.svelte";

const NOW = Date.parse("2026-11-20T20:06:00Z");
const AS_OF = "2026-11-20T20:05:12+00:00";
const MINUTE = 60_000;

const delay = (extra: Partial<AirportDelay> = {}): AirportDelay => ({
  airport: "JFK", kind: "ground_stop", reason: null, until: null, average: null, shortest: null, longest: null, trend: null, ...extra,
});
const stop = delay({ airport: "ATL", reason: "thunderstorms", until: "12:30 pm EST" });
const flight = segment({ id: 3 });
const live = (enabled = true): FlightStatusList => ({ enabled, month: "2026-11", used: 0, limit: 400, paused: null, sources: [], statuses: [] });
const answer = (delays: AirportDelay[], extra: Partial<AirportDelayList["flights"][number]> = {}): AirportDelayList => ({ flights: [{ segment_id: 3, as_of: AS_OF, delays, ...extra }] });

let replies: (AirportDelayList | Error)[];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
  vi.setSystemTime(NOW);
  flightStatus.list = live();
  app.sessionExpired = false;
  replies = [answer([stop])];
  vi.mocked(api).mockReset();
  vi.mocked(api).mockImplementation(async () => {
    const next = replies.length > 1 ? replies.shift() : replies[0];
    if (next instanceof Error) throw next;
    return next as never;
  });
});

afterEach(() => {
  vi.useRealTimers();
  flightStatus.list = null;
});

const words = (el: Element): string => (el.textContent ?? "").replace(/\s+/g, " ").trim();
const settled = () => vi.waitFor(() => expect(vi.mocked(api).mock.results.length).toBeGreaterThan(0)).then(() => Promise.resolve());
const nothing = () => expect(screen.queryByTestId("airport-delays")).toBeNull();

describe("the wording", () => {
  const CASES: [string, AirportDelay][] = [
    ["Ground stop for flights to ATL until 12:30 pm EST: thunderstorms", stop],
    ["Ground stop for flights to ATL: thunderstorms", { ...stop, until: null }],
    ["Ground stop for flights to JFK", delay()],
    ["Flights to SAN are held about 37 minutes, up to 1 hour 11 minutes: airport volume", delay({ airport: "SAN", kind: "ground_delay", average: 37, longest: 71, reason: "airport volume" })],
    ["Flights to SAN are held about 37 minutes", delay({ airport: "SAN", kind: "ground_delay", average: 37 })],
    ["Flights to SAN are held about 37 minutes", delay({ airport: "SAN", kind: "ground_delay", average: 37, longest: 37 })],
    ["Flights to SAN are held up to 2 hours", delay({ airport: "SAN", kind: "ground_delay", longest: 120 })],
    ["Flights to SAN are being held: wind", delay({ airport: "SAN", kind: "ground_delay", reason: "wind" })],
    ["Departures from MIA are running 46 minutes to 1 hour late, and it’s getting worse: thunderstorms", delay({ airport: "MIA", kind: "departures", shortest: 46, longest: 60, trend: "worse", reason: "thunderstorms" })],
    ["Arrivals at MIA are running 46 minutes to 1 hour late, and it’s getting better", delay({ airport: "MIA", kind: "arrivals", shortest: 46, longest: 60, trend: "better" })],
    ["Arrivals at MIA are running 46 minutes late", delay({ airport: "MIA", kind: "arrivals", shortest: 46, longest: 46 })],
    ["Arrivals at MIA are running at least 46 minutes late", delay({ airport: "MIA", kind: "arrivals", shortest: 46 })],
    ["Arrivals at MIA are running up to 1 hour late", delay({ airport: "MIA", kind: "arrivals", longest: 60 })],
    ["Departures from MIA are running late", delay({ airport: "MIA", kind: "departures" })],
  ];
  it.each(CASES)("%s", (expected, said) => expect(delayWords(said)).toBe(expected));

  it("gives the time in the reader's own clock, in lower case", () => expect(clockWords("2026-11-20T12:05:00")).toBe("12:05 pm"));
});

describe("what the page shows", () => {
  it("says each delay on a line and that the flight may not be affected", async () => {
    replies = [answer([stop, delay({ kind: "departures", shortest: 46, longest: 60 })])];
    render(AirportDelays, { segment: flight, now: NOW });
    const box = await screen.findByRole("region", { name: "Airport delays" });
    expect([...box.querySelectorAll("li")].map(words)).toEqual(["Ground stop for flights to ATL until 12:30 pm EST: thunderstorms", "Departures from JFK are running 46 minutes to 1 hour late"]);
    expect(words(box.querySelector("p")!)).toBe(`From the FAA, as of ${clockWords(AS_OF)}. Your flight may not be affected.`);
    expect(vi.mocked(api).mock.calls).toEqual([["/api/airport-delays", { background: true }]]);
  });

  it.each([["no flight is delayed", { flights: [] }], ["only another flight is delayed", answer([stop], { segment_id: 4 })], ["the answer is 30 minutes old", answer([stop], { as_of: "2026-11-20T19:36:00+00:00" })], ["the request fails", new Error("no")]])(
    "shows nothing when %s", async (_why, reply) => {
      replies = [reply];
      render(AirportDelays, { segment: flight, now: NOW });
      await settled();
      nothing();
    });

  it.each([["live status is off", () => { flightStatus.list = live(false); }, NOW, flight], ["the session has ended", () => { app.sessionExpired = true; }, NOW, flight],
    ["the flight leaves in more than a day", () => {}, NOW - 2 * 86_400_000, flight], ["the flight is cancelled", () => {}, NOW, segment({ id: 3, status: "cancelled" })]])(
    "asks for nothing when %s", async (_why, arrange, now, seg) => {
      arrange();
      render(AirportDelays, { segment: seg, now });
      await Promise.resolve();
      expect(api).not.toHaveBeenCalled();
      nothing();
    });
});

describe("keeping up", () => {
  it("reads it again every minute, drops it when a read fails and brings it back after", async () => {
    replies = [answer([stop]), new Error("no"), answer([delay({ kind: "arrivals" })])];
    const view = render(AirportDelays, { segment: flight, now: NOW });
    await screen.findByText(/^Ground stop/);
    vi.advanceTimersByTime(LIVE_EVERY);
    await waitFor(nothing);
    vi.advanceTimersByTime(LIVE_EVERY);
    await screen.findByText("Arrivals at JFK are running late");
    view.unmount();
    vi.advanceTimersByTime(5 * LIVE_EVERY);
    expect(api).toHaveBeenCalledTimes(3);
  });

  it("lets an answer go once it is 30 minutes old, with nothing read since", async () => {
    const view = render(AirportDelays, { segment: flight, now: NOW });
    await screen.findByText(/^Ground stop/);
    await view.rerender({ segment: flight, now: NOW + 29 * MINUTE });
    expect(screen.getByTestId("airport-delays")).toBeTruthy();
    await view.rerender({ segment: flight, now: NOW + 30 * MINUTE });
    nothing();
  });

  it("doesn't read while the page is hidden, and reads when it is shown again", async () => {
    render(AirportDelays, { segment: flight, now: NOW });
    await screen.findByText(/^Ground stop/);
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    vi.advanceTimersByTime(3 * LIVE_EVERY);
    expect(api).toHaveBeenCalledTimes(1);
    visibility.mockRestore();
    document.dispatchEvent(new Event("visibilitychange"));
    expect(api).toHaveBeenCalledTimes(2);
  });

  it("forgets one flight's delays when the page moves to another", async () => {
    const view = render(AirportDelays, { segment: flight, now: NOW });
    await screen.findByText(/^Ground stop/);
    await view.rerender({ segment: segment({ id: 4 }), now: NOW });
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
    nothing();
  });

  it("drops what it showed when the flight lands", async () => {
    render(AirportDelays, { segment: flight, now: NOW });
    await screen.findByText(/^Ground stop/);
    flightStatus.list = { ...live(), statuses: [{ segment_id: 3, state: "landed", arr_zone: "Europe/London" } as FlightStatusList["statuses"][number]] };
    await waitFor(nothing);
  });
});
