import { afterEach, describe, expect, it, vi } from "vitest";
import { dayLabel } from "../lib/trips";

afterEach(() => { vi.useRealTimers(); });

describe("the day the web tests run on", () => {
  it("is in the fixtures’ year whatever the real year is, and time still passes", async () => {
    const before = Date.now();
    expect([new Date().getFullYear(), new Date(before).getFullYear(), Date().includes("2026")]).toEqual([2026, 2026, true]);
    expect([dayLabel("2026-12-06T08:00"), dayLabel("2027-12-06T08:00")]).toEqual(["Sun, Dec 6", "Mon, Dec 6, 2027"]);
    await new Promise((done) => setTimeout(done, 20));
    expect(Date.now()).toBeGreaterThan(before);
  });

  it("leaves a given date as it is", () => {
    expect(new Date("2031-02-03T04:05:06Z").toISOString()).toBe("2031-02-03T04:05:06.000Z");
    expect(new Date(2031, 1, 3).getMonth()).toBe(1);
    expect(new Date()).toBeInstanceOf(Date);
  });

  it("can be set by a test", () => {
    vi.useFakeTimers({ now: new Date("2030-01-01T12:00:00Z") });
    expect(new Date().getFullYear()).toBe(2030);
  });

  it("is back after a test has set it", () => {
    expect(new Date().getFullYear()).toBe(2026);
  });
});
