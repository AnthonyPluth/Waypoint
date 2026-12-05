// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { FlightStatus as Status, FlightStatusList } from "$lib/api-types";
import { flightStatus } from "$lib/flightstatus.svelte";
import { segment } from "../../test/fixtures";
import FlightStatus from "./FlightStatus.svelte";

const seg = segment({ id: 7 });
const status = (extra: Partial<Status> = {}): Status => ({
  segment_id: 7, state: "delayed", origin: "JFK", destination: "LHR",
  dep_scheduled: "2026-11-20T19:00", dep_estimated: "2026-11-20T19:50", dep_actual: null, dep_zone: "America/New_York",
  dep_terminal: "7", dep_gate: "B24",
  arr_scheduled: "2026-11-21T07:10", arr_estimated: "2026-11-21T08:05", arr_actual: null, arr_zone: "Europe/London",
  arr_terminal: "5", arr_gate: "A10", arr_baggage: null, dep_check_in: null, delay_minutes: 50, fetched_at: "2026-11-20T14:05:00+00:00", ...extra,
});
const list = (extra: Partial<FlightStatusList> = {}): FlightStatusList =>
  ({ enabled: true, month: "2026-11", used: 12, limit: 400, paused: null, statuses: [status()], ...extra });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-20T09:00:00-05:00"));
  flightStatus.list = list();
});
afterEach(() => { vi.useRealTimers(); flightStatus.list = null; });

describe("a flight’s live status", () => {
  it("shows a delay with the new time beside the booked one, the gate and terminal, and when it was fetched", () => {
    render(FlightStatus, { segment: seg });
    const card = screen.getByTestId("flight-status");
    expect(card).toHaveTextContent("Delayed 50 min");
    expect(card).toHaveTextContent("Now 7:50 PM (booked 7:00 PM)");
    expect(card).toHaveTextContent("Terminal 7 · Gate B24");
    expect(card).toHaveTextContent("Arrives 8:05 AM");
    expect(card).toHaveTextContent("Arrival terminal 5 · gate a10");
    expect(card).toHaveTextContent(/as of \d?\d:\d\d [AP]M/);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says which baggage claim once there is one, and not for a cancelled or diverted flight", () => {
    const { unmount } = render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).not.toHaveTextContent("Baggage claim");
    unmount();
    flightStatus.list = list({ statuses: [status({ state: "landed", arr_actual: "2026-11-21T07:03", arr_baggage: "7" })] });
    const landed = render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).toHaveTextContent("Baggage claim 7");
    landed.unmount();
    flightStatus.list = list({ statuses: [status({ state: "diverted", arr_baggage: "7" })] });
    render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).not.toHaveTextContent("Baggage claim");
  });

  it("says on time, departed, landed, cancelled and diverted in words", () => {
    const cases: [Partial<Status>, string, string][] = [
      [{ state: "scheduled", dep_estimated: null, delay_minutes: null, arr_estimated: null }, "On time", "Booked 7:00 PM"],
      [{ state: "departed", dep_actual: "2026-11-20T19:12", delay_minutes: 12 }, "Departed", "Left 7:12 PM (booked 7:00 PM)"],
      [{ state: "landed", arr_actual: "2026-11-21T07:03" }, "Landed", "Landed 7:03 AM"],
      [{ state: "cancelled", dep_estimated: null }, "Cancelled", "Booked 7:00 PM"],
      [{ state: "diverted", dep_actual: "2026-11-20T19:06" }, "Diverted", "Left 7:06 PM"],
    ];
    for (const [extra, word, line] of cases) {
      flightStatus.list = list({ statuses: [status(extra)] });
      const { unmount } = render(FlightStatus, { segment: seg });
      expect(screen.getByTestId("flight-status")).toHaveTextContent(word);
      expect(screen.getByTestId("flight-status")).toHaveTextContent(line);
      unmount();
    }
  });

  it("shows a time on another day with how many", () => {
    flightStatus.list = list({ statuses: [status({ dep_estimated: "2026-11-21T00:40" })] });
    render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).toHaveTextContent("Now 12:40 AM (+1 day) (booked 7:00 PM)");
  });

  it("writes the clock the way the scheduled times are written, not as 24-hour text", () => {
    flightStatus.list = list({ statuses: [status({ state: "landed", arr_actual: "2026-11-21T13:03" })] });
    render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).toHaveTextContent("Landed 1:03 PM");
    expect(screen.getByTestId("flight-status")).not.toHaveTextContent("13:03");
  });

  it("shows nothing without the key, and nothing for a flight with no status", () => {
    flightStatus.list = list({ enabled: false });
    const { unmount } = render(FlightStatus, { segment: seg });
    expect(screen.queryByTestId("flight-status")).toBeNull();
    unmount();
    flightStatus.list = null;
    render(FlightStatus, { segment: seg });
    expect(screen.queryByTestId("flight-status")).toBeNull();
    flightStatus.list = list({ statuses: [] });
    expect(screen.queryByTestId("flight-status")).toBeNull();
  });

  it("asks for nothing, and shows only what it has, once the flight landed hours ago", () => {
    vi.setSystemTime(new Date("2026-11-21T14:00:00+00:00"));
    flightStatus.list = list({ statuses: [] });
    const { unmount } = render(FlightStatus, { segment: seg });
    expect(screen.queryByTestId("flight-status")).toBeNull();
    unmount();
    flightStatus.list = list({ statuses: [status({ state: "landed", arr_actual: "2026-11-21T07:03" })] });
    render(FlightStatus, { segment: seg });
    expect(screen.getByTestId("flight-status")).toHaveTextContent("Landed 7:03 AM");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says why nothing is fetched: the monthly limit, a rate limit, a refused key", () => {
    const until = "2026-12-01T00:00:00-05:00";
    for (const [reason, text] of [["limit", /Live status paused until Dec 1 \(monthly limit\)/], ["rate", /paused until \d?\d:\d\d [AP]M \(rate limit\)/],
      ["key", /paused until \d?\d:\d\d [AP]M \(RapidAPI didn’t accept the key\)/]] as const) {
      flightStatus.list = list({ paused: { until, reason } });
      const { unmount } = render(FlightStatus, { segment: seg });
      expect(screen.getByRole("status")).toHaveTextContent(text);
      expect(screen.getByTestId("flight-status")).toHaveTextContent("Delayed 50 min");
      unmount();
    }
  });
});
