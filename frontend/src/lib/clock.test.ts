import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { tickNow } from "./clock";

beforeEach(() => { vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] }); });
afterEach(() => { vi.useRealTimers(); });

describe("tickNow", () => {
  it("reports the current time every 30 seconds", () => {
    const seen: number[] = [];
    tickNow((now) => seen.push(now));
    const start = Date.now();
    vi.advanceTimersByTime(29_999);
    expect(seen).toEqual([]);
    vi.advanceTimersByTime(1);
    expect(seen).toEqual([start + 30_000]);
    vi.advanceTimersByTime(60_000);
    expect(seen).toEqual([start + 30_000, start + 60_000, start + 90_000]);
  });

  it("stops reporting once the returned cleanup runs", () => {
    const seen: number[] = [];
    const stop = tickNow((now) => seen.push(now));
    vi.advanceTimersByTime(30_000);
    stop();
    vi.advanceTimersByTime(120_000);
    expect(seen).toHaveLength(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});
