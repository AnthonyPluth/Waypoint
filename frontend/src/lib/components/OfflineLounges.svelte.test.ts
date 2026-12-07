// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import type { SavedCopy } from "$lib/offline";
import OfflineLounges from "./OfflineLounges.svelte";

const copy = {
  savedAt: 1, trip: { id: 7, name: "Trip", segments: [{ id: 10, start_local: "2099-12-08T09:00", start_zone: "America/Chicago", details: {} }] }, messages: [], cities: {}, airports: [],
  lounges: [{ segment_id: 10, iata: "DEN", connection: true, lounges: [{ name: "Admirals Club", terminal: "B" }, { name: "Sky Lounge", terminal: null }] }],
} as unknown as SavedCopy;

describe("OfflineLounges", () => {
  it("lists the saved lounges of the flight that was opened", () => {
    render(OfflineLounges, { copy, segmentId: 10 });
    expect(screen.getByText("Lounges at DEN")).toBeInTheDocument();
    expect(screen.getByText("Admirals Club")).toBeInTheDocument();
    expect(screen.getByText(/Terminal B/)).toBeInTheDocument();
    expect(screen.getByText("Sky Lounge")).toBeInTheDocument();
  });

  it("lists them before the flight leaves and hides them from its departure time", () => {
    const before = Date.parse("2099-12-08T14:59:00Z");
    const view = render(OfflineLounges, { copy, segmentId: 10, now: before });
    expect(screen.getByTestId("saved-lounges")).toBeInTheDocument();
    view.unmount();
    render(OfflineLounges, { copy, segmentId: 10, now: before + 60_000 });
    expect(screen.queryByTestId("saved-lounges")).not.toBeInTheDocument();
  });

  it("shows nothing for a flight with no saved lounges", () => {
    render(OfflineLounges, { copy, segmentId: 11 });
    expect(screen.queryByTestId("saved-lounges")).not.toBeInTheDocument();
  });
});
