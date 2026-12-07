// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { FlightStatus as Status, FlightStatusList } from "$lib/api-types";
import { flightStatus } from "$lib/flightstatus.svelte";
import { toast } from "svelte-sonner";
import { segment } from "../../test/fixtures";
import LiveRefresh from "./LiveRefresh.svelte";

const seg = segment({ id: 7, start_local: "2026-11-20T19:00", end_local: "2026-11-21T07:10" });
const status = (extra: Partial<Status> = {}): Status => ({
  segment_id: 7, state: "delayed", origin: "JFK", destination: "LHR",
  dep_scheduled: "2026-11-20T19:00", dep_estimated: "2026-11-20T19:50", dep_actual: null, dep_zone: "America/New_York",
  dep_terminal: "7", dep_gate: "B24",
  arr_scheduled: "2026-11-21T07:10", arr_estimated: "2026-11-21T08:05", arr_actual: null, arr_zone: "Europe/London",
  arr_terminal: "5", arr_gate: "A10", arr_baggage: null, dep_check_in: null, delay_minutes: 50, fetched_at: "2026-11-20T14:05:00+00:00", ...extra,
});
const list = (extra: Partial<FlightStatusList> = {}): FlightStatusList =>
  ({ enabled: true, month: "2026-11", used: 12, limit: 400, paused: null, sources: [], statuses: [status()], ...extra });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-20T09:00:00-05:00"));
  vi.mocked(api).mockReset(); vi.mocked(toast.error).mockReset(); vi.mocked(toast).mockReset(); flightStatus.list = list();
});
afterEach(() => { vi.useRealTimers(); flightStatus.list = null; });

describe("the refresh icon on the next-flight card", () => {
  it("is one icon-only button named Refresh live status, at least 44px", () => {
    render(LiveRefresh, { segment: seg });
    const button = screen.getByRole("button", { name: "Refresh live status" });
    expect(button).toHaveTextContent("");
    expect(button).toHaveClass("size-11");
  });

  it("refreshes in place: asks for this segment, then shows the new answer and the month’s count", async () => {
    vi.mocked(api).mockResolvedValue(list({ used: 13, statuses: [status({ state: "departed", dep_actual: "2026-11-20T19:55", delay_minutes: 55 })] }));
    flightStatus.list = list({ statuses: [status(), status({ segment_id: 8, state: "landed" })] });
    render(LiveRefresh, { segment: seg });
    await userEvent.click(screen.getByRole("button", { name: "Refresh live status" }));
    expect(api).toHaveBeenCalledWith("/api/flight-status/7", { method: "POST", failed: "Couldn’t refresh the status" });
    await waitFor(() => expect(flightStatus.list?.used).toBe(13));
    expect(flightStatus.list?.statuses.map((x) => x.segment_id).sort()).toEqual([7, 8]);
  });

  it("says so when the service has no status for the flight", async () => {
    vi.mocked(api).mockResolvedValue(list({ statuses: [] }));
    flightStatus.list = list({ statuses: [] });
    render(LiveRefresh, { segment: seg });
    await userEvent.click(screen.getByRole("button", { name: "Refresh live status" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("No live status found for this flight yet."));
  });

  it("says what went wrong when the refresh fails, and stays available", async () => {
    vi.mocked(api).mockRejectedValue(new Error("Couldn’t reach the flight status service."));
    render(LiveRefresh, { segment: seg });
    await userEvent.click(screen.getByRole("button", { name: "Refresh live status" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn’t reach the flight status service."));
    expect(screen.getByRole("button", { name: "Refresh live status" })).toBeEnabled();
  });

  it("is not there without the key, while paused, or hours after landing with no status", () => {
    flightStatus.list = list({ enabled: false });
    const off = render(LiveRefresh, { segment: seg });
    expect(screen.queryByRole("button")).toBeNull();
    off.unmount();
    flightStatus.list = list({ paused: { until: "2026-11-20T10:00:00-05:00", reason: "rate" } });
    const paused = render(LiveRefresh, { segment: seg });
    expect(screen.queryByRole("button")).toBeNull();
    paused.unmount();
    vi.setSystemTime(new Date("2026-11-21T14:00:00+00:00"));
    flightStatus.list = list({ statuses: [] });
    render(LiveRefresh, { segment: seg });
    expect(screen.queryByRole("button")).toBeNull();
  });
});
