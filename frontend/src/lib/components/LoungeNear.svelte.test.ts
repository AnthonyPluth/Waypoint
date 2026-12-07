// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));

import { api } from "$lib/api";
import type { FlightStatus, FlightStatusList, Lounge, SegmentLounges } from "$lib/api-types";
import { flightStatus } from "$lib/flightstatus.svelte";
import { segment } from "../../test/fixtures";
import LoungeNear from "./LoungeNear.svelte";

const seg = segment({ id: 7, trip_id: 3 });
const status = (gate: string | null): FlightStatus => ({
  segment_id: 7, state: "scheduled", origin: "JFK", destination: "LHR", dep_scheduled: "2026-11-20T19:00", dep_estimated: null, dep_actual: null, dep_zone: "America/New_York",
  dep_terminal: "8", dep_gate: gate, arr_scheduled: "2026-11-21T07:10", arr_estimated: null, arr_actual: null, arr_zone: "Europe/London", arr_terminal: null, arr_gate: null,
  arr_baggage: null, dep_check_in: null, delay_minutes: null, fetched_at: "2026-11-20T14:05:00+00:00",
});
const list = (gate: string | null, enabled = true): FlightStatusList => ({ enabled, month: "2026-11", used: 1, limit: 400, paused: null, sources: [], statuses: [status(gate)] });
const lounge: Lounge = { name: "Admirals Club", terminal: "8", side: "airside", location: null, gates: ["6", "8"], networks: ["Admirals Club"], hours: null, corrected: false, accessible: true, via: ["Admirals Club"], other_terminal: false, security_again: false };
const reply = (extra: Partial<SegmentLounges> = {}): SegmentLounges => ({ enabled: true, priority_pass: false, terminal: "8", gate: "7", airports: [], nearest: lounge, ...extra });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-20T09:00:00-05:00"));
  vi.mocked(api).mockReset();
  flightStatus.list = list("7");
});
afterEach(() => { vi.useRealTimers(); flightStatus.list = null; });

describe("the nearest lounge on Upcoming", () => {
  it("shows the one nearest lounge once the gate is known, labelled approximate, with a link to the flight’s full list", async () => {
    vi.mocked(api).mockResolvedValue(reply() as never);
    render(LoungeNear, { segment: seg });
    const link = await screen.findByTestId("lounge-near");
    expect(link).toHaveTextContent("Nearest lounge to gate 7 (approximate)");
    expect(link).toHaveTextContent("Admirals Club");
    expect(link).toHaveTextContent("Terminal 8 · gates 6–8 · Admirals Club");
    expect(link).toHaveTextContent("All lounges");
    expect(link).toHaveAttribute("href", "#trip/3?segment=7");
    expect(api).toHaveBeenCalledWith("/api/segments/7/lounges");
  });

  it("asks again when a new live status arrives for the same gate, so a boarding flight drops the lounge", async () => {
    vi.mocked(api).mockResolvedValueOnce(reply() as never).mockResolvedValue(reply({ nearest: null }) as never);
    render(LoungeNear, { segment: seg });
    await screen.findByTestId("lounge-near");
    flightStatus.list = { ...list("7"), statuses: [{ ...status("7"), fetched_at: "2026-11-20T14:35:00+00:00" }] };
    await waitFor(() => expect(screen.queryByTestId("lounge-near")).toBeNull());
    expect(api).toHaveBeenCalledTimes(2);
  });

  it("asks nothing and shows nothing before the gate is known, with live status off, offline or after the flight", async () => {
    for (const [name, setup] of [
      ["no gate", () => { flightStatus.list = list(null); }],
      ["status off", () => { flightStatus.list = list("7", false); }],
      ["no status", () => { flightStatus.list = null; }],
      ["offline", () => { vi.spyOn(navigator, "onLine", "get").mockReturnValue(false); }],
      ["landed", () => { vi.setSystemTime(new Date("2026-11-21T12:00:00Z")); }],
    ] as const) {
      setup();
      const { container, unmount } = render(LoungeNear, { segment: seg });
      await Promise.resolve();
      expect(api, name).not.toHaveBeenCalled();
      expect(container.textContent?.trim(), name).toBe("");
      unmount();
      vi.restoreAllMocks();
      vi.setSystemTime(new Date("2026-11-20T09:00:00-05:00"));
    }
  });

  it("shows nothing when no lounge the household can get into is near, when it is off or when it can’t be asked", async () => {
    for (const answer of [reply({ nearest: null }), reply({ enabled: false, nearest: null }), new Error("down")]) {
      vi.mocked(api).mockReset();
      if (answer instanceof Error) vi.mocked(api).mockRejectedValue(answer); else vi.mocked(api).mockResolvedValue(answer as never);
      const { container, unmount } = render(LoungeNear, { segment: seg });
      await waitFor(() => expect(api).toHaveBeenCalled());
      await Promise.resolve();
      expect(container.textContent?.trim()).toBe("");
      unmount();
    }
  });
});
