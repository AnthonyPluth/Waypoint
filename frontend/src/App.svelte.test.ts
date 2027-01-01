// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ Toaster: vi.fn(), toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import { app, layout, route } from "$lib/app.svelte";
import { forgetMapkit, forgetPreload, PRELOAD_MS } from "$lib/mapkit";
import { forgetShare, openShare } from "$lib/shared-email.svelte";
import { SHARE_EVENT, WAITING_EVENT } from "$lib/sharing";
import { installPhone, installShell } from "./test/fake-shell";
import { state } from "./test/fixtures";
import App from "./App.svelte";

const go = async (hash: string) => {
  location.hash = hash;
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  await Promise.resolve();
};

beforeEach(async () => { vi.mocked(api).mockReset(); vi.mocked(api).mockResolvedValue({ trips: [], people: [], loyalty: [], guests: [] }); app.state = state(); app.bootError = ""; await go("#upcoming"); });
afterEach(() => { app.state = null; layout.wide = false; });

describe("the shell", () => {
  it("opens Upcoming, with the brand on top and every page reachable from the tab bar and the sidebar", async () => {
    render(App);
    expect(screen.getByRole("heading", { name: "Upcoming" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toHaveTextContent("Waypoint");
    const navs = screen.getAllByRole("navigation", { name: "Main" });
    expect(navs).toHaveLength(2);
    const [side, tabs] = navs;
    for (const nav of navs) {
      expect(within(nav).getByRole("link", { name: "Upcoming" })).toHaveAttribute("aria-current", "page");
      for (const page of ["Trips", "Stats", "Review"]) expect(within(nav).getByRole("link", { name: new RegExp(page) })).toHaveAttribute("href", `#${page.toLowerCase()}`);
    }
    expect(within(tabs).queryByRole("link", { name: "People" })).toBeNull();
    expect(within(tabs).queryByRole("link", { name: "Settings" })).toBeNull();
    expect(within(side).getByRole("link", { name: "People" })).toHaveAttribute("href", "#people");
    expect(within(side).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "#settings");
    await userEvent.click(within(tabs).getByRole("button", { name: "More" }));
    expect(within(tabs).getByRole("link", { name: "People" })).toHaveAttribute("href", "#people");
    expect(within(tabs).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "#settings");
  });

  it("shows what's waiting on Review in both menus", () => {
    app.state = { ...state(), review_count: 4 };
    render(App);
    for (const nav of screen.getAllByRole("navigation", { name: "Main" })) {
      expect(within(nav).getByRole("link", { name: /Review/ })).toHaveTextContent("4");
    }
  });

  it("switches page when the route changes, and marks the page you're on", async () => {
    await import("./pages/Trips.svelte");
    render(App);
    await go("#trips");
    expect(await screen.findByRole("heading", { name: "Trips" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Upcoming" })).toBeNull();
    for (const nav of screen.getAllByRole("navigation", { name: "Main" })) {
      expect(within(nav).getByRole("link", { name: "Trips" })).toHaveAttribute("aria-current", "page");
      expect(within(nav).getByRole("link", { name: "Upcoming" })).not.toHaveAttribute("aria-current");
    }
    expect(route.page).toBe("trips");
  });

  it.each([["people", "People"], ["settings", "Settings"]])("marks More, and %s inside it, while you're on that page", async (hash, name) => {
    await go(`#${hash}`);
    render(App);
    const [side, tabs] = screen.getAllByRole("navigation", { name: "Main" });
    expect(within(side).getByRole("link", { name })).toHaveAttribute("aria-current", "page");
    const more = within(tabs).getByRole("button", { name: `More (current page: ${name})` });
    expect(more).toHaveAttribute("aria-current", "true");
    expect(within(tabs).getByRole("link", { name: "Upcoming" })).not.toHaveAttribute("aria-current");
    await userEvent.click(more);
    expect(within(tabs).getByRole("link", { name })).toHaveAttribute("aria-current", "page");
  });

  it("opens More as a labelled disclosure that closes on Escape, on a tap elsewhere and on a page change", async () => {
    render(App);
    const [, tabs] = screen.getAllByRole("navigation", { name: "Main" });
    const more = within(tabs).getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(more).toHaveAttribute("aria-controls", "more-menu");
    expect(more).not.toHaveAttribute("aria-current");
    await userEvent.click(more);
    expect(more).toHaveAttribute("aria-expanded", "true");
    expect(within(tabs).getByRole("group", { name: "More pages" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(more).toHaveFocus();
    expect(within(tabs).queryByRole("group", { name: "More pages" })).toBeNull();
    await userEvent.click(more);
    await userEvent.click(document.body);
    expect(more).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(more);
    await go("#people");
    expect(more).toHaveAttribute("aria-expanded", "false");
  });

  it("opens a trip by its address, with Trips lit in both menus", async () => {
    vi.mocked(api).mockRejectedValue(new Error("No such trip"));
    await go("#trip/7");
    render(App);
    expect(await screen.findByText("No such trip")).toBeInTheDocument();
    for (const nav of screen.getAllByRole("navigation", { name: "Main" })) {
      expect(within(nav).getByRole("link", { name: "Trips" })).toHaveAttribute("aria-current", "page");
    }
  });

  it("keeps the trip route at 48 rem, offline saved trip included, until a finished trip asks for 80 rem; the flight page keeps 60 rem", async () => {
    vi.mocked(api).mockRejectedValue(new Error("No such trip"));
    await go("#trip/7");
    const { container } = render(App);
    await screen.findByText("No such trip");
    const wrapper = () => container.querySelector("main > div") as HTMLElement;
    expect(wrapper().className).not.toContain("lg:max-w-[80rem]");
    expect(wrapper().className).toContain("max-w-3xl");
    app.state = null;
    app.bootError = "Offline";
    app.offline = true;
    await screen.findByTestId("nothing-saved");
    expect(wrapper().className).toContain("max-w-3xl");
    expect(wrapper().className).not.toContain("lg:max-w-[80rem]");
    app.offline = false;
    app.bootError = "";
    app.state = state();
    layout.wide = true;
    await waitFor(() => expect(wrapper().className).toContain("lg:max-w-[80rem]"));
    await go("#trip/3/flight/7");
    await waitFor(() => expect(wrapper().className).toContain("lg:max-w-[60rem]"));
    expect(wrapper().className).not.toContain("lg:max-w-[80rem]");
    layout.wide = false;
    await go("#upcoming");
    await waitFor(() => expect(wrapper().className).toContain("lg:max-w-5xl"));
  });

  it("opens Upcoming for a route it doesn't know (an old Runway bookmark, say)", async () => {
    await go("#budget");
    render(App);
    expect(screen.getByRole("heading", { name: "Upcoming" })).toBeInTheDocument();
  });

  it("says when Waypoint can't be reached, with a way to try again", () => {
    app.state = null; app.bootError = "Can’t reach Waypoint.";
    render(App);
    expect(screen.getByText("Can’t reach Waypoint")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("a shared email", () => {
  const SHARE = { kind: "text", id: "made-up-share", text: "Your trip" };
  const asked = (posts: { type: string }[]) => posts.filter((p) => p.type === "pendingShare").length;
  const email = { subject: "Your trip", sender_domain: "mail.example", received: null, text: "Your trip", html: null, truncated: false, images: [] };
  afterEach(() => { const share = openShare(); if (share) forgetShare(share); vi.unstubAllGlobals(); });

  it("opens its page in the app that has no server, with Review lit, and is gone once you leave", async () => {
    vi.mocked(api).mockImplementation((async (path: string) => path === "/api/review/share" ? { ok: true, bookings: 0, review: 0, attached: false, on_phone: { item_id: null, suggestions: [], suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email } } : { trips: [], people: [], loyalty: [], guests: [] }) as never);
    installPhone(SHARE);
    app.state = state({ on_phone: true });
    render(App);
    await waitFor(() => expect(location.hash).toBe("#shared"));
    await go("#shared");
    expect(await screen.findByRole("heading", { name: "Shared email" })).toBeInTheDocument();
    expect(await screen.findByText("Waypoint found no booking in this email.")).toBeInTheDocument();
    for (const nav of screen.getAllByRole("navigation", { name: "Main" })) expect(within(nav).getByRole("link", { name: /Review/ })).toHaveAttribute("aria-current", "page");
    await go("#upcoming");
    await waitFor(() => expect(openShare()).toBeNull());
    await go("#shared");
    expect(screen.queryByRole("heading", { name: "Shared email" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Upcoming" })).toBeInTheDocument();
  });

  it("shows the next one that waits when you leave the one before, and lets you stay away once there is none", async () => {
    const asks: unknown[] = [];
    vi.mocked(api).mockImplementation((async (path: string, opts?: { method?: string; body?: { id?: string } }) => {
      if (path === "/api/review/share") {
        asks.push(opts?.body?.id);
        return { ok: true, bookings: 0, review: 0, attached: false, on_phone: { item_id: null, suggestions: [], suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email: { ...email, subject: `Email ${asks.length}` } } };
      }
      return { ...state({ on_phone: true }), trips: [], people: [], loyalty: [], guests: [] };
    }) as never);
    const phone = installPhone(SHARE);
    app.state = state({ on_phone: true });
    render(App);
    await go("#shared");
    expect(await screen.findByText("Email 1")).toBeInTheDocument();
    phone.reply = { version: 1, share: { ...SHARE, id: "another-share" } };
    await go("#trips");
    await waitFor(() => expect(location.hash).toBe("#shared"));
    await go("#shared");
    expect(await screen.findByText("Email 2")).toBeInTheDocument();
    await go("#trips");
    await new Promise((ok) => setTimeout(ok, 20));
    expect([location.hash, asks, openShare()]).toEqual(["#trips", ["made-up-share", "another-share"], null]);
  });

  it.each([["comes to the front with one waiting", WAITING_EVENT], ["hands one over at once", SHARE_EVENT]])("gives its place to the next once it is decided, when the app %s", async (_, told) => {
    let n = 0;
    vi.mocked(api).mockImplementation((async (path: string) => {
      if (path === "/api/review/share") return { ok: true, bookings: 0, review: 0, attached: false, on_phone: { item_id: null, suggestions: [], suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email: { ...email, subject: `Email ${++n}` } } };
      return { ...state({ on_phone: true }), trips: [], people: [], loyalty: [], guests: [] };
    }) as never);
    const phone = installPhone(SHARE);
    app.state = state({ on_phone: true });
    render(App);
    await go("#shared");
    expect(await screen.findByText("Email 1")).toBeInTheDocument();
    phone.reply = { version: 1, share: { ...SHARE, id: "another-share" } };
    window.dispatchEvent(new Event(told));
    expect(await screen.findByText("Email 2")).toBeInTheDocument();
    await new Promise((ok) => setTimeout(ok, 50));
    expect(screen.getByText("Email 2")).toBeInTheDocument();
    expect([openShare()?.body.id, location.hash]).toEqual(["another-share", "#shared"]);
  });

  it.each([["skipped", ["DELETE /api/review/5?only=1&keep_matches=1", "GET /api/review"]], ["brought back", ["GET /api/review"]]])("tells Review about a booking that was %s before it lists what waits", async (what, expected) => {
    const flight = { kind: "flight", provider: "Example Air", origin: "BOS", destination: "DEN", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05" };
    const asks: string[] = [];
    vi.mocked(api).mockImplementation((async (path: string, opts?: { method?: string }) => {
      if (path.startsWith("/api/review") && path !== "/api/review/share") asks.push(`${opts?.method ?? "GET"} ${path}`);
      if (path === "/api/review/share") return { ok: true, bookings: 0, review: 1, attached: false, on_phone: { item_id: 5, suggestions: [flight], suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email } };
      return { ...state({ on_phone: true }), trips: [], people: [], loyalty: [], guests: [], items: [], matches: [], who: [] };
    }) as never);
    const phone = installPhone(SHARE);
    app.state = state({ on_phone: true });
    render(App);
    await waitFor(() => expect(location.hash).toBe("#shared"));
    await go("#shared");
    await userEvent.click(await screen.findByRole("button", { name: "Skip BOS → DEN" }));
    if (what === "brought back") await userEvent.click(screen.getByRole("button", { name: "Undo skipping BOS → DEN" }));
    expect(asks).toEqual([]);
    await go("#review");
    expect(await screen.findByRole("heading", { name: "Review" })).toBeInTheDocument();
    await waitFor(() => expect(asks).toEqual(expected));
    expect(asked(phone.posts)).toBe(2);
  });

  it.each([["the app of a person with a server", () => installShell()], ["the app with no server", () => installPhone(SHARE)]])("is never asked for or shown while Waypoint says it is on a server, in %s, at any address", async (_, install) => {
    const phone = install();
    render(App);
    window.dispatchEvent(new Event(SHARE_EVENT));
    await go("#shared");
    await new Promise((ok) => setTimeout(ok));
    expect(asked(phone.posts)).toBe(0);
    expect(vi.mocked(api).mock.calls.filter(([path]) => path === "/api/review/share")).toEqual([]);
    expect(screen.queryByRole("heading", { name: "Shared email" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Upcoming" })).toBeInTheDocument();
  });
});

describe("preloading MapKit", () => {
  const tokenCalls = () => vi.mocked(api).mock.calls.filter(([path]) => path === "/api/mapkit/token");
  beforeEach(() => {
    forgetMapkit();
    forgetPreload();
    vi.useFakeTimers();
    vi.mocked(api).mockResolvedValue({ enabled: false } as never);
  });
  afterEach(() => { vi.useRealTimers(); });

  it("asks once, a few seconds after a signed-in open where the server has MapKit", async () => {
    app.state = state({ mapkit: true } as never);
    const { unmount } = render(App);
    await vi.advanceTimersByTimeAsync(PRELOAD_MS - 1);
    expect(tokenCalls()).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(5000);
    expect(tokenCalls()).toHaveLength(1);
    app.state = state({ mapkit: true } as never);
    await vi.advanceTimersByTimeAsync(PRELOAD_MS * 3);
    expect(tokenCalls()).toHaveLength(1);
    unmount();
  });

  it("asks for nothing when the server has no MapKit, or says nothing about it", async () => {
    for (const extra of [{ mapkit: false }, {}]) {
      app.state = state(extra as never);
      const { unmount } = render(App);
      await vi.advanceTimersByTimeAsync(PRELOAD_MS * 3);
      unmount();
    }
    expect(tokenCalls()).toHaveLength(0);
  });

  it("asks for nothing when signed out", async () => {
    app.state = state({ mapkit: true, user: null } as never);
    const { unmount } = render(App);
    await vi.advanceTimersByTimeAsync(PRELOAD_MS * 3);
    expect(tokenCalls()).toHaveLength(0);
    unmount();
  });

  it("asks for nothing while offline", async () => {
    app.state = state({ mapkit: true } as never);
    app.offline = true;
    const { unmount } = render(App);
    await vi.advanceTimersByTimeAsync(PRELOAD_MS * 3);
    app.offline = false;
    expect(tokenCalls()).toHaveLength(0);
    unmount();
  });
});
