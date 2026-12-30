// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import { createRawSnippet } from "svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PastBookings from "./PastBookings.svelte";
import Harness from "./PastBookingsHarness.test.svelte";
import { viewport } from "$lib/phone.svelte";
import { segment } from "../../test/fixtures";

const trip = [
  segment({ id: 1, kind: "flight", origin: "DEN", destination: "GJT", start_local: "2025-06-12T09:40", end_local: "2025-06-12T10:52", confirmation: "ZQ9X7K" }),
  segment({ id: 2, kind: "hotel", origin: "Red Rock Lodge", destination: "Moab", start_local: "2025-06-12T15:00", end_local: "2025-06-15T11:00", confirmation: "ZQ9X7K" }),
  segment({ id: 3, kind: "car", provider: "Example Rentals", origin: "Grand Junction", destination: null, start_local: "2025-06-12T11:30", end_local: "2025-06-19T16:00", confirmation: "ZQ9X7K" }),
  segment({ id: 4, kind: "hotel", origin: "Cliffside Inn", destination: "Page", start_local: "2025-06-15T15:00", end_local: "2025-06-18T11:00", confirmation: "ZQ9X7K" }),
  segment({ id: 5, kind: "flight", origin: "FLG", destination: "DEN", start_local: "2025-06-19T18:15", end_local: "2025-06-19T20:55", confirmation: "ZQ9X7K" }),
  segment({ id: 6, kind: "parking", origin: "Airport long-term parking", destination: null, start_local: "2025-06-12T06:00", end_local: "2025-06-19T22:00", confirmation: "ZQ9X7K" }),
];

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
});
afterEach(() => { viewport.phone = false; vi.restoreAllMocks(); });

describe("PastBookings grouped", () => {
  it("lists Whole trip first, then a group per day in date order, then Other last", () => {
    const undated = segment({ id: 7, kind: "visit", origin: "Arches", start_local: "", end_local: "" });
    render(PastBookings, { segments: [undated, ...trip].reverse(), ontoggle: vi.fn() });
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Whole trip", "Thu, Jun 12, 2025", "Sun, Jun 15, 2025", "Thu, Jun 19, 2025", "Other"]);
  });

  it("names each list by its heading and puts a stay on its check-in day", () => {
    render(PastBookings, { segments: trip, ontoggle: vi.fn() });
    const day = screen.getByRole("list", { name: "Thu, Jun 12, 2025" });
    expect(within(day).getAllByRole("button").map((b) => b.getAttribute("data-booking"))).toEqual(["6", "1", "2"]);
    expect(within(screen.getByRole("list", { name: "Whole trip" })).getByRole("button", { name: /Example Rentals/ })).toBeInTheDocument();
    expect(within(day).getByRole("button", { name: "Airport long-term parking Park · 7 days" })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Other" })).toBeNull();
  });

  it("leaves the Other group out when every booking has a date", () => {
    render(PastBookings, { segments: trip.filter((s) => s.kind !== "parking"), ontoggle: vi.fn() });
    expect(screen.queryByRole("heading", { name: "Other" })).toBeNull();
  });

  it("names a row by what it is and when, with times as at the place", () => {
    render(PastBookings, { segments: trip, ontoggle: vi.fn() });
    expect(screen.getByRole("link", { name: "DEN to GJT 9:40 AM – 10:52 AM" })).toHaveAttribute("href", expect.stringMatching(/#trip\/\d+\/flight\/1$/));
    expect(screen.getByRole("button", { name: "Booking details for DEN to GJT" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: "Red Rock Lodge, Moab Check in · 3 nights" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "FLG to DEN 6:15 PM – 8:55 PM" })).toBeInTheDocument();
  });

  it("shows no confirmation code anywhere", () => {
    const { container } = render(PastBookings, { segments: trip, ontoggle: vi.fn() });
    expect(container.textContent).not.toContain("ZQ9X7K");
  });

  it("hands the booking to ontoggle", async () => {
    const ontoggle = vi.fn();
    render(PastBookings, { segments: trip, ontoggle });
    const row = screen.getByRole("button", { name: /DEN to GJT/ });
    await userEvent.click(row);
    expect(ontoggle).toHaveBeenCalledWith(trip[0]);
  });
});

describe("PastBookings chevrons", () => {
  it.each([["grouped", true], ["flat", false]] as const)("shows one chevron on each row of the %s list, a flight’s being the one that expands its booking", (_, grouped) => {
    const { container } = render(PastBookings, { segments: trip, grouped, ontoggle: vi.fn() });
    const rows = [...container.querySelectorAll("li")];
    expect(rows).toHaveLength(trip.length);
    for (const row of rows) {
      const chevrons = row.querySelectorAll("[class*='lucide-chevron-']");
      expect(chevrons).toHaveLength(1);
      expect(chevrons[0]).toHaveClass("lucide-chevron-down");
      expect(row.querySelector("button[data-booking]")).toContainElement(chevrons[0] as SVGElement);
    }
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([`#trip/${trip[0].trip_id}/flight/1`, `#trip/${trip[4].trip_id}/flight/5`]);
  });
});

describe("PastBookings changed", () => {
  const changed = segment({ id: 7, kind: "hotel", origin: "Red Cliff Lodge", destination: "Moab", start_local: "2025-06-12T15:00", end_local: "2025-06-14T11:00", status: "changed", confirmation: "ZQ9X7K" });

  it("shows a Changed chip on the row of a changed booking in the grouped list", () => {
    render(PastBookings, { segments: [...trip, changed], ontoggle: vi.fn() });
    const row = screen.getByRole("button", { name: /Red Cliff Lodge/ });
    expect(within(row).getByText("Changed")).toHaveAttribute("data-tone", "warn");
    expect(within(screen.getByRole("button", { name: /Red Rock Lodge/ })).queryByText("Changed")).toBeNull();
  });

  it("shows it in the flat list too", () => {
    render(PastBookings, { segments: [...trip, changed], grouped: false, ontoggle: vi.fn() });
    expect(within(screen.getByRole("list", { name: "Bookings" })).getAllByText("Changed")).toHaveLength(1);
  });

  it("shows no chip when nothing changed", () => {
    render(PastBookings, { segments: trip, ontoggle: vi.fn() });
    expect(screen.queryByText("Changed")).toBeNull();
  });
});

describe("PastBookings flat", () => {
  it("has no group headings and puts the date in each row", () => {
    render(PastBookings, { segments: trip, grouped: false, ontoggle: vi.fn() });
    expect(screen.queryAllByRole("heading")).toEqual([]);
    const names = within(screen.getByRole("list", { name: "Bookings" })).getAllByRole("listitem").map((li) => li.querySelector("a[data-flight-link], button[data-booking]:not([aria-label])")?.textContent?.replace(/\s+/g, " ").trim());
    expect(names).toEqual([
      "Example Rentals · Grand Junction Whole trip · Jun 12–19",
      "Airport long-term parking Jun 12–19 · 7 days",
      "DEN to GJT Thu, Jun 12, 2025 · 9:40 AM",
      "Red Rock Lodge, Moab Jun 12–15 · 3 nights",
      "Cliffside Inn, Page Jun 15–18 · 3 nights",
      "FLG to DEN Thu, Jun 19, 2025 · 6:15 PM",
    ]);
  });

  it("highlights the open booking", () => {
    const detail = createRawSnippet(() => ({ render: () => "<p>in place</p>" }));
    render(PastBookings, { segments: trip, grouped: false, expanded: 2, ontoggle: vi.fn(), detail });
    const open = screen.getByRole("button", { name: /Red Rock Lodge/ });
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(within(screen.getByRole("region", { name: /Red Rock Lodge/ })).getByText("in place")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /DEN to GJT/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getAllByText("in place")).toHaveLength(1);
  });
});

describe("PastBookings in its sheet", () => {
  it("is a dialog named Bookings · 6 that takes focus and returns focus to the row", async () => {
    viewport.phone = true;
    render(Harness, { segments: trip, ontoggle: vi.fn() });
    const user = userEvent.setup();
    const opener = screen.getByRole("button", { name: "Bookings row" });
    await user.click(opener);
    const dialog = await screen.findByRole("dialog", { name: "Bookings · 6" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAccessibleDescription("2 flights · 2 stays · 1 car · 1 parking");
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
    await user.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(opener).toHaveFocus());
  });
});
