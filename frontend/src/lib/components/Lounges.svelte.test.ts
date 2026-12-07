// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { AirportLounges, Lounge, SegmentLounges } from "$lib/api-types";
import { segment } from "../../test/fixtures";
import { flightStatus } from "$lib/flightstatus.svelte";
import { PRIORITY_PASS_CARD_URL } from "$lib/lounges";
import Lounges from "./Lounges.svelte";

const lounge = (extra: Partial<Lounge> = {}): Lounge => ({
  name: "Admirals Club", terminal: "8", side: "airside", location: "Past the central atrium", gates: ["6", "8"], networks: ["Admirals Club"], hours: "4:30 am to 11:00 pm",
  accessible: true, via: ["Admirals Club"], other_terminal: false, security_again: false, corrected: false, ...extra,
});
const airport = (extra: Partial<AirportLounges> = {}): AirportLounges => ({
  iata: "JFK", role: "departure", fetched_at: "2026-11-18T10:00:00+00:00", sources: ["https://www.example.com/lounges/jfk"], failed: false, failure: null, refreshing: false,
  lounges: [lounge(), lounge({ name: "Terrace Lounge", accessible: false, via: [], networks: ["Priority Pass"], gates: [], location: null })], ...extra,
});
const reply = (extra: Partial<SegmentLounges> = {}): SegmentLounges => ({ enabled: true, priority_pass: false, terminal: "8", gate: "7", airports: [airport()], nearest: lounge(), ...extra });

const serve = (...replies: SegmentLounges[]) => {
  const queue = [...replies];
  vi.mocked(api).mockImplementation(async (path: string) => {
    expect(path).toBe("/api/segments/7/lounges");
    return (queue.length > 1 ? queue.shift() : queue[0]) as never;
  });
};

const seg = segment({ id: 7 });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"] });
  vi.setSystemTime(new Date("2026-11-20T09:00:00-05:00"));
  vi.mocked(api).mockReset();
});
afterEach(() => { flightStatus.list = null; vi.useRealTimers(); });

describe("a flight’s lounges", () => {
  it("lists them with how the household gets in, marks the one nearest the gate as approximate and dates the reading", async () => {
    serve(reply());
    render(Lounges, { segment: seg });
    expect(await screen.findByRole("heading", { name: "Lounges at JFK" })).toBeInTheDocument();
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Admirals Club");
    expect(items[0]).toHaveTextContent("Terminal 8 · After security · Gates 6–8 · 4:30 am to 11:00 pm");
    expect(items[0]).toHaveTextContent("You can get in with Admirals Club");
    expect(items[0]).toHaveTextContent("Nearest to gate 7 (approximate)");
    expect(items[1]).toHaveTextContent("Not on your networks: Priority Pass");
    expect(items[1]).not.toHaveTextContent("Nearest");
    const section = screen.getByTestId("lounges");
    expect(section).not.toHaveTextContent(/As of|Read by AI|example\.com/);
    expect(within(section).queryByRole("link", { name: "example.com" })).toBeNull();
  });

  it("keeps the lounges the household can't use in a collapsed section below the usable ones, counted", async () => {
    serve(reply({ airports: [airport({ lounges: [lounge(), lounge({ name: "Terrace Lounge", accessible: false, via: [], networks: ["Priority Pass"] }),
      lounge({ name: "Summit Lounge", accessible: false, via: [], networks: ["Delta Sky Club"] })] })] }));
    render(Lounges, { segment: seg });
    const others = await screen.findByTestId("other-lounges");
    expect(others.tagName).toBe("DETAILS");
    expect(others).not.toHaveAttribute("open");
    expect(within(others).getByText("2 other lounges")).toBeInTheDocument();
    expect(within(others).getAllByRole("listitem").map((li) => li.textContent)).toEqual([expect.stringContaining("Terrace Lounge"), expect.stringContaining("Summit Lounge")]);
    const [usable] = screen.getAllByRole("list");
    expect(within(usable).getAllByRole("listitem")).toHaveLength(1);
    expect(usable).toHaveTextContent("Admirals Club");
    expect(usable.compareDocumentPosition(others) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says '1 other lounge' for one, and lists them all openly when none is usable", async () => {
    serve(reply({ airports: [airport({ lounges: [lounge(), lounge({ name: "Terrace Lounge", accessible: false, via: [], networks: ["Priority Pass"] })] })] }));
    const first = render(Lounges, { segment: seg });
    expect(await screen.findByText("1 other lounge")).toBeInTheDocument();
    first.unmount();
    serve(reply({ airports: [airport({ lounges: [lounge({ accessible: false, via: [], networks: ["Priority Pass"] })] })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByText("Admirals Club")).toBeInTheDocument();
    expect(screen.queryByTestId("other-lounges")).toBeNull();
  });

  it("marks a lounge in another terminal and one that needs security again with labelled icons, in the usable list and the collapsed group", async () => {
    serve(reply({ airports: [airport({ lounges: [
      lounge({ name: "Same Club" }),
      lounge({ name: "Across Club", terminal: "4", other_terminal: true }),
      lounge({ name: "Garden Club", side: "landside", security_again: true }),
      lounge({ name: "Cut Off Club", terminal: "T5", other_terminal: true, security_again: true }),
      lounge({ name: "Closed Club", terminal: "International", accessible: false, via: [], networks: ["Priority Pass"], other_terminal: true, security_again: true }),
    ] })] }));
    const { container } = render(Lounges, { segment: seg });
    await screen.findByText("Same Club");
    const row = (name: string) => screen.getByText(name).closest("li") as HTMLElement;
    expect(row("Same Club").querySelector("[data-icon]")).toBeNull();
    expect(within(row("Across Club")).getByRole("img", { name: "In Terminal 4 — not your terminal" })).toHaveAttribute("title", "In Terminal 4 — not your terminal");
    expect(within(row("Across Club")).queryByRole("img", { name: "Needs security again" })).toBeNull();
    expect(within(row("Garden Club")).getByRole("img", { name: "Needs security again" })).toHaveAttribute("title", "Needs security again");
    expect(within(row("Garden Club")).queryByRole("img", { name: /not your terminal/ })).toBeNull();
    expect(within(row("Cut Off Club")).getAllByRole("img").map((i) => i.getAttribute("aria-label"))).toEqual(["In T5 — not your terminal", "Needs security again"]);
    const others = screen.getByTestId("other-lounges");
    expect(within(others).getAllByRole("img").map((i) => i.getAttribute("aria-label"))).toEqual(["In International — not your terminal", "Needs security again"]);
    expect(container.querySelectorAll("svg[aria-hidden='true']").length).toBeGreaterThanOrEqual(6);
  });

  it("marks the nearest lounge to the gate wherever it sits", async () => {
    const near = lounge({ name: "Terrace Lounge", accessible: false, via: [], networks: ["Priority Pass"] });
    serve(reply({ nearest: near, airports: [airport({ lounges: [lounge(), near] })] }));
    render(Lounges, { segment: seg });
    const others = await screen.findByTestId("other-lounges");
    expect(within(others).getByText("Nearest to gate 7 (approximate)")).toBeInTheDocument();
  });

  it("shows text as text, never as markup", async () => {
    serve(reply({ airports: [airport({ lounges: [lounge({ name: "<img src=x onerror=alert(1)>Club", location: "<b>bold</b>" })] })] }));
    const { container } = render(Lounges, { segment: seg });
    expect(await screen.findByText(/onerror=alert/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("lists a connection airport after the departure one", async () => {
    serve(reply({ airports: [airport(), airport({ iata: "ORD", role: "connection", lounges: [lounge({ name: "Mile High", terminal: null })] })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByRole("heading", { name: "Lounges at ORD, where you change" })).toBeInTheDocument();
    expect(screen.getAllByTestId("lounges")).toHaveLength(2);
    expect(screen.getAllByText(/Nearest to gate/)).toHaveLength(1);
  });

  it("shows nothing at all while the feature is off", async () => {
    serve(reply({ enabled: false, airports: [] }));
    const { container } = render(Lounges, { segment: seg });
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(container.textContent?.trim()).toBe("");
  });

  it("asks nothing for a flight that is over, cancelled or not a flight, or while offline", async () => {
    serve(reply());
    render(Lounges, { segment: segment({ id: 7, end_local: "2026-11-18T07:10", start_local: "2026-11-17T19:00" }) });
    render(Lounges, { segment: segment({ id: 7, status: "cancelled" }) });
    render(Lounges, { segment: segment({ id: 7, kind: "hotel" }) });
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    render(Lounges, { segment: seg });
    await Promise.resolve();
    expect(api).not.toHaveBeenCalled();
    vi.restoreAllMocks();
  });

  it("says when nothing has been read, when no lounges were found and when the last try failed", async () => {
    serve(reply({ airports: [airport({ lounges: [], fetched_at: null, sources: [] })] }));
    const first = render(Lounges, { segment: seg });
    expect(await screen.findByText("Lounges at JFK haven’t been read yet.")).toBeInTheDocument();
    first.unmount();
    serve(reply({ airports: [airport({ lounges: [] })] }));
    const second = render(Lounges, { segment: seg });
    expect(await screen.findByText("No lounges found at JFK.")).toBeInTheDocument();
    second.unmount();
    serve(reply({ airports: [airport({ failed: true })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByText(/The last try to read them failed\./)).toBeInTheDocument();
    expect(screen.getByText("Admirals Club")).toBeInTheDocument();
  });

  it.each([
    ["unreachable", "Waypoint couldn’t reach your SearXNG."],
    ["searxng_json", "Your SearXNG refused the search. Enable json under search.formats in its settings.yml."],
    ["searxng_error", "Your SearXNG couldn’t answer."],
    ["no_pages", "The search found no pages Waypoint could read."], ["ai", "Your AI server couldn’t be reached or didn’t answer in time."],
    ["unusable", "The AI’s answer wasn’t a usable list of lounges."],
  ] as const)("says why the last try failed: %s", async (failure, message) => {
    serve(reply({ airports: [airport({ failed: true, failure })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByText(/The last try to read them failed\./)).toHaveTextContent(`The last try to read them failed. ${message}`);
  });

  it("says only that the last try failed when no reason was kept", async () => {
    serve(reply({ airports: [airport({ failed: true, failure: null })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByText("The last try to read them failed.")).toBeInTheDocument();
  });

  it("waits while Waypoint reads the lounges in the background and shows them when they arrive", async () => {
    serve(reply({ airports: [airport({ lounges: [], fetched_at: null, sources: [], refreshing: true })] }), reply({ airports: [airport({ lounges: [lounge({ name: "Fresh Lounge" })] })] }));
    render(Lounges, { segment: seg });
    expect(await screen.findByRole("status")).toHaveTextContent("Reading the lounges at JFK…");
    await vi.advanceTimersByTimeAsync(3_100);
    expect(await screen.findByText("Fresh Lounge")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /refresh/i })).toBeNull();
  });

  it("says it couldn’t load, and tries again when asked", async () => {
    vi.mocked(api).mockResolvedValueOnce(reply() as never).mockRejectedValueOnce(new Error("down")).mockResolvedValue(reply() as never);
    const { rerender } = render(Lounges, { segment: seg });
    expect(await screen.findByText("Terrace Lounge")).toBeInTheDocument();
    await rerender({ segment: segment({ id: 8 }) });
    expect(await screen.findByTestId("lounges-problem")).toHaveTextContent("Lounges couldn’t be loaded.");
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Terrace Lounge")).toBeInTheDocument();
  });

  it("shows nothing when the load fails and no earlier reply said the feature is on", async () => {
    vi.mocked(api).mockRejectedValue(new Error("down"));
    const { container } = render(Lounges, { segment: seg });
    await waitFor(() => expect(api).toHaveBeenCalled());
    await vi.advanceTimersByTimeAsync(0);
    expect(screen.queryByTestId("lounges-problem")).toBeNull();
    expect(container.textContent?.trim()).toBe("");
  });

  it("drops the lounges it showed and says so when the reload after a live status update fails", async () => {
    vi.mocked(api).mockResolvedValueOnce(reply() as never).mockRejectedValue(new Error("down"));
    render(Lounges, { segment: seg });
    expect(await screen.findByText("Terrace Lounge")).toBeInTheDocument();
    flightStatus.list = { enabled: true, month: "2026-11", used: 1, limit: 400, paused: null, sources: [], statuses: [{ segment_id: seg.id, state: "departed", origin: "JFK", destination: "LHR", dep_scheduled: "2026-11-20T19:00", dep_estimated: null, dep_actual: null, dep_zone: "America/New_York", dep_terminal: null, dep_gate: null, arr_scheduled: "2026-11-21T07:10", arr_estimated: null, arr_actual: null, arr_zone: "Europe/London", arr_terminal: null, arr_gate: null, arr_baggage: null, dep_check_in: null, delay_minutes: null, fetched_at: "2026-11-20T23:30:00+00:00" }] };
    expect(await screen.findByTestId("lounges-problem")).toHaveTextContent("Lounges couldn’t be loaded.");
    expect(screen.queryByText("Terrace Lounge")).toBeNull();
  });

  it("asks again when the booked departure passes, so the departure lounges go with no live status", async () => {
    vi.mocked(api).mockResolvedValueOnce(reply() as never).mockResolvedValue(reply({ airports: [], nearest: null }) as never);
    render(Lounges, { segment: seg });
    expect(await screen.findByText("Terrace Lounge")).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(10 * 3_600_000 + 2_000);
    await waitFor(() => expect(screen.queryByText("Terrace Lounge")).toBeNull());
    expect(api).toHaveBeenCalledTimes(2);
  });

  it("keeps the newest answer when an older request finishes after it", async () => {
    let release: (v: unknown) => void = () => {};
    vi.mocked(api).mockReturnValueOnce(new Promise((resolve) => { release = resolve; }) as never).mockResolvedValue(reply({ airports: [], nearest: null }) as never);
    render(Lounges, { segment: seg });
    await vi.advanceTimersByTimeAsync(10 * 3_600_000 + 2_000);
    release(reply());
    await vi.advanceTimersByTimeAsync(0);
    expect(screen.queryByText("Terrace Lounge")).toBeNull();
  });

  it("shows nothing when the feature was off and the next load fails", async () => {
    vi.mocked(api).mockResolvedValueOnce(reply({ enabled: false, airports: [] }) as never).mockRejectedValue(new Error("down"));
    const { container } = render(Lounges, { segment: seg });
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(container.textContent?.trim()).toBe("");
  });

  describe("once the flight is boarding or has left", () => {
    const withApp = segment({ id: 7, links: { app: null, open: null, open_kind: null, boarding: "https://www.aa.com/reservation/view/find-your-trip", boarding_by: null, directions: null, call: null } });

    it("shows no departure lounges and no empty heading, and keeps the boarding pass", async () => {
      serve(reply({ airports: [], nearest: null }));
      render(Lounges, { segment: withApp });
      expect(await screen.findByRole("link", { name: /Boarding pass/ })).toBeInTheDocument();
      expect(screen.queryByTestId("lounges")).toBeNull();
      expect(screen.queryByRole("heading")).toBeNull();
    });

    it("still shows the lounges where the traveller changes", async () => {
      serve(reply({ airports: [airport({ iata: "DEN", role: "connection" })], nearest: null }));
      render(Lounges, { segment: withApp });
      expect(await screen.findByRole("heading", { name: "Lounges at DEN, where you change" })).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Lounges at JFK" })).toBeNull();
      expect(screen.getAllByRole("link", { name: /Boarding pass/ })).toHaveLength(1);
    });

    it("shows nothing at all when there is nothing but no boarding pass either", async () => {
      serve(reply({ airports: [], nearest: null }));
      const { container } = render(Lounges, { segment: seg });
      await waitFor(() => expect(api).toHaveBeenCalled());
      expect(container.textContent?.trim()).toBe("");
    });
  });

  describe("the boarding pass and Priority Pass buttons", () => {
    const withApp = segment({ id: 7, links: { app: "https://www.perk.com/trips/KQ7M2X", open: null, open_kind: null, boarding: "https://www.aa.com/reservation/view/find-your-trip", boarding_by: null, directions: null, call: null } });
    const ppLounge = lounge({ name: "Terrace Lounge", via: ["Priority Pass"], networks: ["Priority Pass"] });
    const realUA = navigator.userAgent;
    const asPhone = () => Object.defineProperty(navigator, "userAgent", { value: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", configurable: true });
    beforeEach(asPhone);
    afterEach(() => Object.defineProperty(navigator, "userAgent", { value: realUA, configurable: true }));

    it("shows both above the departure lounges, as real links", async () => {
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [ppLounge] })] }));
      render(Lounges, { segment: withApp });
      const boarding = await screen.findByRole("link", { name: /Boarding pass/ });
      expect(boarding).toHaveAttribute("href", "https://www.aa.com/reservation/view/find-your-trip");
      expect(boarding).toHaveAttribute("rel", "noopener noreferrer");
      expect(boarding).toHaveTextContent("In the American Airlines app");
      expect(boarding.getAttribute("href")).not.toContain("perk.com");
      const card = screen.getByRole("link", { name: /Priority Pass card/ });
      expect(card).toHaveAttribute("href", PRIORITY_PASS_CARD_URL);
      expect(card).toHaveTextContent("In the Priority Pass app");
    });

    it("hides Priority Pass on a computer, where its app can't open", async () => {
      Object.defineProperty(navigator, "userAgent", { value: realUA, configurable: true });
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [ppLounge] })] }));
      render(Lounges, { segment: withApp });
      await screen.findByRole("link", { name: /Boarding pass/ });
      expect(screen.queryByRole("link", { name: /Priority Pass card/ })).toBeNull();
    });

    it("names the agency on the boarding pass when only the booking's own page is known", async () => {
      serve(reply({ airports: [airport()] }));
      render(Lounges, { segment: segment({ id: 7, links: { app: "https://www.perk.com/trips/1", open: null, open_kind: null, boarding: "https://www.perk.com/trips/1", boarding_by: "Perk", directions: null, call: null } }) });
      const link = await screen.findByRole("link", { name: /Boarding pass/ });
      expect(link).toHaveAttribute("href", "https://www.perk.com/trips/1");
      expect(link).toHaveTextContent("From Perk");
      expect(link).not.toHaveTextContent("app");
    });

    it("hides the boarding pass when the flight has no airline link", async () => {
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [ppLounge] })] }));
      render(Lounges, { segment: seg });
      await screen.findByRole("link", { name: /Priority Pass card/ });
      expect(screen.queryByRole("link", { name: /Boarding pass/ })).toBeNull();
    });

    it("hides Priority Pass when the household didn't choose it", async () => {
      serve(reply({ priority_pass: false, airports: [airport({ lounges: [ppLounge] })] }));
      render(Lounges, { segment: withApp });
      await screen.findByRole("link", { name: /Boarding pass/ });
      expect(screen.queryByRole("link", { name: /Priority Pass card/ })).toBeNull();
    });

    it("shows Priority Pass when the household chose it even though no listed lounge takes it, or none are found yet", async () => {
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [lounge()] })] }));
      const first = render(Lounges, { segment: withApp });
      expect(await screen.findByRole("link", { name: /Priority Pass card/ })).toHaveAttribute("href", PRIORITY_PASS_CARD_URL);
      first.unmount();
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [], fetched_at: null, sources: [] })] }));
      render(Lounges, { segment: withApp });
      expect(await screen.findByRole("link", { name: /Priority Pass card/ })).toBeInTheDocument();
    });

    it("shows no boarding pass link rather than an agency's when the airline has no link of its own", async () => {
      serve(reply({ priority_pass: true, airports: [airport()] }));
      render(Lounges, { segment: segment({ id: 7, links: { app: "https://www.perk.com/trips/1", open: null, open_kind: null, boarding: null, boarding_by: null, directions: null, call: null } }) });
      await screen.findByRole("link", { name: /Priority Pass card/ });
      expect(screen.queryByRole("link", { name: /Boarding pass/ })).toBeNull();
    });

    it("shows no row when neither applies", async () => {
      serve(reply());
      render(Lounges, { segment: seg });
      await screen.findByRole("heading", { name: "Lounges at JFK" });
      expect(screen.queryByTestId("lounge-actions")).toBeNull();
    });

    it("shows the row only at the departure airport", async () => {
      serve(reply({ priority_pass: true, airports: [airport({ lounges: [ppLounge] }), airport({ iata: "ORD", role: "connection", lounges: [ppLounge] })] }));
      render(Lounges, { segment: withApp });
      await screen.findByRole("heading", { name: "Lounges at ORD, where you change" });
      expect(screen.getAllByTestId("lounge-actions")).toHaveLength(1);
      const [departure, connection] = screen.getAllByTestId("lounges");
      expect(departure.querySelector("[data-testid=lounge-actions]")).not.toBeNull();
      expect(connection.querySelector("[data-testid=lounge-actions]")).toBeNull();
    });

    describe("with only a connection airport’s lounges shown", () => {
      const connection = () => airport({ iata: "ORD", role: "connection", lounges: [ppLounge] });

      it("shows Priority Pass once, above the list and under its heading", async () => {
        serve(reply({ priority_pass: true, airports: [connection()] }));
        render(Lounges, { segment: withApp });
        const heading = await screen.findByRole("heading", { name: "Lounges at ORD, where you change" });
        expect(screen.getAllByRole("link", { name: /Priority Pass card/ })).toHaveLength(1);
        expect(screen.getAllByTestId("lounge-actions")).toHaveLength(1);
        const section = screen.getByTestId("lounges");
        const actions = within(section).getByTestId("lounge-actions");
        expect(within(actions).getByRole("link", { name: /Boarding pass/ })).toBeInTheDocument();
        expect(heading.compareDocumentPosition(actions) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(actions.compareDocumentPosition(section.querySelector("ul") as Element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      });

      it("shows no Priority Pass on a computer", async () => {
        Object.defineProperty(navigator, "userAgent", { value: realUA, configurable: true });
        serve(reply({ priority_pass: true, airports: [connection()] }));
        render(Lounges, { segment: withApp });
        await screen.findByRole("link", { name: /Boarding pass/ });
        expect(screen.queryByRole("link", { name: /Priority Pass card/ })).toBeNull();
      });

      it("shows no Priority Pass when the household didn't choose it", async () => {
        serve(reply({ priority_pass: false, airports: [connection()] }));
        render(Lounges, { segment: withApp });
        await screen.findByRole("link", { name: /Boarding pass/ });
        expect(screen.queryByRole("link", { name: /Priority Pass card/ })).toBeNull();
      });

      it("shows no row with neither button to show", async () => {
        serve(reply({ airports: [connection()] }));
        render(Lounges, { segment: seg });
        await screen.findByRole("heading", { name: "Lounges at ORD, where you change" });
        expect(screen.queryByTestId("lounge-actions")).toBeNull();
      });
    });
  });

  describe("correcting a lounge’s access", () => {
    const KNOWN = ["Amex Centurion", "Admirals Club", "Chase Sapphire Lounge", "Priority Pass", "Capital One Lounge", "Delta Sky Club", "United Club"];
    const escape = lounge({ name: "Escape Club", terminal: "5", networks: ["Priority Pass", "other: Plaza Premium"], via: ["Priority Pass"], accessible: true });
    let served: SegmentLounges;
    let posts: Array<{ path: string; body: unknown }>;

    const wire = (read: SegmentLounges) => {
      served = read;
      posts = [];
      vi.mocked(api).mockImplementation(async (path: string, options?: { method?: string; body?: unknown }) => {
        if (path === "/api/lounge-settings") return { ollama_ready: true, searxng_url: "http://searxng.home.invalid", enabled: true, known: KNOWN, networks: ["Priority Pass"] } as never;
        if (path === "/api/lounges/corrections") { posts.push({ path, body: options?.body }); return {} as never; }
        return served as never;
      });
    };

    it("offers a control on each lounge that opens the networks pre-filled with what was read", async () => {
      wire(reply({ airports: [airport({ lounges: [escape, lounge()] })] }));
      render(Lounges, { segment: seg });
      const button = await screen.findByRole("button", { name: "Correct access for Escape Club" });
      expect(screen.getAllByRole("button", { name: /^Correct access for / })).toHaveLength(2);
      await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(button);
      const dialog = await screen.findByRole("dialog", { name: "Correct access" });
      expect(dialog).toHaveTextContent("Escape Club");
      const boxes = await within(dialog).findAllByRole("checkbox");
      expect(boxes.map((b) => b.parentElement?.textContent?.trim())).toEqual(KNOWN);
      expect(boxes.filter((b) => (b as HTMLInputElement).checked).map((b) => b.parentElement?.textContent?.trim())).toEqual(["Priority Pass"]);
      expect(dialog).toHaveTextContent("also name Plaza Premium");
      expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
      expect(within(dialog).queryByRole("button", { name: "Back to what was read" })).toBeNull();
    });

    it("saves the chosen fixed networks for that lounge and shows the reloaded list", async () => {
      wire(reply({ airports: [airport({ lounges: [escape] })] }));
      render(Lounges, { segment: seg });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.click(await screen.findByRole("button", { name: "Correct access for Escape Club" }));
      const dialog = await screen.findByRole("dialog", { name: "Correct access" });
      await user.click(await within(dialog).findByRole("checkbox", { name: "Priority Pass" }));
      await user.click(within(dialog).getByRole("checkbox", { name: "Amex Centurion" }));
      served = reply({ airports: [airport({ lounges: [lounge({ ...escape, networks: ["Amex Centurion", "other: Plaza Premium"], via: [], accessible: false, corrected: true })] })] });
      await user.click(within(dialog).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(posts).toEqual([{ path: "/api/lounges/corrections", body: { iata: "JFK", name: "Escape Club", terminal: "5", networks: ["Amex Centurion"] } }]));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Correct access" })).toBeNull());
      const row = (await screen.findByText("Escape Club")).closest("li");
      expect(row).toHaveTextContent("Not on your networks: Amex Centurion, Plaza Premium");
      expect(row).toHaveTextContent("Access corrected by your household");
    });

    it("says a lounge is corrected and goes back to what was read", async () => {
      wire(reply({ airports: [airport({ lounges: [lounge({ ...escape, networks: ["Amex Centurion"], via: [], accessible: false, corrected: true })] })] }));
      render(Lounges, { segment: seg });
      expect(await screen.findByText("Access corrected by your household")).toBeInTheDocument();
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.click(screen.getByRole("button", { name: "Correct access for Escape Club" }));
      const dialog = await screen.findByRole("dialog", { name: "Correct access" });
      await within(dialog).findAllByRole("checkbox");
      served = reply({ airports: [airport({ lounges: [escape] })] });
      await user.click(within(dialog).getByRole("button", { name: "Back to what was read" }));
      await waitFor(() => expect(posts).toEqual([{ path: "/api/lounges/corrections", body: { iata: "JFK", name: "Escape Club", terminal: "5", networks: null } }]));
      await waitFor(() => expect(screen.queryByText("Access corrected by your household")).toBeNull());
    });

    it("keeps the sheet open and says why when saving fails", async () => {
      wire(reply({ airports: [airport({ lounges: [escape] })] }));
      const inner = vi.mocked(api).getMockImplementation()!;
      vi.mocked(api).mockImplementation(async (path: string, options?: { method?: string; body?: unknown }) => {
        if (path === "/api/lounges/corrections") throw new Error("That lounge isn’t in the list for this airport.");
        return inner(path, options as never);
      });
      render(Lounges, { segment: seg });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.click(await screen.findByRole("button", { name: "Correct access for Escape Club" }));
      const dialog = await screen.findByRole("dialog", { name: "Correct access" });
      await user.click(await within(dialog).findByRole("checkbox", { name: "United Club" }));
      await user.click(within(dialog).getByRole("button", { name: "Save" }));
      expect(await within(dialog).findByRole("alert")).toHaveTextContent("isn’t in the list");
      expect(screen.getByRole("dialog", { name: "Correct access" })).toBeInTheDocument();
    });
  });
});
