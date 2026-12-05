// @vitest-environment jsdom
import { chooseZone } from "../test/zone";
import { cleanup, render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import { toast } from "svelte-sonner";
import type { LoyaltyEntry, Person, Segment, Trip as TripT, TripSummary as TripSummaryT } from "$lib/api-types";
import { app, layout, route } from "$lib/app.svelte";
import { flightStatus } from "$lib/flightstatus.svelte";
import { viewport } from "$lib/phone.svelte";
import { membership, segment, state, trip } from "../test/fixtures";
import { bookingOptions, closeBooking, editFrom, fromMore, heroFlight, openMore, openBooking, tripOptions, topDialog } from "../test/menu";
import TripPage from "./Trip.svelte";

const jane: Person = { id: 1, display_name: "Jane Doe", first_name: "Jane", legal_name: null, aliases: [], member: true, links: [] };
const sam: Person = { id: 2, display_name: "Sam Doe", first_name: "Sam", legal_name: null, aliases: [], member: true, links: [] };
const flight = segment({ id: 1, locked_fields: ["terminal"], manage_url: "https://example.com/manage", links: { app: "https://example.com/manage", open: null, open_kind: null, boarding: null, boarding_by: null, directions: null, call: null },
  travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: null }, { id: 2, person_id: 2, name: "Sam Doe", seat: null }, { id: 3, person_id: null, name: "DOE/MIA MISS", seat: null }] });
const stay = segment({ id: 2, kind: "hotel", provider: "Marriott", origin: "Harbour Hotel", destination: null, start_local: "2026-11-21T15:00", start_zone: "Europe/London",
  end_local: "2026-11-27T10:00", end_zone: "Europe/London", confirmation: "H88231", details: { address: "1 Quay Street, London", phone: "+44 20 7946 0000" },
  links: { app: null, open: null, open_kind: null, boarding: null, boarding_by: null, directions: "https://www.google.com/maps/search/?api=1&query=1%20Quay%20Street%2C%20London", call: "tel:+442079460000" }, status: "changed", travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }] });
const delayed = { enabled: true, month: "2026-11", used: 3, limit: 400, paused: null, statuses: [{
  segment_id: 1, state: "delayed", origin: "JFK", destination: "LHR", dep_scheduled: "2026-11-20T19:00", dep_estimated: "2026-11-20T19:50",
  dep_actual: null, dep_zone: "America/New_York", dep_terminal: "7", dep_gate: "B24", arr_scheduled: "2026-11-21T07:10", arr_estimated: "2026-11-21T08:05",
  arr_actual: null, arr_zone: "Europe/London", arr_terminal: null, arr_gate: null, arr_baggage: null, dep_check_in: null, delay_minutes: 50, fetched_at: "2026-11-20T14:05:00+00:00" }] };
const open = (name: string | RegExp) => openBooking(userEvent, name);
const value = (dialog: HTMLElement, label: string) => [...dialog.querySelectorAll("dt")].find((d) => d.textContent?.trim() === label)?.nextElementSibling as HTMLElement;
const editBooking = async (name: string) => {
  const detail = await open(name);
  await editFrom(userEvent, detail!);
  await screen.findByRole("dialog", { name: "Edit this booking" });
};
const closeDetail = (detail: HTMLElement) => closeBooking(userEvent, detail);
const isCard = (li: Element) => li.classList.contains("pass") || li.hasAttribute("data-flight-card") || li.hasAttribute("data-booking-card");
let held: TripT;
let summary: TripSummaryT;
let loyalty: LoyaltyEntry[];

const numbers = (path: unknown) => (path === "/api/distance-unit" ? { distance_unit: "mi" } : String(path).endsWith("/summary") ? summary : undefined);

function serve() {
  vi.mocked(api).mockImplementation(async (path, opts) => {
    if (path.endsWith("/reveal")) return { number: "DEMO1234567" };
    if (path === "/api/people") return { people: [jane, sam] };
    if (path === "/api/loyalty") return { loyalty, programs: {} };
    if (path === "/api/distance-unit") return { distance_unit: "mi" };
    if (path.startsWith("/api/airports/")) { const code = path.split("/").pop() ?? ""; return { code, name: `${code} Airport`, city: { JFK: "New York", LHR: "London" }[code] ?? code, country: "", zone: "UTC" }; }
    if (path.endsWith("/summary")) return summary;
    if (path.startsWith("/api/segments/") && opts?.method === "DELETE") { held = { ...held, segments: held.segments.filter((s) => s.id !== 2) }; return { ok: true }; }
    if (path.startsWith("/api/segments/") && opts?.method === "POST") return flight;
    return held;
  });
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(Date.UTC(2026, 10, 16, 12));
  vi.mocked(api).mockReset();
  held = trip([flight, stay]);
  summary = { days: 7, nights: 6, distance_km: 5570.2, flight_km: 5570.2, road_km: 0, road_estimated: false, states: [], countries: ["United Kingdom", "United States"], photos: { total: 0, inferred: 0 }, kinds: { flight: 1, hotel: 1, car: 0, train: 0, cruise: 0, parking: 0, visit: 0 } };
  loyalty = [membership(), membership({ id: 12, kind: "hotel", program: "Marriott Bonvoy", masked: "••••8899" })];
  route.page = "trip"; route.sub = "1"; route.query = ""; location.hash = "#trip/1";
  heroFlight.leave = async () => { held = { ...held, end_date: "2026-12-31" }; cleanup(); vi.setSystemTime(Date.UTC(2026, 10, 22, 12)); render(TripPage); };
  serve();
});
afterEach(() => { app.state = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); flightStatus.list = null; delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView; });

describe("Trip", () => {
  it("shows a flight’s live status on its card and none on a stay", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(Date.UTC(2026, 10, 20, 14, 30));
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? delayed : answer(path, opts)) as never);
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    expect(await within(cards[0]).findByText("Delayed")).toBeInTheDocument();
    expect(within(cards[0]).getByRole("article")).toHaveAccessibleName(/^AA 101, .* to .*, delayed 50 minutes, now departs 7:50 pm$/);
    expect(within(cards[0]).getByText(/^50 min late/)).toBeInTheDocument();
    expect(within(cards[1]).queryByRole("article")).toBeNull();
    expect(within(cards[1]).queryByText(/Updated /)).toBeNull();
  });

  it("has no Details row on the hero card, whose tap opens the flight’s page", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(Date.UTC(2026, 10, 20, 14, 30));
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? delayed : answer(path, opts)) as never);
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    await within(cards[0]).findByText("Delayed");
    expect(within(cards[0]).queryByRole("button", { name: "Details" })).toBeNull();
    expect(cards[0].querySelector("[data-detail], [data-testid='booking-detail']")).toBeNull();
    expect(within(cards[0]).getByRole("link", { name: /, open live status$/ })).toHaveAttribute("href", "#trip/1/flight/1");
  });

  it("opens the flight’s live status view from its card, and from no other booking", async () => {
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    const link = await within(cards[0]).findByRole("link", { name: /, open live status$/ });
    expect(link).toHaveAttribute("href", "#trip/1/flight/1");
    expect(within(cards[1]).queryByRole("link", { name: /open live status/ })).toBeNull();
  });

  it("keeps the full flight card on the trip page, with no compact booking, progress bar or Home card beside it", async () => {
    render(TripPage);
    const list = await screen.findByTestId("trip-bookings");
    const cards = within(list).getAllByRole("listitem").filter(isCard);
    expect(within(cards[0]).getByRole("article")).toBeInTheDocument();
    expect(list.querySelector("[data-flight-booking], [data-flight-home], [data-flight-row]")).toBeNull();
    expect(within(list).queryByRole("progressbar", { name: "Flight progress" })).toBeNull();
    expect(screen.queryByRole("list", { name: "Flights today" })).toBeNull();
  });

  it("shows a changed single booking’s Changed chip in its opened booking", async () => {
    held = trip([{ ...flight, status: "changed" }, stay]);
    render(TripPage);
    const detail = (await open("JFK → LHR"))!;
    expect(within(detail).getByText("Changed")).toBeInTheDocument();
  });

  it("says when live updates are paused on the flight card, with no status stored for it", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(Date.UTC(2026, 10, 20, 14, 30));
    const answer = vi.mocked(api).getMockImplementation()!;
    const paused = { ...delayed, statuses: [], paused: { until: "2026-12-01T00:00:00+00:00", reason: "limit" } };
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? paused : answer(path, opts)) as never);
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    expect(await within(cards[0]).findByRole("status")).toHaveTextContent(/^Live updates paused until (Nov|Dec) \d+ \(monthly limit\)$/);
    expect(within(cards[1]).queryByRole("status")).toBeNull();
  });

  it("updates a flight’s card from the stored status on its own, without a reload", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(Date.UTC(2026, 10, 20, 23, 30));
    let found: unknown = { ...delayed, statuses: [] };
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? found : answer(path, opts)) as never);
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    await waitFor(() => expect(within(cards[0]).getByText(/Times from your booking/)).toBeInTheDocument());
    expect(within(cards[0]).queryByText(/Updated /)).toBeNull();
    found = { ...delayed, statuses: [{ ...delayed.statuses[0], fetched_at: "2026-11-20T23:29:00+00:00" }] };
    await vi.advanceTimersByTimeAsync(60_000);
    expect(await within(cards[0]).findByText("Delayed")).toBeInTheDocument();
    expect(vi.mocked(api).mock.calls.filter(([path]) => String(path).startsWith("/api/flight-status/"))).toEqual([]);
  });

  it("shows a stay’s brand logo on its card beside its kind icon, and never an airline’s on a flight, whose mark is Waypoint’s own", async () => {
    held = trip([{ ...flight, logo: "/api/segments/1/logo" }, { ...stay, logo: "/api/segments/2/logo" }]);
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    expect(cards[0].querySelector("img")).toBeNull();
    expect(cards[1].querySelector("img")?.getAttribute("src")).toBe("/api/segments/2/logo");
    expect(within(cards[1]).getByRole("img", { name: "stay" })).toBeInTheDocument();
  });

  describe("travellers", () => {
    const at = (s: ReturnType<typeof segment>) => `segment-${s.id}`;
    const car = segment({ id: 3, kind: "car", provider: "Local Cars", origin: "LHR", destination: null, confirmation: "C1", start_local: "2026-11-22T09:00", start_zone: "Europe/London",
      end_local: "2026-11-25T09:00", end_zone: "Europe/London", travelers: [{ id: 5, person_id: 1, name: "Jane Doe", seat: null }, { id: 6, person_id: 2, name: "Sam Doe", seat: null }] });
    const flightFor = segment({ id: 1, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: "31A" }, { id: 2, person_id: 2, name: "Sam Doe", seat: "31B" }] });
    const cardOf = async (s: ReturnType<typeof segment>) => (await screen.findByTestId("trip-bookings")).querySelector(`#${at(s)}`) as HTMLElement;

    beforeEach(() => { app.state = state({ person_id: 1 }); });

    it("lists the trip's people once at the top, without repeats", async () => {
      held = trip([flightFor, car, { ...stay, travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }] }]);
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(document.querySelectorAll("[data-trip-travellers]")).toHaveLength(1);
      expect(within(document.querySelector("[data-trip-travellers]") as HTMLElement).getByRole("img", { name: "Jane Doe, Sam Doe" })).toBeInTheDocument();
    });

    it("opens the people sheet from the avatars and from Trip options", async () => {
      held = trip([flightFor, car], { people: [1, 2] });
      render(TripPage);
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      await u.click(screen.getByRole("button", { name: "People on this trip: Jane Doe, Sam Doe" }));
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      expect(within(sheet).getByRole("button", { name: "Remove Sam Doe from this trip" })).toBeInTheDocument();
      await u.click(within(sheet).getByRole("button", { name: "Close" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      document.body.style.pointerEvents = "";
      await tripOptions(u, "People on this trip");
      expect(await screen.findByRole("dialog", { name: "People on this trip" })).toBeInTheDocument();
    });

    it("takes someone off the trip from the sheet, which then offers them to add again", async () => {
      held = trip([car], { people: [1, 2] });
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1" && opts?.method === "POST") { held = { ...held, people: (opts.body as { people: number[] }).people }; return held as never; }
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      await tripOptions(u, "People on this trip");
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      await u.click(within(sheet).getByRole("button", { name: "Remove Sam Doe from this trip" }));
      const confirm = await screen.findByRole("dialog", { name: "Remove Sam Doe from this trip?" });
      await u.click(within(confirm).getByRole("button", { name: "Remove" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1", { method: "POST", body: { people: [1] } }));
      expect(await within(sheet).findByRole("button", { name: "Add Sam Doe to this trip" })).toBeEnabled();
    });

    it("leaves the trip and says so when the viewer takes themselves off and can no longer see it", async () => {
      held = trip([car], { people: [1, 2] });
      const answer = vi.mocked(api).getMockImplementation()!;
      let gone = false;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1" && opts?.method === "POST") { gone = true; return { ...held, people: [2], segments: [] } as never; }
        if (path === "/api/trips/1" && gone) throw Object.assign(new Error("No such trip"), { status: 404 });
        return answer(path, opts) as never;
      });
      const onchanged = vi.fn();
      render(TripPage, { tripId: 1, onchanged });
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      await tripOptions(u, "People on this trip");
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      await u.click(within(sheet).getByRole("button", { name: "Remove Jane Doe from this trip" }));
      await u.click(within(await screen.findByRole("dialog", { name: "Remove Jane Doe from this trip?" })).getByRole("button", { name: "Remove" }));
      await waitFor(() => expect(onchanged).toHaveBeenCalled());
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "People on this trip" })).toBeNull());
      expect(toast.success).toHaveBeenCalledWith("You no longer see this trip");
    });

    it.each([["a network failure", new Error("Failed to fetch")], ["a server error", Object.assign(new Error("Something went wrong"), { status: 500 })]])("offers a retry and does not leave the trip after %s while checking access", async (_name, failure) => {
      held = trip([car], { people: [1, 2] });
      const answer = vi.mocked(api).getMockImplementation()!;
      let saved = false;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1" && opts?.method === "POST") { saved = true; return { ...held, people: [2], segments: [] } as never; }
        if (path === "/api/trips/1" && saved) { saved = false; throw failure; }
        return answer(path, opts) as never;
      });
      const onchanged = vi.fn();
      render(TripPage, { tripId: 1, onchanged });
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      await tripOptions(u, "People on this trip");
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      await u.click(within(sheet).getByRole("button", { name: "Remove Jane Doe from this trip" }));
      await u.click(within(await screen.findByRole("dialog", { name: "Remove Jane Doe from this trip?" })).getByRole("button", { name: "Remove" }));
      const retry = await screen.findByRole("button", { name: "Try again" });
      expect(onchanged).not.toHaveBeenCalled();
      expect(toast.success).not.toHaveBeenCalledWith("You no longer see this trip");
      document.body.style.pointerEvents = "";
      await u.click(retry);
      expect(await screen.findByTestId("trip-bookings")).toBeInTheDocument();
    });

    it.each([["succeeds", false], ["finds no trip", true]])("ignores the access check when it %s after the page moved to another trip", async (_name, refused) => {
      held = trip([car], { people: [1, 2] });
      const answer = vi.mocked(api).getMockImplementation()!;
      let settle: (v: unknown) => void = () => {};
      let saved = false;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1" && opts?.method === "POST") { saved = true; return { ...held, people: [2], segments: [] } as never; }
        if (path === "/api/trips/1" && saved) { saved = false; return new Promise((resolve, reject) => { settle = refused ? () => reject(Object.assign(new Error("No such trip"), { status: 404 })) : resolve; }) as never; }
        return answer(path, opts) as never;
      });
      const onchanged = vi.fn();
      const view = render(TripPage, { tripId: 1, onchanged });
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      await tripOptions(u, "People on this trip");
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      await u.click(within(sheet).getByRole("button", { name: "Remove Jane Doe from this trip" }));
      await u.click(within(await screen.findByRole("dialog", { name: "Remove Jane Doe from this trip?" })).getByRole("button", { name: "Remove" }));
      await waitFor(() => expect(saved).toBe(false));
      await view.rerender({ tripId: 2, onchanged });
      await screen.findByTestId("trip-bookings");
      settle({ ...held, id: 1, name: "Stale trip A" });
      await new Promise((r) => setTimeout(r, 20));
      expect(screen.queryByText("Stale trip A")).toBeNull();
      expect(onchanged).not.toHaveBeenCalled();
      expect(toast.success).not.toHaveBeenCalledWith("You no longer see this trip");
      expect(location.hash).toBe("#trip/1");
    });

    it("keeps a flight's travellers and seats", async () => {
      held = trip([flightFor, car]);
      render(TripPage);
      const card = await cardOf(flightFor);
      expect(card.querySelector("[data-seats]")).toHaveTextContent("Jane Doe31A");
      expect(card.querySelector("[data-seats]")).toHaveTextContent("Sam Doe31B");
    });

    it("keeps a booking-level seat that no traveller holds", async () => {
      const odd = segment({ id: 1, details: { seat: "99Z" }, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: "12A" }, { id: 2, person_id: 2, name: "Sam Doe", seat: null }] });
      held = trip([odd, car]);
      render(TripPage);
      const card = await cardOf(odd);
      expect(card).toHaveTextContent("99Z");
      expect(card.querySelector("[data-seats]")).toHaveTextContent("Jane Doe12A");
    });

    it("lists each seat beside its traveller, and in the card’s Seats fact", async () => {
      held = trip([flightFor, car]);
      render(TripPage);
      const card = await cardOf(flightFor);
      expect(within(card).getAllByText("Jane Doe")).toHaveLength(1);
      expect(card).not.toHaveTextContent("· Seat");
      expect(within(card).queryByRole("heading", { name: "Travellers" })).toBeNull();
      expect(card.querySelector("[data-seats]")).toHaveTextContent("Jane Doe31A");
      expect(card.querySelector("[data-seats]")).toHaveTextContent("Sam Doe31B");
      expect(card.querySelector("[data-facts]")).toHaveTextContent("Seats 31A, 31B");
    });

    it("never lists travellers on a rental car, whether it has the trip's full set or a smaller one", async () => {
      held = trip([flightFor, car]);
      const { unmount } = render(TripPage);
      let card = await cardOf(car);
      expect(within(card).queryByText("Travellers")).toBeNull();
      expect(card).not.toHaveTextContent("Sam Doe");
      unmount();
      held = trip([flightFor, { ...car, travelers: [car.travelers[1]] }]);
      render(TripPage);
      card = await cardOf(car);
      expect(within(card).queryByText("Travellers")).toBeNull();
      expect(card).not.toHaveTextContent("Sam Doe");
    });

    it("shows a hotel's loyalty number on its own line without the traveller list", async () => {
      loyalty = [membership({ id: 12, person_id: 1, kind: "hotel", program: "Marriott Bonvoy", masked: "••••821L" })];
      held = trip([flightFor, { ...stay, booked_by: 1, travelers: [
        { id: 4, person_id: 1, name: "Jane Doe", seat: null }, { id: 5, person_id: 2, name: "Sam Doe", seat: null }, { id: 6, person_id: null, name: "DOE/MIA MISS", seat: null }] }]);
      render(TripPage);
      await cardOf(stay);
      const card = (await open("Harbour Hotel"))!;
      expect(within(card).queryByText("Travellers")).toBeNull();
      expect(card).not.toHaveTextContent("Sam Doe");
      expect(card).not.toHaveTextContent("DOE/MIA MISS");
      const line = card.querySelector("[data-membership]")!;
      expect(line).toHaveTextContent("Marriott Bonvoy");
      expect(line).toHaveTextContent("••••821L");
      expect(card).not.toHaveTextContent("Jane Doe");
    });

    it("lists several loyalty numbers one per line under Loyalty, with no names, and no block without one", async () => {
      loyalty = [membership({ id: 12, person_id: 1, kind: "hotel", program: "Marriott Bonvoy", masked: "••••821L" }), membership({ id: 13, person_id: 2, kind: "hotel", program: "Marriott Bonvoy", masked: "••••5512" })];
      held = trip([flightFor, { ...stay, travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }, { id: 5, person_id: 2, name: "Sam Doe", seat: null }] }]);
      const { unmount } = render(TripPage);
      let card = (await open("Harbour Hotel"))!;
      expect(card.querySelectorAll("[data-membership] li")).toHaveLength(2);
      expect(within(card).getByText("Loyalty")).toBeInTheDocument();
      expect(card).not.toHaveTextContent("Sam Doe");
      expect(card).not.toHaveTextContent("Jane Doe");
      unmount();
      loyalty = [];
      document.body.style.pointerEvents = "";
      render(TripPage);
      card = (await open("Harbour Hotel"))!;
      expect(card.querySelector("[data-membership]")).toBeNull();
      expect(within(card).queryByText("Loyalty")).toBeNull();
    });

    it("leaves the line out for a trip only the viewer is on, and shows it for someone else", async () => {
      held = trip([segment({ id: 1, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: null }] })]);
      const { unmount } = render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(document.querySelector("[data-trip-travellers]")).toBeNull();
      unmount();
      app.state = state({ person_id: 2 });
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(within(document.querySelector("[data-trip-travellers]") as HTMLElement).getByRole("img", { name: "Jane Doe" })).toBeInTheDocument();
    });
  });

  describe("what the header and each booking put first", () => {
    it("has Edit and Trip options across the top, Add booking in the footer line, and Merge and Delete under Trip options", async () => {
      render(TripPage);
      const u = userEvent.setup();
      expect(await screen.findByRole("button", { name: "Edit trip details" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Add booking" }).closest("[data-trip-footer]")).toHaveTextContent("2 bookings");
      expect(screen.queryByRole("menuitem", { name: "Delete trip" })).toBeNull();
      await u.click(screen.getByRole("button", { name: "Trip options" }));
      expect(within(screen.getByRole("menu", { name: "Trip options" })).getAllByRole("menuitem").map((i) => i.textContent?.trim())).toEqual(["People on this trip", "Add a booking", "Merge another trip", "Delete trip"]);
      await u.click(screen.getByRole("menuitem", { name: "Add a booking" }));
      await waitFor(() => expect(document.querySelector("form")).not.toBeNull());
      expect(screen.queryByRole("button", { name: "Trip options" })).toBeNull();
    });

    it("lists a stay as a compact card with no confirmation code, cost, address or traveller, and keeps all of them behind its tap", async () => {
      held = trip([flight, { ...stay, has_email: true, price: { amount_minor: 31000, currency: "GBP", source: "manual" } }]);
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      const card = document.querySelector("[data-booking-card='hotel']") as HTMLElement;
      for (const hidden of ["H88231", "310", "Quay Street", "Jane Doe", "Loyalty", "Marriott Bonvoy"]) expect(card).not.toHaveTextContent(hidden);
      expect(card.querySelectorAll("dt")).toHaveLength(3);
      const detail = (await open("Harbour Hotel"))!;
      expect(within(detail).getByRole("button", { name: "Copy confirmation code H88231" })).toBeInTheDocument();
      expect(within(detail).getByRole("button", { name: /Copy address 1 Quay Street/ })).toBeInTheDocument();
      expect(within(detail).getByText(/£310\.00/)).toBeInTheDocument();
      expect(within(detail).getByRole("link", { name: "Directions" })).toBeInTheDocument();
      await openMore(userEvent, within(detail));
      expect(within(detail).getByRole("link", { name: "Call" })).toBeInTheDocument();
      expect(within(detail).getByRole("button", { name: "View email for Harbour Hotel" })).toBeInTheDocument();
    });

    it("keeps a stay's and a parking booking's recorded times, at their place, in the opened booking, and says when a time is not recorded", async () => {
      const lot = segment({ id: 6, kind: "parking", provider: "Example Parking", origin: "Example Long-Term Lot", destination: null, start_zone: "America/New_York", end_zone: "America/New_York",
        start_local: "2026-11-20T16:00", end_local: "2026-11-27T21:00", confirmation: "PK1234", details: {} });
      held = trip([{ ...stay, start_local: "2026-11-21T15:00", end_local: "2026-11-27T10:30" }, lot, { ...stay, id: 7, origin: "Quay Street Lodge", details: { time_unknown: "yes" } }]);
      render(TripPage);
      let detail = (await open("Harbour Hotel"))!;
      expect(value(detail, "Check-in")).toHaveTextContent("3:00 PM");
      expect(value(detail, "Check-out")).toHaveTextContent("10:30 AM");
      await closeDetail(detail);
      detail = (await open("Example Long-Term Lot"))!;
      expect(value(detail, "Entry")).toHaveTextContent("Fri, Nov 20 · 4:00 PM");
      expect(value(detail, "Exit")).toHaveTextContent("Fri, Nov 27 · 9:00 PM");
      await closeDetail(detail);
      detail = (await open("Quay Street Lodge"))!;
      expect(value(detail, "Check-in")).toHaveTextContent("time not recorded");
    });

    it("expands a booking card in place, one at a time, with focus staying on its button and no sheet", async () => {
      held = trip([flight, stay, segment({ id: 6, kind: "car", provider: "Local Cars", origin: "LHR", destination: null, confirmation: "C1", start_local: "2026-11-22T09:00", start_zone: "Europe/London", end_local: "2026-11-25T09:00", end_zone: "Europe/London" })]);
      render(TripPage);
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      const hotel = document.querySelector<HTMLElement>("#segment-2 button[data-booking]")!;
      const rental = document.querySelector<HTMLElement>("#segment-6 button[data-booking]")!;
      expect(hotel).toHaveAttribute("aria-expanded", "false");
      expect(hotel).not.toHaveAttribute("aria-haspopup");
      await u.click(hotel);
      expect(hotel).toHaveAttribute("aria-expanded", "true");
      expect(hotel).toHaveFocus();
      expect(screen.queryByRole("dialog")).toBeNull();
      const panel = document.getElementById(hotel.getAttribute("aria-controls")!)!;
      expect(within(panel).getByTestId("booking-detail")).toHaveTextContent("H88231");
      await u.click(rental);
      expect(rental).toHaveAttribute("aria-expanded", "true");
      expect(hotel).toHaveAttribute("aria-expanded", "false");
      expect(document.querySelectorAll("[data-testid=booking-detail]")).toHaveLength(1);
      await u.click(rental);
      expect(rental).toHaveAttribute("aria-expanded", "false");
      expect(document.querySelector("[data-testid=booking-detail]")).toBeNull();
    });

    it("keeps Edit and the More menu in the opened booking, with Move and Remove under More, and none on the card", async () => {
      render(TripPage);
      const u = userEvent.setup();
      await screen.findByTestId("trip-bookings");
      expect(screen.queryByRole("button", { name: "Edit Harbour Hotel" })).toBeNull();
      expect(screen.queryByRole("button", { name: "More options for Harbour Hotel" })).toBeNull();
      const detail = (await open("Harbour Hotel"))!;
      expect(within(detail).getByRole("button", { name: /^More options for/ })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Move Harbour Hotel" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Remove Harbour Hotel" })).toBeNull();
      await u.click(screen.getByRole("button", { name: "More options for Harbour Hotel" }));
      expect(screen.getByRole("button", { name: "Move Harbour Hotel" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Remove Harbour Hotel" })).toBeInTheDocument();
    });
  });

  describe("deleting a trip", () => {
    it("names the trip and how many bookings go with it, and does nothing until confirmed", async () => {
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Delete trip");
      const dialog = await topDialog();
      expect(dialog).toHaveTextContent(/Delete .*\?/);
      expect(dialog).toHaveTextContent("Its 2 bookings are removed too. This can’t be undone.");
      await u.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(api).not.toHaveBeenCalledWith("/api/trips/1", expect.objectContaining({ method: "DELETE" }));
    });

    it("says it in the singular for one booking", async () => {
      held = trip([flight]);
      render(TripPage);
      await tripOptions(userEvent, "Delete trip");
      expect(await topDialog()).toHaveTextContent("Its 1 booking is removed too.");
    });

    it("deletes the trip once confirmed and goes back to Trips", async () => {
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Delete trip");
      await u.click(within(await topDialog()).getByRole("button", { name: "Delete trip" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1", { method: "DELETE" }));
      await waitFor(() => expect(location.hash).toBe("#trips"));
    });

    it("goes back to Trips after a delete even with a rename half typed, without asking to discard it", async () => {
      render(TripPage);
      const u = userEvent.setup();
      await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
      await u.type(screen.getByLabelText("Name"), " again");
      await tripOptions(u, "Delete trip");
      await u.click(within(await topDialog()).getByRole("button", { name: "Delete trip" }));
      await waitFor(() => expect(route.page).toBe("trips"));
      expect(location.hash).toBe("#trips");
      expect(screen.queryByRole("dialog", { name: "Discard changes?" })).toBeNull();
    });

    it("keeps the dialog open when the delete fails", async () => {
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1" && opts?.method === "DELETE") throw new Error("No such trip");
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Delete trip");
      await u.click(within(await topDialog()).getByRole("button", { name: "Delete trip" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1", { method: "DELETE" }));
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
  });

  describe("moving bookings and merging trips", () => {
    const march = trip([segment({ id: 9, start_local: "2026-03-01T10:00", end_local: "2026-03-01T12:00" })], { id: 7, name: "Spring trip" });

    function withOthers() {
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips" && !opts) return { trips: [held, march] } as never;
        if (path === "/api/trips/1/merge") return { ...held, segments: [...held.segments, ...march.segments] } as never;
        if (path.endsWith("/move")) return march as never;
        return answer(path, opts) as never;
      });
    }

    it("merges another trip into this one, listing only the others", async () => {
      withOthers();
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Merge another trip");
      const dialog = await topDialog();
      const choose = await within(dialog).findByRole("combobox", { name: "Trip to merge in" });
      await waitFor(() => expect(within(choose).getAllByRole("option")).toHaveLength(2));
      expect(within(choose).getByRole("option", { name: /Spring trip/ })).toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: "Merge" })).toBeDisabled();
      await u.selectOptions(choose, "7");
      await u.click(within(dialog).getByRole("button", { name: "Merge" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1/merge", { method: "POST", body: { merge: 7 } }));
    });

    it("asks before merging among different people, then merges anyway", async () => {
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips/1/merge" && !(opts?.body as { confirm?: boolean }).confirm) {
          throw Object.assign(new Error("Merging these trips changes who sees what."), { status: 409, data: { see_booking: [{ id: 3, name: "Mia Doe" }], see_trip: [{ id: 2, name: "Sam Doe" }] } });
        }
        if (path === "/api/trips" && !opts) return { trips: [held, march] } as never;
        if (path === "/api/trips/1/merge") return { ...held, segments: [...held.segments, ...march.segments] } as never;
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Merge another trip");
      let dialog = await topDialog();
      const choose = await within(dialog).findByRole("combobox", { name: "Trip to merge in" });
      await waitFor(() => expect(within(choose).getByRole("option", { name: /Spring trip/ })).toBeInTheDocument());
      await u.selectOptions(choose, "7");
      await u.click(within(dialog).getByRole("button", { name: "Merge" }));
      dialog = await screen.findByRole("dialog", { name: "Merge them anyway?" });
      expect(dialog).toHaveTextContent("Will newly see this trip’s bookings: Mia Doe");
      expect(dialog).toHaveTextContent("Will newly see the other trip’s bookings: Sam Doe");
      expect(api).not.toHaveBeenCalledWith("/api/trips/1/merge", { method: "POST", body: { merge: 7, confirm: true } });
      await u.click(within(dialog).getByRole("button", { name: "Merge anyway" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1/merge", { method: "POST", body: { merge: 7, confirm: true } }));
    });

    it("lists the trips to merge newest first, undated ones last", async () => {
      const answer = vi.mocked(api).getMockImplementation()!;
      const named = (id: number, name: string, start_date: string | null) => ({ ...march, id, name, start_date, end_date: start_date });
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips" && !opts) return { trips: [named(2, "Oldest", "2024-01-05"), named(3, "Undated", null), named(4, "Newest", "2026-09-01"), named(5, "Middle", "2025-06-10")] } as never;
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await tripOptions(u, "Merge another trip");
      const choose = await within(await topDialog()).findByRole("combobox", { name: "Trip to merge in" });
      await waitFor(() => expect(within(choose).getAllByRole("option")).toHaveLength(5));
      const names = within(choose).getAllByRole("option").slice(1).map((o) => o.textContent?.split(" · ")[0]);
      expect(names).toEqual(["Newest", "Middle", "Oldest", "Undated"]);
    });

    it("offers a new trip of its own only when the trip has other bookings", async () => {
      held = trip([flight]);
      withOthers();
      render(TripPage);
      const u = userEvent.setup();
      await open("JFK → LHR");
      await bookingOptions(u, /^Move /);
      const choose = within(await topDialog()).getByRole("combobox", { name: "Move it to" });
      await waitFor(() => expect(within(choose).getByRole("option", { name: /Spring trip/ })).toBeInTheDocument());
      expect(within(choose).queryByRole("option", { name: "A new trip of its own" })).toBeNull();
    });

    it("moves a booking into another trip, or into a new one of its own", async () => {
      withOthers();
      render(TripPage);
      const u = userEvent.setup();
      await bookingOptions(u, "Move Harbour Hotel");
      let dialog = await topDialog();
      const choose = within(dialog).getByRole("combobox", { name: "Move it to" });
      expect(within(dialog).getByRole("button", { name: "Move" })).toBeDisabled();
      await waitFor(() => expect(within(choose).getByRole("option", { name: /Spring trip/ })).toBeInTheDocument());
      await u.selectOptions(choose, "7");
      await u.click(within(dialog).getByRole("button", { name: "Move" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/2/move", { method: "POST", body: { trip_id: 7 } }));
      expect(location.hash).toBe("#trip/7");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      await waitFor(() => expect(getComputedStyle(document.body).pointerEvents).not.toBe("none"));
      await bookingOptions(u, "Move Harbour Hotel");
      dialog = await topDialog();
      await u.selectOptions(within(dialog).getByRole("combobox", { name: "Move it to" }), "new");
      await u.click(within(dialog).getByRole("button", { name: "Move" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/2/move", { method: "POST", body: { trip_id: null } }));
    });

    it("lists the other trips newest first, without the one it is in", async () => {
      const older = trip([segment({ id: 10 })], { id: 5, name: "Older trip", start_date: "2026-01-10" });
      const sameDay = trip([segment({ id: 11 })], { id: 8, name: "Same day, later id", start_date: "2026-03-01" });
      const newest = trip([segment({ id: 12 })], { id: 3, name: "Newest trip", start_date: "2026-12-01" });
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path === "/api/trips" && !opts) return { trips: [older, held, march, newest, sameDay] } as never;
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await bookingOptions(u, "Move Harbour Hotel");
      const choose = within(await topDialog()).getByRole("combobox", { name: "Move it to" });
      await waitFor(() => expect(within(choose).getByRole("option", { name: /Newest trip/ })).toBeInTheDocument());
      const names = within(choose).getAllByRole("option").map((o) => o.textContent ?? "");
      expect(names.filter((n) => n.includes(" · ")).map((n) => n.split(" · ")[0])).toEqual(["Newest trip", "Same day, later id", "Spring trip", "Older trip"]);
      expect(names.some((n) => n.startsWith(held.name))).toBe(false);
    });

    it("asks before moving among different people, then moves anyway", async () => {
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => {
        if (path.endsWith("/move") && !(opts?.body as { confirm?: boolean }).confirm) {
          throw Object.assign(new Error("Moving this changes who sees what."), { status: 409, data: { see_booking: [{ id: 2, name: "Sam Doe" }], see_trip: [{ id: 3, name: "Mia Doe" }] } });
        }
        if (path === "/api/trips" && !opts) return { trips: [held, march] } as never;
        if (path.endsWith("/move")) return march as never;
        return answer(path, opts) as never;
      });
      render(TripPage);
      const u = userEvent.setup();
      await bookingOptions(u, "Move Harbour Hotel");
      let dialog = await topDialog();
      const choose = within(dialog).getByRole("combobox", { name: "Move it to" });
      await waitFor(() => expect(within(choose).getByRole("option", { name: /Spring trip/ })).toBeInTheDocument());
      await u.selectOptions(choose, "7");
      await u.click(within(dialog).getByRole("button", { name: "Move" }));
      dialog = await screen.findByRole("dialog", { name: "Move it anyway?" });
      expect(dialog).toHaveTextContent("Will newly see this booking: Sam Doe");
      expect(dialog).toHaveTextContent("Will newly see that trip: Mia Doe");
      expect(location.hash).not.toBe("#trip/7");
      await u.click(within(dialog).getByRole("button", { name: "Move anyway" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/2/move", { method: "POST", body: { trip_id: 7, confirm: true } }));
      expect(location.hash).toBe("#trip/7");
    });
  });

  it("opens the email a booking was made from, in place, and closes it again", async () => {
    held = trip([segment({ ...flight, has_email: true }), stay]);
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/segments/1/emails" ? { emails: [
      { subject: "Your itinerary: EX 410", sender_domain: "example-air.example", received: "2026-10-17", text: "Gate B12", html: "<p>Gate <b>B12</b></p>", truncated: false, original: true, images: 0 }] }
      : answer(path, opts)) as never);
    render(TripPage);
    await open("JFK → LHR");
    await openMore(userEvent);
    expect(screen.getAllByRole("button", { name: /email for/ })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: /View email for/ }));
    const region = await screen.findByRole("region", { name: /The email for/ });
    expect(await within(region).findByTestId("message-subject")).toHaveTextContent("Your itinerary: EX 410");
    expect(region).toHaveTextContent("example-air.example · sent 2026-10-17");
    expect(within(region).getByTestId("preview-html").shadowRoot?.innerHTML).toContain("<b>B12</b>");
    expect(vi.mocked(api)).toHaveBeenCalledWith("/api/segments/1/emails");
    await fromMore(userEvent, screen, /Hide email for/);
    expect(screen.queryByRole("region", { name: /The email for/ })).toBeNull();
  });

  it("says why an email couldn’t be opened, and when it is no longer kept", async () => {
    held = trip([segment({ ...flight, has_email: true }), stay]);
    const answer = vi.mocked(api).getMockImplementation()!;
    let emails: unknown = new Error("Waypoint is busy.");
    vi.mocked(api).mockImplementation(async (path, opts) => { if (path === "/api/segments/1/emails") { if (emails instanceof Error) throw emails; return emails as never; } return answer(path, opts) as never; });
    render(TripPage);
    await open("JFK → LHR");
    await fromMore(userEvent, screen, /View email for/);
    expect(await screen.findByRole("alert")).toHaveTextContent("Waypoint is busy.");
    await fromMore(userEvent, screen, /Hide email for/);
    emails = { emails: [] };
    await fromMore(userEvent, screen, /View email for/);
    expect(await screen.findByText("This email isn’t kept any more.")).toBeInTheDocument();
  });

  it("asks for a look at the times of a booking whose times couldn’t be settled, and only that one", async () => {
    held = trip([{ ...flight, check_times: true }, stay]);
    render(TripPage);
    const detail = (await open("JFK → LHR"))!;
    expect(within(detail).getByRole("note")).toHaveTextContent(/Check the times/);
    await closeDetail(detail);
    expect(within((await open("Harbour Hotel"))!).queryByRole("note")).toBeNull();
  });

  it("says what a newer email changed on a booking and what it left alone, and says nothing on another", async () => {
    held = trip([{ ...flight, email_update: { at: 1, updated: ["start_local", "end_local"], disagreed: ["start_zone"] } }, stay]);
    render(TripPage);
    const detail = (await open("JFK → LHR"))!;
    const notes = within(detail).getAllByRole("note");
    expect(notes[0]).toHaveTextContent("Updated from a newer email: the start and the end changed.");
    expect(notes[1]).toHaveTextContent(/A newer email disagreed with what you set for the start\./);
    await closeDetail(detail);
    expect(within((await open("Harbour Hotel"))!).queryByRole("note")).toBeNull();
  });

  it("shows a flight with no times by its day: “time not recorded” at both ends, and no live status", async () => {
    held = trip([segment({ id: 1, origin: "LAX", destination: "JFK", start_local: "2026-03-08T00:00", start_zone: "America/Los_Angeles",
      end_local: "2026-03-08T03:00", end_zone: "America/New_York", details: { flight_number: "DL 1002", time_unknown: "yes" } })], { end_date: "2999-01-01" });
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? delayed : answer(path, opts)) as never);
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    const card = document.querySelector("[data-booking-card='flight']") as HTMLElement;
    expect([...card.querySelectorAll("dd")].map((d) => d.textContent)).toEqual(["—", "DL 1002", "—"]);
    expect(within(card).queryByText(/12:00 AM|3:00 AM/)).toBeNull();
    expect(within(card).queryByTestId("flight-status")).toBeNull();
    expect(document.querySelector("article")).toBeNull();
    const detail = (await open(/LAX/))!;
    expect(within(detail).getAllByText(/time not recorded/)).toHaveLength(2);
    expect(within(detail).queryByText(/12:00 AM|3:00 AM/)).toBeNull();
  });

  it("shows an untimed hotel’s end day beside time not recorded, and a past trip’s dates with their year and no time not recorded", async () => {
    held = trip([
      segment({ id: 1, kind: "hotel", origin: "Harbour Hotel", destination: null, start_local: "2026-03-08T00:00", end_local: "2026-03-10T00:00", details: { time_unknown: "yes" } }),
      segment({ id: 2, kind: "visit", provider: null, origin: null, destination: "JP", start_local: "2005-03-10T00:00", end_local: "2005-03-29T00:00", details: { time_unknown: "yes" } }),
    ], { start_date: "2005-03-10", end_date: "2999-01-01" });
    render(TripPage);
    const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
    expect(cards[0]).toHaveTextContent(/Check-out\s*Mar 10/);
    expect(cards[1]).toHaveTextContent(/From\s*Mar 10, 2005\s*Days\s*19\s*To\s*Mar 29, 2005/);
    expect(cards[1]).not.toHaveTextContent("time not recorded");
    expect(cards[1]).not.toHaveTextContent("Time not recorded");
  });

  it("offers each booking’s actions, and no Wallet", async () => {
    render(TripPage);
    await screen.findByRole("heading", { name: "Trip to London" });
    await open("Harbour Hotel");
    const hotel = within(screen.getByRole("group", { name: /Actions for Harbour Hotel/ }));
    await openMore(userEvent, hotel);
    expect(hotel.getByRole("link", { name: "Directions" })).toHaveAttribute("href", "https://www.google.com/maps/search/?api=1&query=1%20Quay%20Street%2C%20London");
    expect(hotel.getByRole("link", { name: "Call" })).toHaveAttribute("href", "tel:+442079460000");
    expect(hotel.queryByRole("link", { name: "Manage booking" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Wallet" })).toBeNull();
  });

  it("labels a flight’s directions to its airport plain Directions, like every other booking’s", async () => {
    held = trip([{ ...flight, links: { ...flight.links, directions: "https://www.google.com/maps/search/?api=1&query=JFK%20Airport" } }]);
    render(TripPage);
    await open("JFK → LHR");
    const group = within(await screen.findByRole("group", { name: /Actions for JFK → LHR/ }));
    expect(group.getByRole("link", { name: "Directions" })).toHaveAttribute("href", "https://www.google.com/maps/search/?api=1&query=JFK%20Airport");
    expect(group.queryByRole("link", { name: /Directions to/ })).toBeNull();
  });

  it("offers a phone the vendor's app or website on a booking with no manage link, in the actions row and without a new tab", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)");
    held = trip([{ ...stay, links: { app: null, open: "https://www.example-vendor.example/", open_kind: "website", boarding: null, boarding_by: null, directions: null, call: null } }]);
    render(TripPage);
    await screen.findByRole("heading", { name: "Trip to London" });
    await open("Harbour Hotel");
    const site = screen.getAllByRole("link", { name: "Open website" });
    expect(site.length).toBeGreaterThan(0);
    for (const link of site) {
      expect(link).toHaveAttribute("href", "https://www.example-vendor.example/");
      expect(link).not.toHaveAttribute("target");
    }
    expect(screen.queryByRole("link", { name: "Open in app" })).toBeNull();
  });

  it("offers a computer no vendor link", async () => {
    held = trip([{ ...stay, links: { app: null, open: "https://www.example-vendor.example/", open_kind: "app", boarding: null, boarding_by: null, directions: null, call: null } }]);
    render(TripPage);
    await open("Harbour Hotel");
    expect(screen.queryByRole("link", { name: /Open website|Open in app/ })).toBeNull();
  });

  it("offers the provider's app, and no Wallet, on iOS", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)");
    render(TripPage);
    await open("JFK → LHR");
    expect(screen.queryByRole("link", { name: "Wallet" })).toBeNull();
    expect(screen.getAllByRole("link", { name: "Open in app" })[0]).toHaveAttribute("href", "https://example.com/manage");
  });

  it("keeps a cancelled booking’s manage link and drops its other actions", async () => {
    held = trip([{ ...stay, status: "cancelled", links: { app: "https://example.com/manage", open: null, open_kind: null, boarding: null, boarding_by: null, directions: "https://www.google.com/maps/search/?api=1&query=x", call: "tel:+442079460000" } }]);
    render(TripPage);
    await screen.findByRole("heading", { name: "Trip to London" });
    await open("Harbour Hotel");
    const group = within(screen.getByRole("group", { name: /Actions for Harbour Hotel/ }));
    expect(group.getByRole("link", { name: "Manage booking" })).toHaveAttribute("href", "https://example.com/manage");
    expect(group.queryByRole("link", { name: "Directions" })).toBeNull();
    expect(group.queryByRole("link", { name: "Call" })).toBeNull();
  });

  it("shows each booking with its local times, who is on it and the number each would use", async () => {
    render(TripPage);
    expect(await screen.findByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
    const cards = within(screen.getByTestId("trip-bookings")).getAllByRole("listitem", { name: "" }).filter(isCard);
    const first = within(cards[0]);
    expect(first.getByRole("heading", { name: "JFK → LHR" })).toBeInTheDocument();
    expect(cards[0].querySelector("[data-when='origin'] time")).toHaveTextContent("7:00 PM");
    expect(cards[0].querySelector("[data-when='destination'] time")).toHaveTextContent("7:10 AM");
    expect(first.queryByText("Edited by you")).toBeNull();
    expect(first.queryByRole("link", { name: "Manage booking" })).toBeNull();
    expect(first.queryByRole("button", { name: /American AAdvantage number/ })).toBeNull();
    expect(first.queryByText(/American AAdvantage/)).toBeNull();
    expect(first.queryByText(/••••4567/)).toBeNull();
    expect(first.queryByText(/number yet/)).toBeNull();
    expect(first.queryByRole("button", { name: "Copy confirmation code KQ7M2X" })).toBeNull();
    const flightDetail = (await open("JFK → LHR"))!;
    expect(within(flightDetail).getByRole("link", { name: "Manage booking" })).toHaveAttribute("href", "https://example.com/manage");
    expect(within(flightDetail).getByRole("button", { name: "Copy confirmation code KQ7M2X" })).toBeInTheDocument();
    expect(within(flightDetail).queryByText(/American AAdvantage/)).toBeNull();
    await closeDetail(flightDetail);
    const hotel = within(document.querySelector<HTMLElement>("[data-booking-card='hotel']")!);
    expect(hotel.getByText("Changed")).toBeInTheDocument();
    expect(hotel.queryByRole("button", { name: /Marriott Bonvoy number/ })).toBeNull();
    const detail = (await open("Harbour Hotel"))!;
    expect(within(detail).getByRole("button", { name: /^Show and copy Marriott Bonvoy number/ })).toHaveTextContent("••••8899");
  });

  it("reveals a number only when asked, copies it, and hides it again", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await open("Harbour Hotel");
    const button = await screen.findByRole("button", { name: /^Show and copy Marriott Bonvoy number/ });
    expect(api).not.toHaveBeenCalledWith(expect.stringContaining("/reveal"), expect.anything());
    await u.click(button);
    expect(await screen.findByRole("button", { name: /^Hide Marriott Bonvoy number/ })).toHaveTextContent("DEMO1234567");
    expect(await navigator.clipboard.readText()).toBe("DEMO1234567");
    await u.click(screen.getByRole("button", { name: /^Hide Marriott Bonvoy number/ }));
    expect(screen.getByRole("button", { name: /^Show and copy Marriott Bonvoy number/ })).toHaveTextContent("••••8899");
  });

  it("says a number can't be read with this key rather than showing nothing", async () => {
    loyalty = [membership({ id: 12, kind: "hotel", program: "Marriott Bonvoy", readable: false, masked: "••••" })];
    render(TripPage);
    await open("Harbour Hotel");
    expect(await screen.findByText(/Can’t be read with this key/)).toBeInTheDocument();
  });

  it("says there's no such trip for one that isn't yours or doesn't exist, and for an address without one", async () => {
    vi.mocked(api).mockRejectedValue(new Error("No such trip"));
    render(TripPage);
    expect(await screen.findByText("No such trip")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Trip to London" })).toBeNull();
  });

  it("doesn't let a slow earlier load put its trip on screen under a newer address", async () => {
    let release: (t: TripT) => void = () => {};
    const slow = new Promise<TripT>((r) => { release = r; });
    vi.mocked(api).mockImplementation(async (path) => {
      if (path === "/api/trips/1") return slow;
      if (path === "/api/trips/2") return trip([flight], { id: 2, name: "Trip to Auckland" });
      if (numbers(path)) return numbers(path) as never;
      return path === "/api/people" ? { people: [jane, sam] } : { loyalty, programs: {} };
    });
    render(TripPage);
    route.sub = "2";
    expect(await screen.findByRole("heading", { name: "Trip to Auckland" })).toBeInTheDocument();
    release(held);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("heading", { name: "Trip to London" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Trip to Auckland" })).toBeInTheDocument();
  });

  it("doesn't ask the server for a trip with no number in its address", async () => {
    route.sub = "";
    render(TripPage);
    expect(await screen.findByText("No such trip")).toBeInTheDocument();
    expect(api).not.toHaveBeenCalled();
  });

  it("doesn't leave the trip on screen looking current when a reload fails", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await screen.findByRole("heading", { name: "Trip to London" });
    await bookingOptions(u, "Remove Harbour Hotel");
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (opts?.method === "DELETE") return { ok: true };
      throw new Error("Waypoint is unreachable");
    });
    await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("Waypoint is unreachable")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Trip to London" })).toBeNull();
    serve();
    document.body.style.pointerEvents = "";
    await u.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
  });

  it("edits a booking, sending what's there with the change, and reloads", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    expect(screen.getByText(/a later email won’t put it back/)).toBeInTheDocument();
    expect(screen.getByLabelText("Terminal")).toHaveValue("8");
    await u.clear(screen.getByLabelText("Terminal"));
    await u.type(screen.getByLabelText("Terminal"), "7");
    await u.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", { method: "POST", body: expect.objectContaining({
      kind: "flight", origin: "JFK", details: { flight_number: "AA 101", terminal: "7" }, travelers: [{ person_id: 1, seat: null }, { person_id: 2, seat: null }, { person_id: null, name: "DOE/MIA MISS", seat: null }] }) }));
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
  });

  it("opens a booking's edit form in a sheet from its opened booking, at every width, and Cancel closes it", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("Harbour Hotel");
    const form = await screen.findByRole("dialog", { name: "Edit this booking" });
    expect(within(form).getByLabelText("Hotel name")).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: "Edit booking" })).toBeNull();
    await u.click(within(form).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("scrolls to the form and focuses its first field when Add booking is pressed in the footer", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(TripPage);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Add booking" }));
    const form = document.querySelector("form") as HTMLElement;
    expect(scroll).toHaveBeenCalledWith({ block: "nearest", behavior: "smooth" });
    expect(scroll.mock.contexts.some((c) => (c as HTMLElement).contains(form))).toBe(true);
    expect(form.contains(document.activeElement)).toBe(true);
  });

  it("still opens Add a booking at the top, above the cards", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Add booking" }));
    const bookings = screen.getByTestId("trip-bookings");
    expect(screen.getByRole("heading", { name: "Trip to London" }).compareDocumentPosition(bookings.previousElementSibling!)).toBeTruthy();
    expect(screen.queryByRole("listitem", { name: "Edit booking" })).toBeNull();
    expect(bookings.previousElementSibling?.querySelector("form")).not.toBeNull();
  });

  it("edits the name in the trip’s form, sending only the name, and shows the new name", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
    expect(screen.getByLabelText("Name")).toHaveValue("Trip to London");
    await u.clear(screen.getByLabelText("Name"));
    await u.type(screen.getByLabelText("Name"), "  Lisbon in spring ");
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/trips/1" && opts?.method === "POST" ? { ...held, name: (opts.body as { name: string }).name } : (numbers(path) ?? held)) as never);
    await u.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1", { method: "POST", body: { name: "Lisbon in spring" } }));
    expect(await screen.findByRole("heading", { name: "Lisbon in spring" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).toBeNull();
  });

  it("hides the trip’s saved notes while its form is open, and shows them again after Cancel", async () => {
    held = trip([flight, stay], { notes: "Pack light for the trip" });
    render(TripPage);
    const u = userEvent.setup();
    expect(await screen.findByText("Pack light for the trip")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Edit trip details" }));
    expect(screen.getByLabelText("Notes")).toHaveValue("Pack light for the trip");
    expect(screen.queryByText("Pack light for the trip")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("Pack light for the trip")).toBeInTheDocument();
  });

  it("edits the destination in the same form, sending only the destination, and shows the new one", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/trips/1" && opts?.method === "POST"
      ? { ...held, destination: "Colorado & Texas", destination_manual: true } : (numbers(path) ?? held)) as never);
    await u.type(screen.getByLabelText("Destination"), "Colorado & Texas");
    await u.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/trips/1", { method: "POST", body: { destination: "Colorado & Texas" } }));
    expect(await screen.findByText(/· Colorado & Texas/)).toBeInTheDocument();
  });

  it("won't save an empty trip name, says why when the server refuses, and Cancel keeps the old name", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
    await u.clear(screen.getByLabelText("Name"));
    await u.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a name for the trip");
    expect(vi.mocked(api).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
    await u.type(screen.getByLabelText("Name"), "Nope");
    vi.mocked(api).mockImplementation(async (path, opts) => { if (opts?.method === "POST") throw new Error("The name is too long"); return numbers(path) ?? held; });
    await u.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The name is too long");
    expect(screen.getByLabelText("Name")).toHaveValue("Nope");
    await u.click(screen.getByRole("button", { name: "Cancel" }));
    await u.click(await screen.findByRole("button", { name: "Discard changes" }));
    expect(await screen.findByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
  });

  it("explains a slip in the edit form without sending it, and keeps what was typed", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    await u.clear(screen.getByLabelText(/From \(airport\)/));
    await u.type(screen.getByLabelText(/From \(airport\)/), "N1");
    await u.type(screen.getByLabelText("Seat of Jane Doe"), "12A");
    await u.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Choose the airport it leaves from/)).toBeInTheDocument();
    expect(api).not.toHaveBeenCalledWith("/api/segments/1", expect.anything());
    expect(screen.getByLabelText("Seat of Jane Doe")).toHaveValue("12A");
  });

  it("keeps what was typed and says why when a save fails", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    await u.type(screen.getByLabelText("Seat of Jane Doe"), "12A");
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (opts?.method === "POST") throw new Error("Someone on this isn’t in People");
      return numbers(path) ?? held;
    });
    await u.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone on this isn’t in People");
    expect(screen.getByLabelText("Seat of Jane Doe")).toHaveValue("12A");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("adds a booking to this trip", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Add booking" }));
    await u.selectOptions(screen.getByLabelText("What is it"), "Hotel");
    await u.type(screen.getByLabelText("Hotel name"), "Harbour Hotel");
    await u.type(screen.getByLabelText(/^Check-in/), "2026-11-21T15:00");
    await u.type(screen.getByLabelText(/^Check-out/), "2026-11-27T10:00");
    await u.click(screen.getByRole("button", { name: "Set the time zone by hand" }));
    await chooseZone(screen.getByLabelText(/^Time zone/), "Europe/London");
    expect(screen.queryByLabelText("Sam Doe")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Add booking" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments", { method: "POST", body: expect.objectContaining({
      trip_id: 1, kind: "hotel", origin: "Harbour Hotel", start_zone: "Europe/London" }) }));
    expect(vi.mocked(api).mock.calls.find((c) => c[0] === "/api/segments")?.[1]?.body).not.toHaveProperty("travelers");
  });

  it("doesn't show a stay's time zone on its card", async () => {
    render(TripPage);
    await screen.findByRole("heading", { name: "Trip to London" });
    expect(screen.queryByTestId("stay-zone")).toBeNull();
    expect(screen.queryByText("Time zone")).toBeNull();
    expect(screen.queryAllByText(/Europe\/London|Europe London/).filter((e) => !e.classList.contains("sr-only"))).toEqual([]);
  });

  it("asks a stay for one time zone, and says it can be worked out from the address", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Add booking" }));
    await u.selectOptions(screen.getByLabelText("What is it"), "Hotel");
    expect(screen.queryByLabelText(/Time zone at the end/)).toBeNull();
    expect(screen.queryByText(/Leave this empty to work it out from the address/)).toBeNull();
    await u.selectOptions(screen.getByLabelText("What is it"), "Car rental");
    await u.click(screen.getByRole("button", { name: "Set the time zone by hand" }));
    expect(screen.getByLabelText(/Time zone at the end/)).toBeInTheDocument();
  });

  it("adds a parking booking with its lot, entry, exit and details to this trip", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Add booking" }));
    await u.selectOptions(screen.getByLabelText("What is it"), "Parking");
    expect(screen.queryByLabelText(/Time zone at the end/)).toBeNull();
    expect(screen.queryByText(/Entry and exit are both at the lot/)).toBeNull();
    await u.type(screen.getByLabelText("Lot name"), "Example Long-Term Lot");
    await u.type(screen.getByLabelText(/^Entry/), "2026-11-20T16:00");
    await u.type(screen.getByLabelText(/^Exit/), "2026-11-27T21:00");
    await u.click(screen.getByRole("button", { name: "Set the time zone by hand" }));
    await chooseZone(screen.getByLabelText(/^Time zone/), "America/New_York");
    await u.type(screen.getByLabelText("Space type (covered, economy, valet)"), "Covered");
    await u.type(screen.getByLabelText("Vehicle (make and colour)"), "Blue hatchback");
    expect(screen.queryByLabelText("Sam Doe")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Add booking" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments", { method: "POST", body: expect.objectContaining({
      trip_id: 1, kind: "parking", origin: "Example Long-Term Lot", start_zone: "America/New_York", details: { space_type: "Covered", vehicle: "Blue hatchback" } }) }));
    expect(vi.mocked(api).mock.calls.find((c) => c[0] === "/api/segments")?.[1]?.body).not.toHaveProperty("travelers");
  });

  describe("a parking booking", () => {
    const lot = segment({ id: 6, kind: "parking", provider: "Example Parking", origin: "Example Long-Term Lot", destination: null, start_zone: "America/New_York", end_zone: "America/New_York",
      start_local: "2026-11-20T16:00", end_local: "2026-11-27T21:00", confirmation: "PK1234", details: { space_type: "Covered", address: "1 Terminal Road\nJamaica, NY", vehicle: "Blue hatchback" },
      links: { app: null, open: null, open_kind: null, boarding: null, boarding_by: null, directions: "https://www.google.com/maps/search/?api=1&query=1%20Terminal%20Road%20Jamaica%2C%20NY", call: null } });

    it("leads with the lot, shows Entry and Exit at the lot’s times, its address, details and a Directions button", async () => {
      held = trip([lot]);
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      const card = document.querySelector("[data-booking-card='parking']") as HTMLElement;
      expect(within(card).getByText("Entry")).toBeInTheDocument();
      expect(within(card).getByText("Days")).toBeInTheDocument();
      expect(within(card).getByText("Exit")).toBeInTheDocument();
      expect(within(card).getByText("4:00 PM")).toBeInTheDocument();
      expect(card).not.toHaveTextContent(/Covered|Blue hatchback|Terminal Road|PK1234/);
      const detail = (await open("Example Long-Term Lot"))!;
      expect(within(detail).getByText("Covered")).toBeInTheDocument();
      expect(within(detail).getByText("Blue hatchback")).toBeInTheDocument();
      expect(within(detail).getByText("Address")).toBeInTheDocument();
      expect(screen.queryByTestId("stay-zone")).toBeNull();
      expect(screen.getByRole("link", { name: "Directions" })).toHaveAttribute("href", lot.links.directions!);
    });

    it("edits the lot and keeps the details it does not show", async () => {
      held = trip([{ ...lot, details: { ...lot.details, time_unknown: "no" } }]);
      const u = userEvent.setup();
      render(TripPage);
      await editBooking("Example Long-Term Lot");
      expect(screen.getByLabelText("Lot name")).toHaveValue("Example Long-Term Lot");
      expect(screen.getByLabelText("Space type (covered, economy, valet)")).toHaveValue("Covered");
      await u.clear(screen.getByLabelText("Space type (covered, economy, valet)"));
      await u.type(screen.getByLabelText("Space type (covered, economy, valet)"), "Valet");
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/6", { method: "POST", body: expect.objectContaining({
        kind: "parking", origin: "Example Long-Term Lot", start_zone: "America/New_York", details: expect.objectContaining({ space_type: "Valet", vehicle: "Blue hatchback" }) }) }));
    });

    it("offers adding an address when there is none", async () => {
      held = trip([{ ...lot, details: {}, links: { ...lot.links, directions: null } }]);
      render(TripPage);
      await open("Example Long-Term Lot");
      expect(await screen.findByRole("button", { name: "Add address to Example Long-Term Lot" })).toBeInTheDocument();
    });
  });

  it("removes a booking after asking", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await bookingOptions(u, "Remove Harbour Hotel");
    await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/2", { method: "DELETE" }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Harbour Hotel" })).toBeNull());
  });

  describe("a flight on two bookings", () => {
    const sams = segment({ id: 5, confirmation: "BBBBBB", details: { flight_number: "AA0101" }, manage_url: "https://example.com/manage/b",
      links: { app: "https://example.com/manage/b", open: null, open_kind: null, boarding: null, boarding_by: null, directions: null, call: null }, travelers: [{ id: 9, person_id: 2, name: "Sam Doe", seat: null }] });
    beforeEach(() => { held = trip([flight, sams, stay]); });

    it("is one card for the flight, with each booking’s code, manage link, Edit and Remove in its opened booking", async () => {
      render(TripPage);
      const list = await screen.findByTestId("trip-bookings");
      const cards = within(list).getAllByRole("listitem").filter(isCard);
      expect(cards).toHaveLength(2);
      expect(within(cards[0]).getAllByRole("heading", { name: "JFK → LHR" })).toHaveLength(1);
      expect(within(cards[0]).queryByText("Times differ between bookings")).toBeNull();
      expect(within(cards[0]).queryByRole("heading", { name: "Travellers" })).toBeNull();
      const detail = (await open("JFK → LHR"))!;
      expect(within(detail).getByRole("button", { name: "Copy confirmation code KQ7M2X" })).toBeInTheDocument();
      expect(within(detail).getByRole("button", { name: "Copy confirmation code BBBBBB" })).toBeInTheDocument();
      expect(within(detail).getAllByRole("link", { name: /Manage booking|Open in app/ }).map((l) => l.getAttribute("href"))).toContain("https://example.com/manage/b");
      expect(within(detail).queryByText("Times differ between bookings")).toBeNull();
      for (const code of ["KQ7M2X", "BBBBBB"]) {
        await userEvent.click(within(detail).getByRole("button", { name: `More options for JFK → LHR booking ${code}` }));
        expect(screen.getByRole("button", { name: `Edit JFK → LHR booking ${code}` })).toBeInTheDocument();
        expect(screen.getByRole("button", { name: `Remove JFK → LHR booking ${code}` })).toBeInTheDocument();
        await userEvent.click(within(detail).getByRole("button", { name: `More options for JFK → LHR booking ${code}` }));
      }
    });

    it("keeps each booking’s actions in a group named for its confirmation code", async () => {
      held = trip([{ ...flight, has_email: true }, { ...sams, has_email: true }, stay]);
      render(TripPage);
      const detail = (await open("JFK → LHR"))!;
      for (const code of ["KQ7M2X", "BBBBBB"]) {
        const group = within(detail).getByRole("group", { name: `Actions for JFK → LHR booking ${code}` });
        await openMore(userEvent, within(group));
        expect(within(group).getByRole("button", { name: `View email for JFK → LHR booking ${code}` })).toBeInTheDocument();
        expect(group.previousElementSibling).toHaveTextContent(`Booking ${code}`);
      }
    });

    it("removes the one booking whose Remove was pressed, and keeps the flight", async () => {
      render(TripPage);
      const u = userEvent.setup();
      await open("JFK → LHR");
      await u.click(screen.getByRole("button", { name: "More options for JFK → LHR booking BBBBBB" }));
      await u.click(screen.getByRole("button", { name: "Remove JFK → LHR booking BBBBBB" }));
      await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/5", { method: "DELETE" }));
      expect(api).not.toHaveBeenCalledWith("/api/segments/1", expect.anything());
    });

    it("says when the bookings disagree on the times, and shows each booking’s own rather than picking one", async () => {
      held = trip([flight, { ...sams, start_local: "2026-11-20T21:30" }, stay]);
      render(TripPage);
      const detail = (await open("JFK → LHR"))!;
      expect(within(detail).getByText("Times differ between bookings")).toBeInTheDocument();
      expect(detail).toHaveTextContent(/9:30 PM/);
      expect(detail).toHaveTextContent(/7:00 PM/);
      expect(within(detail).getAllByText("Departs")).toHaveLength(2);
      const labels = [...detail.querySelectorAll("dt")].map((d) => d.textContent?.trim());
      const first = labels.indexOf("Booking");
      expect(labels.filter((l) => l === "Booking")).toHaveLength(2);
      expect(labels.slice(first, first + 3)).toEqual(["Booking", "Departs", "Arrives"]);
      const codes = [...detail.querySelectorAll("dt")].filter((d) => d.textContent?.trim() === "Booking").map((d) => d.nextElementSibling?.textContent?.trim());
      expect(codes).toEqual(["KQ7M2X", "BBBBBB"]);
    });
  });

  describe("a seat for each traveller", () => {
    it("shows each traveller's seat beside their name, and nothing for one without", async () => {
      held = trip([{ ...flight, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: "31A" }, { id: 2, person_id: 2, name: "Sam Doe", seat: "31B" }, { id: 3, person_id: null, name: "DOE/MIA MISS", seat: null }] }]);
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      const who = within(document.querySelector("[data-seats]") as HTMLElement);
      expect(who.getByText("Jane Doe").closest("li")).toHaveTextContent("Jane Doe31A");
      expect(who.getByText("Sam Doe").closest("li")).toHaveTextContent("Sam Doe31B");
      expect(who.getByText("DOE/MIA MISS").closest("li")).toHaveTextContent(/^DMDOE\/MIA MISSNot matched to a person in People$/);
    });

    it("has a seat field for each ticked traveller, and sends them", async () => {
      const u = userEvent.setup();
      render(TripPage);
      await editBooking("JFK → LHR");
      expect(screen.queryAllByLabelText("Seat").map((e) => e.getAttribute("aria-label"))).toEqual(["Seat of Jane Doe", "Seat of Sam Doe", "Seat of DOE/MIA MISS"]);
      await u.type(screen.getByLabelText("Seat of Jane Doe"), "31A");
      await u.type(screen.getByLabelText("Seat of Sam Doe"), " 31B ");
      await u.type(screen.getByLabelText("Seat of DOE/MIA MISS"), "32A");
      await u.click(screen.getByRole("checkbox", { name: "Sam Doe" }));
      expect(screen.queryByLabelText("Seat of Sam Doe")).toBeNull();
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", { method: "POST", body: expect.objectContaining({
        travelers: [{ person_id: 1, seat: "31A" }, { person_id: null, name: "DOE/MIA MISS", seat: "32A" }] }) }));
    });

    it("moves a seat entered on the booking onto its one traveller", async () => {
      held = trip([{ ...flight, details: { flight_number: "AA 101", seat: "14C" }, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: null }] }]);
      const u = userEvent.setup();
      render(TripPage);
      await editBooking("JFK → LHR");
      expect(screen.getByLabelText("Seat of Jane Doe")).toHaveValue("14C");
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", { method: "POST", body: expect.objectContaining({
        details: { flight_number: "AA 101" }, travelers: [{ person_id: 1, seat: "14C" }] }) }));
    });

    it("gives a hotel guest no seat field", async () => {
      held = trip([stay]);
      render(TripPage);
      await editBooking("Harbour Hotel");
      expect(screen.queryByLabelText(/^Seat/)).toBeNull();
    });
  });

  it("says nothing about travellers or missing numbers on a hotel with no loyalty number to show", async () => {
    loyalty = [];
    held = trip([{ ...stay, booked_by: 1, travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }, { id: 5, person_id: 2, name: "Sam Doe", seat: null }, { id: 6, person_id: null, name: "DOE/MIA MISS", seat: null }] }]);
    render(TripPage);
    await screen.findByRole("heading", { name: "Trip to London" });
    expect(screen.queryByText(/number yet/)).toBeNull();
    expect(screen.queryByText(/Not matched to a person/)).toBeNull();
    expect(screen.queryByText("Sam Doe")).toBeNull();
  });

  describe("a link to one booking", () => {
    it("scrolls to that booking’s card and marks it, and leaves the others alone", async () => {
      const scroll = vi.fn();
      Element.prototype.scrollIntoView = scroll;
      route.query = "segment=2";
      render(TripPage);
      const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
      expect(cards.map((c) => c.id)).toEqual(["segment-1", "segment-2"]);
      await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1));
      expect(scroll.mock.contexts[0]).toBe(cards[1]);
      expect(cards[1]).toHaveClass("ring-2");
      expect(cards[0]).not.toHaveClass("ring-2");
      const card = cards[1].querySelector("button[data-booking]")!;
      await waitFor(() => expect(card).toHaveAttribute("aria-expanded", "true"));
      expect(within(cards[1]).getByTestId("booking-detail")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("scrolls to a flight that is the hero card, by its own id, which has no detail row to open", async () => {
      const scroll = vi.fn();
      Element.prototype.scrollIntoView = scroll;
      route.query = "segment=1";
      render(TripPage);
      const hero = (await screen.findByRole("list", { name: "Next up" })).querySelector("#segment-1");
      await waitFor(() => expect(scroll.mock.contexts[0]).toBe(hero));
      expect(hero!.querySelector("[data-detail]")).toBeNull();
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("does nothing for a booking that isn’t on the trip, or without a link to one", async () => {
      const scroll = vi.fn();
      Element.prototype.scrollIntoView = scroll;
      route.query = "segment=99";
      const { unmount } = render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      route.query = "";
      unmount();
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      expect(scroll).not.toHaveBeenCalled();
    });
  });

  describe("a stay’s address", () => {
    it("shows it as written, copies it on a tap, and Directions uses it", async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
      held = trip([{ ...stay, details: { address: "1 Quay Street\nLondon E1 0AA" } }]);
      render(TripPage);
      await open("Harbour Hotel");
      await userEvent.click(await screen.findByRole("button", { name: /Copy address 1 Quay Street/ }));
      expect(writeText).toHaveBeenCalledWith("1 Quay Street\nLondon E1 0AA");
      expect(screen.queryByRole("button", { name: /Add address/ })).toBeNull();
      expect(screen.getByRole("link", { name: "Directions" })).toHaveAttribute("href", stay.links.directions!);
    });

    it("offers other maps from its menu, and for a cancelled stay only copies the address", async () => {
      Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockResolvedValue(undefined) }, configurable: true });
      held = trip([{ ...stay, details: { address: "1 Quay Street\nLondon E1 0AA" } }]);
      const first = render(TripPage);
      const detail = (await open("Harbour Hotel"))!;
      await fromMore(userEvent, within(detail), /Directions in other apps/);
      expect(await screen.findByRole("link", { name: "Google Maps" })).toBeTruthy();
      first.unmount();
      document.body.style.pointerEvents = "";
      held = trip([{ ...stay, status: "cancelled", details: { address: "1 Quay Street\nLondon E1 0AA" } }]);
      render(TripPage);
      await open("Harbour Hotel");
      await userEvent.click(await screen.findByRole("button", { name: /Copy address 1 Quay Street/ }));
      expect(screen.queryByRole("link", { name: "Google Maps" })).toBeNull();
      expect(screen.queryByRole("button", { name: /Directions in other apps/ })).toBeNull();
    });

    it("shows no address line for a rental whose address is its pick-up, and never offers Add address for it", async () => {
      const car = segment({ id: 5, kind: "car", provider: "Local Cars", origin: "Example Rental", destination: "Example Rental", confirmation: "C9", start_local: "2026-11-22T09:00",
        start_zone: "Europe/London", end_local: "2026-11-25T09:00", end_zone: "Europe/London", details: { address: "Example Rental" } });
      held = trip([flight, car]);
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      expect(screen.queryByText("Pick-up address")).toBeNull();
      expect(screen.queryByRole("button", { name: /Add address/ })).toBeNull();
    });

    it("shows a rental's address line when it differs from its pick-up", async () => {
      const car = segment({ id: 5, kind: "car", provider: "Local Cars", origin: "Example Rental", destination: "Example Rental", confirmation: "C9", start_local: "2026-11-22T09:00",
        start_zone: "Europe/London", end_local: "2026-11-25T09:00", end_zone: "Europe/London", details: { address: "1 Rental Way, Bristol BS48 3DY" } });
      held = trip([flight, car]);
      render(TripPage);
      await open("Local Cars");
      expect((await screen.findAllByText("Pick-up address")).length).toBeGreaterThan(0);
      expect(screen.getByRole("button", { name: /Copy address 1 Rental Way/ })).toBeInTheDocument();
    });

    it("offers Add address only when there is none, and opens the form at the address field", async () => {
      held = trip([flight, { ...stay, details: {}, links: { app: null, open: null, open_kind: null, boarding: null, boarding_by: null, directions: "https://www.google.com/maps/search/?api=1&query=Harbour%20Hotel", call: null } }]);
      const u = userEvent.setup();
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      await open("Harbour Hotel");
      expect(screen.getAllByRole("button", { name: /Add address/ })).toHaveLength(1);
      await u.click(await screen.findByRole("button", { name: "Add address to Harbour Hotel" }));
      const field = await screen.findByLabelText("Address");
      expect(field.tagName).toBe("TEXTAREA");
      expect(field).toHaveFocus();
    });

    it("saves an address typed in the form, trimmed, with its lines", async () => {
      held = trip([{ ...stay, details: {} }]);
      const u = userEvent.setup();
      render(TripPage);
      await open("Harbour Hotel");
      await u.click(await screen.findByRole("button", { name: "Add address to Harbour Hotel" }));
      await u.type(await screen.findByLabelText("Address"), "  7 Mill Lane{Enter}London N1 1AA ");
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      const post = vi.mocked(api).mock.calls.find(([path, o]) => path === "/api/segments/2" && o?.method === "POST")!;
      expect((post[1] as { body: { details: Record<string, string> } }).body.details.address).toBe("7 Mill Lane\nLondon N1 1AA");
    });
  });

  describe("View email on the row of action buttons", () => {
    const emailed = { emails: [{ subject: "Your stay", sender_domain: "example-hotel.example", received: "2026-11-01", text: "Check in at 3", html: null, truncated: false }] };

    it("keeps Directions in the row, with Call and View email in its menu", async () => {
      held = trip([{ ...stay, has_email: true }]);
      render(TripPage);
      await open("Harbour Hotel");
      const group = await screen.findByRole("group", { name: /Actions for Harbour Hotel/ });
      expect(group).toHaveClass("flex", "flex-wrap");
      expect(Array.from(group.querySelectorAll(":scope > a, :scope > button"), (el) => el.textContent?.trim())).toEqual(["Directions"]);
      await openMore(userEvent, within(group));
      expect(Array.from(within(group).getByRole("group", { name: /More options for/ }).querySelectorAll("a, button"), (el) => el.textContent?.trim())).toEqual(["Call", "Directions in other apps", "View email", "Edit", "Move", "Remove"]);
    });

    it("offers View email from the menu when the booking has no action links", async () => {
      held = trip([{ ...stay, has_email: true, links: { app: null, open: null, open_kind: null, boarding: null, boarding_by: null, directions: null, call: null } }]);
      render(TripPage);
      await open("Harbour Hotel");
      await openMore(userEvent);
      expect(await screen.findByRole("button", { name: "View email for Harbour Hotel" })).toHaveTextContent("View email");
      expect(screen.queryByRole("link", { name: "Directions" })).toBeNull();
    });

    it("opens the email below the whole row of buttons, and the buttons stay where they are", async () => {
      held = trip([{ ...stay, has_email: true }]);
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/segments/2/emails" ? emailed : answer(path, opts)) as never);
      render(TripPage);
      await open("Harbour Hotel");
      const group = await screen.findByRole("group", { name: /Actions for Harbour Hotel/ });
      await fromMore(userEvent, within(group), "View email for Harbour Hotel");
      const region = await screen.findByRole("region", { name: "The email for Harbour Hotel" });
      expect(group.contains(region)).toBe(false);
      expect(group.compareDocumentPosition(region) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(within(region).getByTestId("message-subject")).toHaveTextContent("Your stay");
      expect(within(group).getByRole("link", { name: "Directions" })).toHaveAttribute("href", stay.links.directions!);
      await openMore(userEvent, within(group));
      expect(within(group).getByRole("link", { name: "Call" })).toHaveAttribute("href", stay.links.call!);
      expect(within(group).getByRole("button", { name: "Hide email for Harbour Hotel" })).toBeInTheDocument();
    });
  });

  describe("a cruise", () => {
    const ship = segment({ id: 5, kind: "cruise", provider: "Example Cruise Line", origin: "Miami", destination: "Miami", start_zone: "America/New_York", end_zone: "America/New_York",
      start_local: "2026-03-01T16:30", end_local: "2026-03-08T07:00", confirmation: "CR48210", details: { ship: "Example Voyager", room: "9214", address: "1 Port Boulevard\nMiami" },
      links: { app: null, open: null, open_kind: null, boarding: null, boarding_by: null, directions: "https://www.google.com/maps/search/?api=1&query=1%20Port%20Boulevard%20Miami", call: null },
      itinerary: [{ name: "Nassau", zone: "America/Nassau", arrive_local: "2026-03-02T08:00", depart_local: "2026-03-02T17:00" },
                  { name: "Cozumel", zone: "America/Cancun", arrive_local: null, depart_local: null }],
      days: [
        { day: 1, date: "2026-03-01", sea: false, stops: [{ name: "Miami", zone: "America/New_York", arrive_local: null, depart_local: "2026-03-01T16:30", recorded: true }] },
        { day: 2, date: "2026-03-02", sea: false, stops: [{ name: "Nassau", zone: "America/Nassau", arrive_local: "2026-03-02T08:00", depart_local: "2026-03-02T17:00", recorded: true }] },
        { day: 3, date: "2026-03-03", sea: true, stops: [] },
        { day: 4, date: "2026-03-04", sea: false, stops: [{ name: "Cozumel", zone: "America/Cancun", arrive_local: null, depart_local: null, recorded: false }] },
        { day: 5, date: "2026-03-05", sea: false, stops: [{ name: "Miami", zone: "America/New_York", arrive_local: "2026-03-05T07:00", depart_local: null, recorded: true }] }] });

    it("lists its ports of call with their local times, its terminal address, and Directions to it", async () => {
      held = trip([ship], { end_date: "2999-01-01" });
      render(TripPage);
      const detail = (await open("Example Voyager"))!;
      const days = (await screen.findByText("Itinerary")).closest("[data-itinerary]") as HTMLElement;
      const rows = within(days).getAllByRole("listitem");
      expect(rows).toHaveLength(5);
      expect(rows[0]).toHaveTextContent(/Day 1 · Sun, Mar 1\s*Miami\s*leaves .*4:30 PM/);
      expect(rows[1]).toHaveTextContent(/Day 2 · Mon, Mar 2\s*Nassau\s*arrives .*8:00 AM.*leaves .*5:00 PM/);
      expect(rows[2]).toHaveTextContent(/Day 3 · Tue, Mar 3\s*Sea day$/);
      expect(rows[3]).toHaveTextContent(/Day 4 · Wed, Mar 4\s*Cozumel\s*Time not recorded/);
      expect(rows[4]).toHaveTextContent(/Day 5 · Thu, Mar 5\s*Miami\s*arrives .*7:00 AM/);
      expect(screen.getByText("Terminal address")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Directions" })).toHaveAttribute("href", ship.links.directions!);
      expect(within(detail).getByText("Embarks")).toBeInTheDocument();
    });

    it("shows the traveller's cruise-line membership number masked on the cruise card", async () => {
      loyalty = [membership({ id: 31, person_id: 1, kind: "cruise", program: "Disney Castaway Club", masked: "••••0042" })];
      held = trip([{ ...ship, provider: "Disney Cruise Line", travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }] }], { end_date: "2999-01-01" });
      render(TripPage);
      const detail = (await open("Example Voyager"))!;
      const line = document.querySelector("[data-membership]")!;
      expect(line).toHaveTextContent("Disney Castaway Club");
      expect(line).toHaveTextContent("••••0042");
      expect(within(line as HTMLElement).getByRole("button", { name: /Show/ })).toBeInTheDocument();
      expect(within(detail).getByText("Travellers")).toBeInTheDocument();
    });

    it("shows no membership on a cruise from a line with no program saved for the traveller", async () => {
      loyalty = [membership({ id: 31, person_id: 1, kind: "cruise", program: "Disney Castaway Club", masked: "••••0042" })];
      held = trip([{ ...ship, provider: "Carnival Cruise Line", travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }] }], { end_date: "2999-01-01" });
      render(TripPage);
      await open("Example Voyager");
      expect(document.querySelector("[data-membership]")).toBeNull();
    });

    it("shows no ports section for a cruise without any", async () => {
      held = trip([{ ...ship, itinerary: [], days: [] }], { end_date: "2999-01-01" });
      render(TripPage);
      await open("Example Voyager");
      expect(screen.queryByText("Itinerary")).toBeNull();
    });

    it("edits the ports: adds one in the last one’s zone, moves, removes, and sends them in order", async () => {
      held = trip([ship], { end_date: "2999-01-01" });
      const u = userEvent.setup();
      render(TripPage);
      await editBooking("Example Voyager · Miami");
      expect(screen.getByLabelText("Port 1 name")).toHaveValue("Nassau");
      await u.click(screen.getByRole("button", { name: "Add a port" }));
      expect(screen.getByLabelText("Port 3 time zone")).toHaveValue("America/Cancun");
      await u.type(screen.getByLabelText("Port 3 name"), "Grand Cayman");
      await u.click(screen.getByRole("button", { name: "Move port 3 up" }));
      expect(screen.getByLabelText("Port 2 name")).toHaveValue("Grand Cayman");
      await u.click(screen.getByRole("button", { name: "Remove port 1" }));
      expect(screen.getByLabelText("Port 1 name")).toHaveValue("Grand Cayman");
      expect(screen.queryByLabelText("Port 3 name")).toBeNull();
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/5", { method: "POST", body: expect.objectContaining({
        kind: "cruise", itinerary: [{ name: "Grand Cayman", zone: "America/Cancun", arrive_local: null, depart_local: null },
                                    { name: "Cozumel", zone: "America/Cancun", arrive_local: null, depart_local: null }] }) }));
    });

    it("says what is wrong with a port without sending, and shows the ports section only for a cruise", async () => {
      held = trip([ship, flight]);
      const u = userEvent.setup();
      render(TripPage);
      await editBooking("Example Voyager · Miami");
      await u.clear(screen.getByLabelText("Port 1 name"));
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      expect(await screen.findByText(/Name port 1/)).toBeInTheDocument();
      expect(vi.mocked(api).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
      await u.click(screen.getByRole("button", { name: "Cancel" }));
      await u.click(await screen.findByRole("button", { name: "Discard changes" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      document.body.style.pointerEvents = "";
      await editBooking("JFK → LHR");
      expect(screen.queryByText("Ports of call", { selector: "legend" })).toBeNull();
    });
  });

  describe("a trip that is over", () => {
    const hotel = { ...stay, status: "confirmed" as const, has_email: true, start_local: "2020-03-01T15:00", end_local: "2020-03-04T10:00", travelers: [{ id: 4, person_id: 1, name: "Jane Doe", seat: null }] };
    const cardOf = async (s: ReturnType<typeof segment>) => (await screen.findByRole("list", { name: "Bookings" })).querySelector(`#segment-${s.id}`) as HTMLElement;
    const past = (extra: Partial<TripT> = {}) => trip([hotel], { start_date: "2020-03-01", end_date: "2020-03-04", ...extra });

    it("asks the shell for the wide page while it is shown, and gives it back on leaving", async () => {
      held = past({ done_at: null });
      const { unmount } = render(TripPage);
      await screen.findByTestId("past-trip");
      expect(layout.wide).toBe(true);
      unmount();
      expect(layout.wide).toBe(false);
    });

    it("asks for the wide page for a trip that is not over too, and for none in a pane", async () => {
      held = trip([flight, stay]);
      const upcoming = render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(layout.wide).toBe(true);
      upcoming.unmount();
      expect(layout.wide).toBe(false);
      const pane = render(TripPage, { tripId: 1 });
      await screen.findByTestId("trip-bookings");
      expect(layout.wide).toBe(false);
      pane.unmount();
      held = past({ done_at: null });
      render(TripPage, { tripId: 1 });
      await screen.findByTestId("past-trip");
      expect(layout.wide).toBe(false);
    });

    it("is not held to 48 rem, whether the trip is over or not", async () => {
      held = past({ done_at: null });
      const over = render(TripPage);
      await screen.findByTestId("past-trip");
      expect(over.container.firstElementChild?.className ?? "").not.toContain("max-w-3xl");
      over.unmount();
      held = trip([flight, stay]);
      const upcoming = render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(upcoming.container.firstElementChild?.className ?? "").not.toContain("max-w-3xl");
    });

    it("shows the completed trip page with its Bookings list in the column and no booking cards", async () => {
      held = past({ done_at: null });
      render(TripPage);
      expect(await screen.findByTestId("past-trip")).toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 1, name: "Trip to London" })).toBeInTheDocument();
      const list = await screen.findByRole("list", { name: "Bookings" });
      expect(screen.getByTestId("trip-column")).toContainElement(list);
      expect(screen.getByRole("heading", { level: 2, name: "Bookings · 1" })).toBeInTheDocument();
      expect(document.querySelector(".pass")).toBeNull();
      expect(screen.queryByRole("button", { name: /^Edit Harbour Hotel/ })).toBeNull();
      expect(screen.getByRole("button", { name: "Edit trip details" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Add a booking" })).toBeNull();
      expect(screen.getAllByRole("link", { name: "Past trips" })).toHaveLength(1);
      expect(screen.queryByRole("link", { name: "Trips" })).toBeNull();
    });

    it("keeps Add a booking, Merge another trip and Delete trip in the Trip options menu", async () => {
      held = past();
      render(TripPage);
      const u = userEvent.setup();
      const trigger = await screen.findByRole("button", { name: "Trip options" });
      expect(trigger).toHaveAttribute("aria-haspopup", "menu");
      await u.click(trigger);
      expect(within(screen.getByRole("menu", { name: "Trip options" })).getAllByRole("menuitem").map((i) => i.textContent?.trim())).toEqual(["People on this trip", "Add a booking", "Merge another trip", "Delete trip"]);
      await u.click(screen.getByRole("menuitem", { name: "Add a booking" }));
      await waitFor(() => expect(document.querySelector("form")).not.toBeNull());
      expect(screen.queryByRole("button", { name: "Trip options" })).toBeNull();
    });

    it("asks before deleting from the menu", async () => {
      held = past();
      render(TripPage);
      const u = userEvent.setup();
      await u.click(await screen.findByRole("button", { name: "Trip options" }));
      await u.click(screen.getByRole("menuitem", { name: "Delete trip" }));
      expect(await screen.findByRole("dialog", { name: "Delete Trip to London?" })).toBeInTheDocument();
    });

    it("opens the people sheet from Trip options on a completed trip, listing the trip’s people", async () => {
      held = past({ people: [1, 2] });
      render(TripPage);
      const u = userEvent.setup();
      await screen.findByTestId("past-trip");
      await tripOptions(u, "People on this trip");
      const sheet = await screen.findByRole("dialog", { name: "People on this trip" });
      expect(within(sheet).getByRole("button", { name: "Remove Sam Doe from this trip" })).toBeInTheDocument();
      expect(within(sheet).getByRole("button", { name: "Remove Jane Doe from this trip" })).toBeInTheDocument();
    });

    const openBooking = async (name: RegExp | string = /Harbour Hotel/) => {
      const u = userEvent.setup();
      const row = await screen.findByRole("button", { name });
      await u.click(row);
      return { u, dialog: document.getElementById(row.getAttribute("aria-controls")!)! };
    };

    it("keeps the essentials and drops the actions and loyalty numbers", async () => {
      loyalty = [membership({ id: 12, person_id: 1, kind: "hotel", program: "Marriott Bonvoy", masked: "••••821L" })];
      held = past();
      render(TripPage);
      const { dialog } = await openBooking();
      expect(dialog).toHaveTextContent("H88231");
      expect(dialog).toHaveTextContent("1 Quay Street, London");
      expect(within(dialog).queryByRole("link", { name: "Directions" })).toBeNull();
      expect(within(dialog).queryByRole("link", { name: "Call" })).toBeNull();
      expect(within(dialog).queryByRole("button", { name: /email/i })).toBeNull();
      expect(dialog).not.toHaveTextContent(/Marriott Bonvoy|821L/);
      expect(within(dialog).getByRole("button", { name: /^More options for/ })).toBeInTheDocument();
    });

    it("keeps Edit, Move and Remove on a trip that was never marked Done", async () => {
      held = past({ done_at: null });
      render(TripPage);
      const { u, dialog } = await openBooking();
      expect(within(dialog).getByRole("button", { name: /^More options for/ })).toBeInTheDocument();
      await u.click(within(dialog).getByRole("button", { name: "More options for Harbour Hotel" }));
      for (const verb of ["Move", "Remove"]) expect(within(dialog).getByRole("button", { name: `${verb} Harbour Hotel` })).toBeInTheDocument();
    });

    it("hides Edit, Move and Remove once the trip is Done, and keeps the booking's details", async () => {
      held = past({ done_at: 1700000000 });
      render(TripPage);
      const { dialog } = await openBooking();
      expect(dialog).toHaveTextContent("H88231");
      for (const verb of ["Edit", "Move", "Remove", "More options"]) expect(within(dialog).queryByRole("button", { name: new RegExp(`^${verb}`) })).toBeNull();
    });

    it("hides them on each booking of a combined flight card once the trip is Done", async () => {
      const first = segment({ id: 1, confirmation: "KQ7M2X", start_local: "2020-03-01T19:00", end_local: "2020-03-02T07:10", details: { flight_number: "AA0101" } });
      const second = segment({ id: 2, confirmation: "BBBBBB", start_local: "2020-03-01T19:00", end_local: "2020-03-02T07:10", details: { flight_number: "AA0101" }, travelers: [{ id: 9, person_id: 2, name: "Sam Doe", seat: null }] });
      held = trip([first, second], { start_date: "2020-03-01", end_date: "2020-03-02", done_at: 1700000000 });
      render(TripPage);
      const { dialog } = await openBooking(/JFK to LHR/);
      expect(within(dialog).getAllByRole("button", { name: /^Copy confirmation code/ })).toHaveLength(2);
      expect(within(dialog).queryByRole("button", { name: /^(Edit|Move|Remove|More)/ })).toBeNull();
    });

    it("opens the booking form from Edit in the detail, with the detail closed", async () => {
      held = past();
      render(TripPage);
      const { u, dialog } = await openBooking();
      await editFrom(u, dialog);
      const form = await screen.findByRole("dialog", { name: "Edit this booking" });
      expect(within(form).getByRole("button", { name: "Save changes" })).toBeInTheDocument();
      expect(screen.queryByRole("dialog", { name: "Harbour Hotel" })).toBeNull();
      expect(document.querySelector("button[data-booking='2']")).toHaveAttribute("aria-expanded", "true");
    });

    it("moves a booking from More in the detail, through the same dialog the card had", async () => {
      held = past();
      render(TripPage);
      const { u, dialog } = await openBooking();
      await u.click(within(dialog).getByRole("button", { name: "More options for Harbour Hotel" }));
      await u.click(within(dialog).getByRole("button", { name: "Move Harbour Hotel" }));
      const asking = await screen.findByRole("dialog", { name: "Move Harbour Hotel" });
      expect(within(asking).getByLabelText("Move it to")).toBeInTheDocument();
    });

    it("removes a booking from More in the detail after asking, and closes the detail", async () => {
      held = trip([hotel, { ...hotel, id: 3, origin: "Camden Guesthouse" }], { start_date: "2020-03-01", end_date: "2020-03-04" });
      render(TripPage);
      const { u, dialog } = await openBooking();
      await u.click(within(dialog).getByRole("button", { name: "More options for Harbour Hotel" }));
      await u.click(within(dialog).getByRole("button", { name: "Remove Harbour Hotel" }));
      await u.click(await screen.findByRole("button", { name: "Remove" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/2", { method: "DELETE" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Harbour Hotel" })).toBeNull());
    });

    it("opens the booking a link names with ?segment=, as the highlighted card was", async () => {
      held = past();
      route.query = "segment=2";
      render(TripPage);
      await waitFor(() => expect(document.querySelector("button[data-booking='2']")).toHaveAttribute("aria-expanded", "true"));
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("opens nothing for a segment the trip does not have", async () => {
      held = past();
      route.query = "segment=99";
      render(TripPage);
      await screen.findByTestId("past-trip");
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    describe("live flight status", () => {
      const sams = segment({ id: 5, confirmation: "BBBBBB", details: { flight_number: "AA0101" }, travelers: [{ id: 9, person_id: 2, name: "Sam Doe", seat: null }] });
      const gone = { start_local: "2020-03-01T19:00", end_local: "2020-03-02T07:10" };
      const withStatus = () => {
        const answer = vi.mocked(api).getMockImplementation()!;
        vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/flight-status" ? delayed : answer(path, opts)) as never);
      };
      const flightCard = async () => within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard)[0];

      it("shows none on a past flight, and still shows it on a future one", async () => {
        held = trip([{ ...flight, ...gone }], { start_date: "2020-03-01", end_date: "2020-03-02" });
        withStatus();
        const view = render(TripPage);
        const { dialog } = await openBooking(/JFK to LHR/);
        expect(dialog).toHaveTextContent("KQ7M2X");
        expect(within(dialog).queryByText(/Updated |Delayed|On time|Gate/)).toBeNull();
        expect(document.querySelector("article")).toBeNull();
        view.unmount();
        held = trip([flight]);
        render(TripPage);
        expect(await within(await flightCard()).findByRole("article")).toBeInTheDocument();
      });

      it("keeps Arrives, and Departs, in a past trip’s expanded flight, where no card above shows both times", async () => {
        held = trip([{ ...flight, ...gone }], { start_date: "2020-03-01", end_date: "2020-03-02" });
        render(TripPage);
        const { dialog } = await openBooking(/JFK to LHR/);
        expect(within(dialog).getByText("Departs")).toBeInTheDocument();
        expect(within(dialog).getByText("Arrives")).toBeInTheDocument();
      });

      it("shows none on a past flight with two bookings, and still shows it on a future one", async () => {
        held = trip([{ ...flight, ...gone }, { ...sams, ...gone }], { start_date: "2020-03-01", end_date: "2020-03-02" });
        withStatus();
        const view = render(TripPage);
        const { dialog } = await openBooking(/JFK to LHR/);
        expect(dialog).toHaveTextContent("BBBBBB");
        expect(within(dialog).queryByText(/Updated |Delayed|On time|Gate/)).toBeNull();
        expect(document.querySelector("article")).toBeNull();
        view.unmount();
        held = trip([flight, sams]);
        render(TripPage);
        expect(await within(await flightCard()).findByRole("article")).toBeInTheDocument();
      });
    });

    it("leaves a trip still to come as it was", async () => {
      loyalty = [membership({ id: 12, person_id: 1, kind: "hotel", program: "Marriott Bonvoy", masked: "••••821L" })];
      held = past({ end_date: "2999-01-01" });
      render(TripPage);
      await cardOf(hotel);
      const card = (await open("Harbour Hotel"))!;
      expect(within(card).getByRole("link", { name: "Directions" })).toBeInTheDocument();
      await openMore(userEvent, within(card));
      expect(within(card).getByRole("link", { name: "Call" })).toBeInTheDocument();
      expect(card.querySelector("[data-membership]")).not.toBeNull();
    });
  });
});

describe("Trip on a phone", () => {
  beforeEach(() => { viewport.phone = true; });
  afterEach(() => { viewport.phone = false; });

  describe("a trip that is over", () => {
    const hotel = { ...stay, status: "confirmed" as const, start_local: "2020-03-01T15:00", end_local: "2020-03-04T10:00" };
    const past = () => trip([hotel, segment({ id: 3, kind: "car", provider: "Example Rentals", origin: "Heathrow", start_local: "2020-03-01T11:00", end_local: "2020-03-04T11:00", confirmation: "CAR111" })], { start_date: "2020-03-01", end_date: "2020-03-04" });

    it("shows a Bookings row for the sheet, in place of the booking cards", async () => {
      held = past();
      render(TripPage);
      const row = await screen.findByRole("button", { name: /^Bookings · 2/ });
      expect(row).toHaveAttribute("aria-haspopup", "dialog");
      expect(document.querySelector(".pass")).toBeNull();
      expect(screen.queryByRole("list", { name: "Bookings" })).toBeNull();
    });

    it("expands a booking in the Bookings sheet in place, and folds it again with focus on the row", async () => {
      held = past();
      render(TripPage);
      const u = userEvent.setup();
      await u.click(await screen.findByRole("button", { name: /^Bookings · 2/ }));
      const sheet = await screen.findByRole("dialog", { name: "Bookings · 2" });
      const row = within(sheet).getByRole("button", { name: /Harbour Hotel/ });
      await u.click(row);
      expect(row).toHaveAttribute("aria-expanded", "true");
      expect(row).toHaveFocus();
      expect(screen.getAllByRole("dialog")).toHaveLength(1);
      expect(within(sheet).getByTestId("booking-detail")).toHaveTextContent("H88231");
      await u.click(row);
      expect(row).toHaveAttribute("aria-expanded", "false");
      expect(sheet).not.toHaveTextContent("H88231");
    });

    it("leaves the Bookings sheet behind when another trip is opened", async () => {
      held = past();
      render(TripPage);
      const u = userEvent.setup();
      await u.click(await screen.findByRole("button", { name: /^Bookings · 2/ }));
      await u.click(within(await screen.findByRole("dialog", { name: "Bookings · 2" })).getByRole("button", { name: /Harbour Hotel/ }));
      route.sub = "2";
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    });

    it("closes the Bookings sheet and opens the booking form in a sheet when Edit is pressed", async () => {
      held = past();
      render(TripPage);
      const u = userEvent.setup();
      await u.click(await screen.findByRole("button", { name: /^Bookings · 2/ }));
      await u.click(within(await screen.findByRole("dialog", { name: "Bookings · 2" })).getByRole("button", { name: /Harbour Hotel/ }));
      await editFrom(u, await screen.findByRole("dialog", { name: "Bookings · 2" }));
      expect(await screen.findByRole("dialog", { name: "Edit this booking" })).toBeInTheDocument();
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Bookings · 2" })).toBeNull());
    });
  });

  it("opens Edit in a sheet, not under the booking, and Cancel closes it with focus back on its menu", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await screen.findByTestId("trip-bookings");
    const detail = (await open("Harbour Hotel"))!;
    const edit = within(detail).getByRole("button", { name: /^More options for/ });
    await editFrom(u, detail);
    const sheet = await screen.findByRole("dialog", { name: "Edit this booking" });
    expect(sheet).toHaveAttribute("data-side", "bottom");
    expect(within(sheet).getByLabelText("Hotel name")).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: "Edit booking" })).toBeNull();
    expect(within(sheet).getAllByRole("heading", { name: "Edit this booking" })).toHaveLength(1);
    await u.click(within(sheet).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(edit).toHaveFocus());
  });

  it("saves from the sheet, closes it and reloads the same page", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    const sheet = await screen.findByRole("dialog");
    await u.clear(within(sheet).getByLabelText("Terminal"));
    await u.type(within(sheet).getByLabelText("Terminal"), "7");
    await u.click(within(sheet).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", { method: "POST", body: expect.objectContaining({ details: { flight_number: "AA 101", terminal: "7" } }) }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
  });

  it("asks before Escape, the close button, the backdrop or a swipe drops a changed booking, and keeps the typing on Keep editing", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    const sheet = await screen.findByRole("dialog", { name: "Edit this booking" });
    await u.clear(within(sheet).getByLabelText("Terminal"));
    await u.type(within(sheet).getByLabelText("Terminal"), "7");
    const keep = async () => {
      const ask = await screen.findByRole("dialog", { name: "Discard changes?" });
      await u.click(within(ask).getByRole("button", { name: "Keep editing" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Discard changes?" })).toBeNull());
      expect(within(sheet).getByLabelText("Terminal")).toHaveValue("7");
    };
    await u.keyboard("{Escape}");
    await keep();
    await u.click(within(sheet).getByRole("button", { name: "Close" }));
    await keep();
    const overlay = document.querySelector("[data-slot='sheet-overlay']") as HTMLElement;
    overlay.dispatchEvent(new MouseEvent("pointerdown", { clientX: 5, clientY: 5, bubbles: true }));
    overlay.dispatchEvent(new MouseEvent("pointerup", { clientX: 5, clientY: 5, bubbles: true }));
    overlay.dispatchEvent(new MouseEvent("click", { clientX: 5, clientY: 5, bubbles: true }));
    await keep();
    const handle = sheet.querySelector("[data-sheet-handle]") as Element;
    handle.dispatchEvent(new MouseEvent("pointerdown", { clientY: 0, bubbles: true }));
    handle.dispatchEvent(new MouseEvent("pointermove", { clientY: 200, bubbles: true }));
    handle.dispatchEvent(new MouseEvent("pointerup", { clientY: 200, bubbles: true }));
    await keep();
    await u.click(within(sheet).getByRole("button", { name: "Cancel" }));
    await u.click(within(await screen.findByRole("dialog", { name: "Discard changes?" })).getByRole("button", { name: "Discard changes" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(vi.mocked(api).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
  });

  it("cannot be dismissed while the booking is saving", async () => {
    let finish: (v: unknown) => void = () => {};
    const slow = new Promise((resolve) => { finish = resolve; });
    const before = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (opts?.method === "POST" && path === "/api/segments/1" ? slow : before(path, opts)));
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    const sheet = await screen.findByRole("dialog");
    await u.clear(within(sheet).getByLabelText("Terminal"));
    await u.type(within(sheet).getByLabelText("Terminal"), "7");
    await u.click(within(sheet).getByRole("button", { name: "Save changes" }));
    await within(sheet).findByRole("button", { name: "Saving…" });
    await u.keyboard("{Escape}");
    await u.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(screen.getByRole("dialog", { name: "Edit this booking" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Discard changes?" })).toBeNull();
    finish(held.segments[0]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("closes the sheet with Escape and its close button, and the booking is untouched", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    await screen.findByRole("dialog");
    await u.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    document.body.style.pointerEvents = "";
    await editFrom(u, document.querySelector("[data-testid=booking-detail]") as HTMLElement);
    await u.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(vi.mocked(api).mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
  });

  it("keeps what was typed and says why inside the sheet when a save fails", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    const sheet = await screen.findByRole("dialog");
    await u.type(within(sheet).getByLabelText("Seat of Jane Doe"), "12A");
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (opts?.method === "POST") throw new Error("Someone on this isn’t in People");
      return numbers(path) ?? held;
    });
    await u.click(within(sheet).getByRole("button", { name: "Save changes" }));
    expect(await within(sheet).findByRole("alert")).toHaveTextContent("Someone on this isn’t in People");
    expect(screen.getByRole("dialog")).toBe(sheet);
    expect(within(sheet).getByLabelText("Seat of Jane Doe")).toHaveValue("12A");
    expect(within(sheet).getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("opens Add address in the sheet too", async () => {
    held = trip([flight, { ...stay, details: {} }]);
    render(TripPage);
    await open("Harbour Hotel");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Add address to Harbour Hotel" }));
    expect(within(await screen.findByRole("dialog", { name: "Edit this booking" })).getByLabelText("Address")).toBeInTheDocument();
  });

  it("still adds a booking inline at the top", async () => {
    render(TripPage);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Add booking" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("heading", { name: "Add a booking" })).toBeInTheDocument();
  });

  it("keeps the form where it opened if the screen turns into a desktop one", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    const sheet = await screen.findByRole("dialog");
    await u.type(within(sheet).getByLabelText("Seat of Jane Doe"), "12A");
    viewport.phone = false;
    await waitFor(() => expect(within(screen.getByRole("dialog")).getByLabelText("Seat of Jane Doe")).toHaveValue("12A"));
  });
});

describe("beside a list of trips", () => {
  const removeFlightAndConfirm = async (u: ReturnType<typeof userEvent.setup>) => {
    await bookingOptions(u, "Remove JFK → LHR");
    await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /^Remove / })).toBeNull());
  };
  const moveOnSave = () => vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/segments/1" && opts?.method === "POST" ? segment({ ...flight, trip_id: 7 }) : path === "/api/people" ? { people: [jane, sam] } : path === "/api/loyalty" ? { loyalty, programs: {} } : held) as never);

  it("takes the trip it is given, has no way back to the list, and shows no trip while it loads", async () => {
    const onchanged = vi.fn();
    render(TripPage, { tripId: 1, onchanged });
    expect(screen.getByLabelText("Loading")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Trips/ })).toBeNull();
    expect(api).toHaveBeenCalledWith("/api/trips/1");
  });

  it("tells the list after a rename", async () => {
    const onchanged = vi.fn();
    render(TripPage, { tripId: 1, onchanged });
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
    await u.clear(screen.getByLabelText("Name"));
    await u.type(screen.getByLabelText("Name"), "Lisbon");
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/trips/1" && opts?.method === "POST" ? { ...held, name: "Lisbon" } : (numbers(path) ?? held)) as never);
    await u.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onchanged).toHaveBeenCalledTimes(1));
    expect(onchanged).toHaveBeenCalledWith();
  });

  it("tells the list after a booking is removed, and keeps showing the trip", async () => {
    const onchanged = vi.fn();
    render(TripPage, { tripId: 1, onchanged });
    const u = userEvent.setup();
    await bookingOptions(u, "Remove Harbour Hotel");
    await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(onchanged).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("heading", { name: "Trip to London" })).toBeInTheDocument();
    expect(location.hash).toBe("#trip/1");
  });

  it("tells the list instead of leaving the page when the last booking of an automatic trip is removed", async () => {
    held = trip([flight], { auto: true });
    const onchanged = vi.fn();
    heroFlight.leave = async () => { held = { ...held, end_date: "2026-12-31" }; cleanup(); vi.setSystemTime(Date.UTC(2026, 10, 22, 12)); render(TripPage, { tripId: 1, onchanged }); };
    render(TripPage, { tripId: 1, onchanged });
    await removeFlightAndConfirm(userEvent.setup());
    expect(onchanged).toHaveBeenCalledTimes(1);
    expect(location.hash).toBe("#trip/1");
  });

  it("tells the list which trip a saved booking moved to, without leaving the page", async () => {
    const onchanged = vi.fn();
    heroFlight.leave = async () => { held = { ...held, end_date: "2026-12-31" }; cleanup(); vi.setSystemTime(Date.UTC(2026, 10, 22, 12)); render(TripPage, { tripId: 1, onchanged }); };
    render(TripPage, { tripId: 1, onchanged });
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    moveOnSave();
    await u.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(onchanged).toHaveBeenCalledWith(7));
    expect(location.hash).toBe("#trip/1");
  });
});

describe("on its own page", () => {
  it("goes back to the trips list when the last booking of an automatic trip is removed", async () => {
    held = trip([flight], { auto: true });
    render(TripPage);
    const u = userEvent.setup();
    await bookingOptions(u, "Remove JFK → LHR");
    await u.click(within(await topDialog()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(location.hash).toBe("#trips"));
  });

  describe("costs", () => {
    const costs = { totals: [{ currency: "USD", amount_minor: 124000 }, { currency: "EUR", amount_minor: 31000 }], priced: 2, bookings: 3 };
    const paid = (s: ReturnType<typeof segment>, amount_minor: number, currency: string, source: "email" | "manual" = "email") => ({ ...s, price: { amount_minor, currency, source } });

    it("shows the trip's total per currency under its header, with how many bookings it counts when some have no cost", async () => {
      held = trip([paid(flight, 124000, "USD"), paid(stay, 31000, "EUR"), segment({ id: 3, kind: "car", provider: "Local Cars", confirmation: "C1", start_local: "2026-11-22T09:00",
        end_local: "2026-11-25T09:00", end_zone: "Europe/London", start_zone: "Europe/London", origin: "LHR", destination: null })], { costs });
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      const line = document.querySelector("[data-trip-total]")!;
      expect(line).toHaveTextContent(/Total\s*\$1,240\.00 \+ €310\.00\s*·\s*2 of 3 bookings/);
    });

    it("says nothing about the count when every booking has a cost, and shows no total when none does", async () => {
      held = trip([paid(flight, 124000, "USD")], { costs: { totals: [{ currency: "USD", amount_minor: 124000 }], priced: 1, bookings: 1 } });
      const view = render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      expect(document.querySelector("[data-trip-total]")).toHaveTextContent(/^Total\s*\$1,240\.00$/);
      view.unmount();
      held = trip([flight]);
      render(TripPage);
      await screen.findByRole("heading", { name: "Trip to London" });
      expect(document.querySelector("[data-trip-total]")).toBeNull();
    });

    it("shows a booking's cost on its card, and a cancelled one's struck through", async () => {
      held = trip([paid(flight, 124000, "USD"), { ...paid(stay, 31000, "EUR"), status: "cancelled" }], { costs: { ...costs, totals: [costs.totals[0]], priced: 1, bookings: 1 } });
      render(TripPage);
      const cards = within(await screen.findByTestId("trip-bookings")).getAllByRole("listitem").filter(isCard);
      expect(cards[0]).not.toHaveTextContent(/\$1,240/);
      expect(cards[1]).not.toHaveTextContent(/€310/);
      const flightDetail = (await open("JFK → LHR"))!;
      expect(within(flightDetail).getByText(/\$1,240\.00/)).not.toHaveClass("line-through");
      await closeDetail(flightDetail);
      const detail = (await open("Harbour Hotel"))!;
      expect(within(detail).getByText(/€310\.00/)).toHaveClass("line-through");
      expect(within(detail).getByText("Cancelled, so not in the trip’s total")).toBeInTheDocument();
    });

    it("shows each booking's cost when several share one card", async () => {
      const twin = segment({ id: 5, confirmation: "ZZ9ZZ9", details: flight.details });
      held = trip([paid(flight, 124000, "USD"), paid(twin, 5000, "USD")], { costs: { totals: [{ currency: "USD", amount_minor: 129000 }], priced: 2, bookings: 2 } });
      render(TripPage);
      const detail = (await open("JFK → LHR"))!;
      const shown = [...detail.querySelectorAll("dt")].filter((d) => d.textContent?.trim() === "Price").map((d) => d.nextElementSibling?.textContent?.trim());
      expect(shown).toEqual(["$1,240.00", "$50.00"]);
    });

    it("hides the total and every cost when the household has turned costs off, and keeps the edit form's cost field", async () => {
      app.state = state({ show_costs: false });
      const twin = segment({ id: 5, confirmation: "ZZ9ZZ9", details: flight.details });
      held = trip([paid(flight, 124000, "USD"), paid(twin, 5000, "USD")], { costs: { totals: [{ currency: "USD", amount_minor: 129000 }], priced: 2, bookings: 2 } });
      render(TripPage);
      const detail = (await open("JFK → LHR"))!;
      expect(document.querySelector("[data-trip-total]")).toBeNull();
      expect([...detail.querySelectorAll("dt")].some((d) => d.textContent?.trim() === "Price")).toBe(false);
      expect(document.body).not.toHaveTextContent(/\$1,240\.00|\$1,290\.00/);
    });

    it("saves the cost typed in the edit form, in the smallest unit", async () => {
      held = trip([paid(flight, 124000, "USD")], { costs: { totals: [{ currency: "USD", amount_minor: 124000 }], priced: 1, bookings: 1 } });
      render(TripPage);
      const u = userEvent.setup();
      await editBooking("JFK → LHR");
      const amount = screen.getByLabelText("Cost amount");
      expect(amount).toHaveValue("1240.00");
      await u.clear(amount);
      await u.type(amount, "1,300.50");
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", expect.objectContaining({
        method: "POST", body: expect.objectContaining({ price: { amount_minor: 130050, currency: "USD" } }) })));
    });

    it("clears the cost when the amount is emptied", async () => {
      held = trip([paid(flight, 124000, "USD")], { costs: { totals: [{ currency: "USD", amount_minor: 124000 }], priced: 1, bookings: 1 } });
      render(TripPage);
      const u = userEvent.setup();
      await editBooking("JFK → LHR");
      await u.clear(screen.getByLabelText("Cost amount"));
      await u.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(api).toHaveBeenCalledWith("/api/segments/1", expect.objectContaining({ body: expect.objectContaining({ price: null }) })));
    });
  });

  it("opens the trip a saved booking moved to", async () => {
    render(TripPage);
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/segments/1" && opts?.method === "POST" ? segment({ ...flight, trip_id: 7 }) : path === "/api/people" ? { people: [jane, sam] } : path === "/api/loyalty" ? { loyalty, programs: {} } : (numbers(path) ?? held)) as never);
    await u.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(location.hash).toBe("#trip/7"));
  });
  describe("the gate code of a parking booking", () => {
    const lot = segment({ id: 5, kind: "parking", provider: "Example Parking", origin: "Example Airport Long-Term Lot", destination: null, confirmation: "PK30417",
      start_local: "2099-01-10T05:15", start_zone: "America/New_York", end_local: "2099-01-13T03:00", end_zone: "America/New_York", details: {},
      has_email: true, gate_code: { state: "ready", day: "2098-12-20" }, travelers: [] });

    it("puts Show QR code and Choose another picture in the booking’s row of actions, with View email in its menu", async () => {
      held = trip([lot]);
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(screen.getByRole("button", { name: "Show code for Example Airport Long-Term Lot" })).toHaveTextContent("Show code");
      await open("Example Airport Long-Term Lot");
      const group = await screen.findByRole("group", { name: "Actions for Example Airport Long-Term Lot" });
      expect(Array.from(group.querySelectorAll(":scope > a, :scope > button"), (el) => el.textContent?.trim())).toEqual(["Show QR code", "Choose another picture", "Add address"]);
      await openMore(userEvent, within(group));
      expect(within(group).getByRole("button", { name: "View email for Example Airport Long-Term Lot" })).toBeInTheDocument();
    });

    it("offers Choose the code when several pictures qualify, and nothing for a parking booking with no code", async () => {
      held = trip([{ ...lot, gate_code: { state: "choose", day: "2098-12-20" } }]);
      const { unmount } = render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(screen.queryByText("Show code")).toBeNull();
      await open("Example Airport Long-Term Lot");
      expect(await screen.findByRole("button", { name: "Choose the code for Example Airport Long-Term Lot" })).toBeInTheDocument();
      unmount();
      document.body.style.pointerEvents = "";
      held = trip([{ ...lot, gate_code: null, has_email: false }]);
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(screen.queryByRole("button", { name: /QR code|Choose the code|Show code/ })).toBeNull();
      await open("Example Airport Long-Term Lot");
      expect(screen.queryByRole("button", { name: /QR code|Choose the code|Show code/ })).toBeNull();
    });

    it("shows nothing once the booking’s exit time has passed", async () => {
      held = trip([{ ...lot, start_local: "2020-01-10T05:15", end_local: "2020-01-13T03:00", gate_code: { state: "ready", day: "2019-12-20" } }], { start_date: "2020-01-10", end_date: "2099-01-13" });
      render(TripPage);
      await screen.findByTestId("trip-bookings");
      expect(screen.queryByRole("button", { name: /QR code/ })).toBeNull();
    });

    it("opens the chooser from the booking’s Choose the code button", async () => {
      held = trip([{ ...lot, gate_code: { state: "choose", day: "2098-12-20" } }]);
      const answer = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/segments/5/emails" ? { emails: [{ subject: "x", sender_domain: "d.example", received: "2098-12-20", text: "", html: null, truncated: false, original: true, images: 0 }] } : answer(path, opts)) as never);
      render(TripPage);
      await open("Example Airport Long-Term Lot");
      await userEvent.click(await screen.findByRole("button", { name: "Choose the code for Example Airport Long-Term Lot" }));
      expect(await screen.findByRole("dialog", { name: "Choose the code" })).toBeInTheDocument();
    });
  });
});

const afterStart = () => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(Date.UTC(2026, 10, 23, 12)); };

describe("Trip photos", () => {
  it("shows the trip’s photos below the bookings once signed in, asking for them once per trip", async () => {
    afterStart();
    app.state = state();
    const answer = vi.mocked(api).getMockImplementation()!;
    const shot = { id: 5, person_id: 1, trip_id: 1, kind: "image", taken_local: "2026-11-21T16:20", zone: "Europe/London", latitude: 51.5, longitude: -0.1, location_source: "exif", segment_id: 2, match: "place", distance_km: 1, cluster: 0, removed_at: null };
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/trips/1/photos" ? { photos: [shot], clusters: [], counts: { total: 1, located: 1, inferred: 0, far: 0 }, people: [] } : answer(path, opts)) as never);
    render(TripPage);
    const photos = await screen.findByRole("region", { name: /^Photos/ });
    const bookings = screen.getByTestId("trip-bookings");
    expect(bookings.compareDocumentPosition(photos) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(photos).getByRole("button", { name: "Photo, 4:20 PM, near Harbour Hotel, Jane’s library" })).toBeTruthy();
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/photos")).toHaveLength(1);
  });

  it("draws no photo pins on the trip’s map, however the photos cluster", async () => {
    afterStart();
    app.state = state();
    const answer = vi.mocked(api).getMockImplementation()!;
    const shot = (id: number, taken_local: string) => ({ id, person_id: 1, trip_id: 1, kind: "image", taken_local, zone: "Europe/London", latitude: 51.5, longitude: -0.1, location_source: "exif", segment_id: 2, match: "place", distance_km: 1, cluster: 0, removed_at: null });
    const cluster = { latitude: 51.5, longitude: -0.1, count: 2, first: "2026-11-21T16:20", last: "2026-11-22T09:00", cover: 6, inferred: false };
    vi.mocked(api).mockImplementation(async (path, opts) => (path === "/api/trips/1/photos" ? { photos: [shot(6, "2026-11-22T09:00"), shot(5, "2026-11-21T16:20")], clusters: [cluster], counts: { total: 2, located: 2, inferred: 0, far: 0 }, people: [] } : answer(path, opts)) as never);
    const { container } = render(TripPage);
    await screen.findByRole("button", { name: "Photo, 4:20 PM, near Harbour Hotel, Jane’s library" });
    expect(container.querySelector("[data-pin]")).toBeNull();
    expect(screen.queryByRole("region", { name: "Trip photo map" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Show these photos" })).toBeNull();
  });

  it("asks for no photos in local mode", async () => {
    app.state = state({ user: { name: null, email: null, local: true } });
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    expect(vi.mocked(api).mock.calls.some(([p]) => String(p).endsWith("/photos"))).toBe(false);
    expect(screen.queryByRole("region", { name: /^Photos/ })).toBeNull();
  });
});

describe("Trip layout", () => {
  it("offers each timed flight’s live status in its opened booking, so a flight that left the hero keeps it", async () => {
    held = trip([flight, { ...later, id: 3 }, { ...later, id: 5, status: "cancelled", details: { flight_number: "AA 103" } }, stay]);
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    const tap = async (id: number) => {
      const button = document.querySelector<HTMLElement>(`#segment-${id} button[data-booking]`)!;
      await userEvent.click(button);
      return document.getElementById(button.getAttribute("aria-controls")!)!;
    };
    const detail = await tap(3);
    await openMore(userEvent, within(detail));
    expect(within(detail).getByRole("link", { name: "Live status" })).toHaveAttribute("href", "#trip/1/flight/3");
    await closeDetail(detail);
    expect(within(await tap(5)).queryByRole("link", { name: "Live status" })).toBeNull();
  });

  const later = segment({ id: 3, kind: "flight", origin: "LHR", destination: "JFK", start_local: "2026-11-27T11:00", start_zone: "Europe/London", end_local: "2026-11-27T14:00", end_zone: "America/New_York", details: { flight_number: "AA 102" }, confirmation: "RET123" });
  const car = segment({ id: 4, kind: "car", provider: "Local Cars", origin: "LHR", destination: null, confirmation: "C1", start_local: "2026-11-22T09:00", start_zone: "Europe/London", end_local: "2026-11-25T09:00", end_zone: "Europe/London" });

  it("features the next flight as the one hero card under Next up, and lists the rest under Then in date order", async () => {
    held = trip([later, car, flight, stay]);
    render(TripPage);
    const next = await screen.findByRole("list", { name: "Next up" });
    expect(next.children).toHaveLength(1);
    expect(next.querySelector("#segment-1")).toHaveAttribute("data-flight-card");
    expect(screen.getByRole("heading", { name: "Next up" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Then" })).toBeInTheDocument();
    const then = screen.getByRole("list", { name: "Bookings" });
    expect([...then.querySelectorAll("[data-booking-card]")].map((c) => c.id)).toEqual(["segment-3", "segment-4", "segment-2"]);
    expect(document.querySelectorAll("[data-hero]")).toHaveLength(1);
  });

  const onward = segment({ id: 6, origin: "LHR", destination: "DUB", start_local: "2026-11-21T09:00", start_zone: "Europe/London", end_local: "2026-11-21T10:20", end_zone: "Europe/Dublin",
    details: { flight_number: "AA 9", terminal: "5" } });

  it("draws the next flight as its own hero, from its own origin to its own destination, when another flight follows it", async () => {
    held = trip([flight, onward, stay]);
    render(TripPage);
    const hero = await screen.findByRole("article", { name: /AA 101/ });
    expect(hero.querySelector("[data-code='destination']")).toHaveTextContent("LHR");
    expect(hero).not.toHaveAttribute("data-connection");
    expect(hero.querySelector("[data-then]")).toBeNull();
    expect(hero.querySelector("[data-arc-note]")).toBeNull();
    expect(document.querySelectorAll("[data-hero]")).toHaveLength(1);
    const then = screen.getByRole("list", { name: "Bookings" });
    expect(then.querySelector("#segment-6")).toHaveAttribute("data-booking-card", "flight");
  });

  it("still opens a saved copy whose flights carry the old journey field, and draws each flight on its own", async () => {
    const old = (extra: object) => ({ ...extra, journey: { lead: 1, leg: 1, legs: 2, previous: null, next: 6 } }) as unknown as Segment;
    held = trip([old(flight), old(onward), stay]);
    render(TripPage);
    const hero = await screen.findByRole("article", { name: /AA 101/ });
    expect(hero.querySelector("[data-code='destination']")).toHaveTextContent("LHR");
    expect(hero.querySelector("[data-then]")).toBeNull();
  });

  it("makes the second flight its own hero once the first has landed", async () => {
    vi.setSystemTime(Date.UTC(2026, 10, 21, 7, 30));
    held = trip([flight, onward, stay]);
    render(TripPage);
    const hero = await screen.findByRole("article", { name: /AA 9/ });
    expect(hero.querySelector("[data-code='origin']")).toHaveTextContent("LHR");
    expect(hero.querySelector("[data-code='destination']")).toHaveTextContent("DUB");
    expect(hero.querySelector("[data-then]")).toBeNull();
  });

  it("shows a later flight, a cancelled one and an untimed one as compact booking cards that open their booking", async () => {
    held = trip([flight, later, { ...later, id: 5, status: "cancelled", confirmation: "CNL555", details: { flight_number: "AA 103" } }, stay]);
    render(TripPage);
    const then = await screen.findByRole("list", { name: "Bookings" });
    const cards = [...then.querySelectorAll("[data-booking-card='flight']")];
    expect(cards.map((c) => c.id)).toEqual(["segment-3", "segment-5"]);
    expect(cards[0]).toHaveTextContent("AA 102");
    expect(cards[1]).toHaveAttribute("data-cancelled");
    expect(document.querySelectorAll("[data-hero]")).toHaveLength(1);
    const button = within(cards[0] as HTMLElement).getByRole("button");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("makes the next booking the hero even when it is not a flight, as a booking card", async () => {
    held = trip([stay, later]);
    render(TripPage);
    const next = await screen.findByRole("list", { name: "Next up" });
    expect(next.querySelector("[data-booking-card='hotel']")).not.toBeNull();
    expect(document.querySelector("[data-hero]")).toBeNull();
  });

  it("lists every booking with no Next up and no Then when nothing is left to come", async () => {
    vi.setSystemTime(Date.UTC(2026, 11, 30, 12));
    held = trip([flight, stay], { start_date: "2026-11-20", end_date: "2999-01-01" });
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    expect(screen.queryByRole("list", { name: "Next up" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Then" })).toBeNull();
    expect(within(screen.getByRole("list", { name: "Bookings" })).getAllByRole("listitem")).toHaveLength(2);
  });

  it("puts two columns side by side from 52 rem of page width and stacks them below it", async () => {
    render(TripPage);
    const grid = await screen.findByTestId("trip-bookings");
    expect(grid.className).toContain("@[52rem]:grid-cols-2");
    expect(grid.closest(".\\@container")).not.toBeNull();
  });

  it("ends with a quiet line of the booking count and Add booking", async () => {
    render(TripPage);
    const footer = (await screen.findByRole("button", { name: "Add booking" })).closest("[data-trip-footer]")!;
    expect(footer).toHaveTextContent("2 bookings");
  });
});

describe("Trip summary", () => {
  it("shows the trip’s numbers in one line under its dates, asking once for the trip and once for the household’s unit", async () => {
    summary = { ...summary, states: [], countries: ["United Kingdom"], photos: { total: 9, inferred: 2 } };
    render(TripPage);
    const line = await screen.findByTestId("trip-summary");
    expect(line).toHaveAttribute("aria-label", "Trip summary");
    expect(line).toHaveTextContent("7 days");
    expect(line).toHaveTextContent("6 nights");
    expect(line).toHaveTextContent("3,461 mi");
    expect(line).toHaveTextContent("United Kingdom");
    expect(line).toHaveTextContent("9 photos (2 placed from the itinerary)");
    const bookings = screen.getByTestId("trip-bookings");
    expect(line.compareDocumentPosition(bookings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/summary")).toHaveLength(1);
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/distance-unit")).toHaveLength(1);
  });

  it("shows no line for a trip with nothing to count", async () => {
    summary = { ...summary, days: 0, nights: 0, distance_km: 0, countries: [] };
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    await waitFor(() => expect(vi.mocked(api).mock.calls.some(([p]) => p === "/api/trips/1/summary")).toBe(true));
    expect(screen.queryByTestId("trip-summary")).toBeNull();
  });

  it("shows no line, and the page still works, when the numbers can’t be read", async () => {
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => { if (String(path).endsWith("/summary")) throw new Error("down"); return answer(path, opts) as never; });
    render(TripPage);
    await screen.findByTestId("trip-bookings");
    await waitFor(() => expect(vi.mocked(api).mock.calls.some(([p]) => p === "/api/trips/1/summary")).toBe(true));
    expect(screen.queryByTestId("trip-summary")).toBeNull();
  });

  const saveTerminal = async () => {
    const u = userEvent.setup();
    await editBooking("JFK → LHR");
    await u.clear(screen.getByLabelText("Terminal"));
    await u.type(screen.getByLabelText("Terminal"), "7");
    await u.click(screen.getByRole("button", { name: "Save changes" }));
  };

  it("asks for the numbers again after an edit that changes no date or status, keeping the line until the new answer arrives", async () => {
    summary = { ...summary, states: [], countries: ["Spain"] };
    render(TripPage);
    expect(await screen.findByTestId("trip-summary")).toHaveTextContent("Spain");
    await heroFlight.leave!();
    expect(await screen.findByTestId("trip-summary")).toHaveTextContent("Spain");
    const asked = vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/summary").length;
    let release: (v: TripSummaryT) => void = () => {};
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => (String(path).endsWith("/summary") ? new Promise((r) => { release = r as never; }) : answer(path, opts)) as never);
    await saveTerminal();
    await waitFor(() => expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/summary")).toHaveLength(asked + 1));
    expect(screen.getByTestId("trip-summary")).toHaveTextContent("Spain");
    release({ ...summary, countries: ["Portugal"] });
    await waitFor(() => expect(screen.getByTestId("trip-summary")).toHaveTextContent("Portugal"));
    expect(screen.getByTestId("trip-summary")).not.toHaveTextContent("Spain");
  });

  it("asks for the numbers again, and for the photos, after the person shares their photos on the trip", async () => {
    afterStart();
    app.state = state({ person_id: 1 });
    let asked = true;
    const answer = vi.mocked(api).getMockImplementation()!;
    const sharing = (extra: object) => ({ state: "none", scope: null, count: 0, removed_count: 0, removed: [], window: { start: "2026-11-20T00:00:00+00:00", end: "2026-11-28T00:00:00+00:00" }, changed: null, audience: [1], sources: [], count_token: "a".repeat(32), ...extra });
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (String(path).includes("/photo-sharing")) return (opts?.method === "POST" ? (asked = false, sharing({ state: "shared", scope: "only_me", count: 4 })) : sharing(asked ? { state: "ask", count: 4 } : { state: "shared", scope: "only_me", count: 4 })) as never;
      if (String(path).endsWith("/photos")) return { photos: [], clusters: [], counts: { total: 0, located: 0, inferred: 0, far: 0 }, people: [] } as never;
      if (path === "/api/photo-sources") return { sources: [], permissions: [] } as never;
      return answer(path, opts) as never;
    });
    render(TripPage);
    await screen.findByTestId("trip-summary");
    const summaries = () => vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/summary").length;
    const photoLoads = () => vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/photos").length;
    const before = [summaries(), photoLoads()];
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Share on this trip" }));
    await waitFor(() => expect(summaries()).toBe(before[0] + 1));
    expect(photoLoads()).toBe(before[1] + 1);
    await u.click(await screen.findByRole("button", { name: "Sharing" }));
    expect(await screen.findByRole("region", { name: "Your photos on this trip" })).toBeInTheDocument();
  });

  it("drops the line when the numbers can’t be read again after an edit", async () => {
    render(TripPage);
    await screen.findByTestId("trip-summary");
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => { if (String(path).endsWith("/summary")) throw new Error("down"); return answer(path, opts) as never; });
    await saveTerminal();
    await waitFor(() => expect(screen.queryByTestId("trip-summary")).toBeNull());
  });

  it("asks for the numbers again after another trip is merged in, which replaces the trip without a reload", async () => {
    summary = { ...summary, days: 7, nights: 6 };
    const march = trip([segment({ id: 9, start_local: "2026-03-01T10:00", end_local: "2026-03-01T12:00" })], { id: 7, name: "Spring trip" });
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (path === "/api/trips" && !opts) return { trips: [held, march] } as never;
      if (path === "/api/trips/1/merge") { summary = { ...summary, days: 40, nights: 39 }; return { ...held, segments: [...held.segments, ...march.segments] } as never; }
      return answer(path, opts) as never;
    });
    render(TripPage);
    expect(await screen.findByTestId("trip-summary")).toHaveTextContent("7 days");
    const u = userEvent.setup();
    await tripOptions(u, "Merge another trip");
    const dialog = await topDialog();
    const choose = await within(dialog).findByRole("combobox", { name: "Trip to merge in" });
    await waitFor(() => expect(within(choose).getAllByRole("option")).toHaveLength(2));
    await u.selectOptions(choose, "7");
    await u.click(within(dialog).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(screen.getByTestId("trip-summary")).toHaveTextContent("40 days"));
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/trips/1/summary")).toHaveLength(2);
  });

  it("asks for the numbers again after the trip’s own form saves a new copy of the trip", async () => {
    const answer = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (path, opts) => {
      if (path === "/api/trips/1" && opts?.method === "POST") { summary = { ...summary, days: 8 }; return { ...held, name: "Lisbon" } as never; }
      return answer(path, opts) as never;
    });
    render(TripPage);
    expect(await screen.findByTestId("trip-summary")).toHaveTextContent("7 days");
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Edit trip details" }));
    await u.clear(screen.getByLabelText("Name"));
    await u.type(screen.getByLabelText("Name"), "Lisbon");
    await u.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByTestId("trip-summary")).toHaveTextContent("8 days"));
  });
});
