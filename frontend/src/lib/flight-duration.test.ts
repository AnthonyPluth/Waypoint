import { describe, expect, it } from "vitest";
import { flightDuration } from "./flight-duration";

describe("flightDuration", () => {
  it("counts the real time between two zones", () => {
    expect(flightDuration("2026-03-10T08:00", "America/Los_Angeles", "2026-03-10T16:25", "America/New_York")).toBe("5h 25m");
    expect(flightDuration("2026-03-10T10:00", "Europe/London", "2026-03-10T13:30", "Europe/Paris")).toBe("2h 30m");
  });

  it("counts a flight that lands the next day", () => {
    expect(flightDuration("2026-03-10T22:10", "America/New_York", "2026-03-11T10:05", "Europe/London")).toBe("7h 55m");
    expect(flightDuration("2026-03-10T23:30", "Europe/Paris", "2026-03-11T00:15", "Europe/Paris")).toBe("45m");
  });

  it("crosses the date line", () => {
    expect(flightDuration("2026-06-01T23:50", "America/Los_Angeles", "2026-06-03T05:35", "Pacific/Auckland")).toBe("10h 45m");
    expect(flightDuration("2026-06-03T07:00", "Asia/Tokyo", "2026-06-02T22:00", "America/Los_Angeles")).toBe("7h");
  });

  it("follows daylight saving time", () => {
    expect(flightDuration("2026-03-08T00:30", "America/New_York", "2026-03-08T07:00", "America/New_York")).toBe("5h 30m");
  });

  it("says nothing when a zone is missing or unknown", () => {
    expect(flightDuration("2026-03-10T08:00", null, "2026-03-10T16:25", "America/New_York")).toBeNull();
    expect(flightDuration("2026-03-10T08:00", "America/Los_Angeles", "2026-03-10T16:25", undefined)).toBeNull();
    expect(flightDuration("2026-03-10T08:00", "", "2026-03-10T16:25", "America/New_York")).toBeNull();
    expect(flightDuration("2026-03-10T08:00", "Not/AZone", "2026-03-10T16:25", "America/New_York")).toBeNull();
  });

  it("says nothing for times that are missing or run backwards", () => {
    expect(flightDuration("", "Europe/London", "2026-03-10T16:25", "Europe/London")).toBeNull();
    expect(flightDuration("2026-03-10T16:00", "Europe/London", "2026-03-10T15:00", "Europe/London")).toBeNull();
  });
});
