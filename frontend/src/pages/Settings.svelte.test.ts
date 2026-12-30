// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { tick } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", async (importOriginal) => {
  const { endAppSession } = await importOriginal<typeof import("$lib/api")>();
  return { api: vi.fn(), endAppSession, newPage: vi.fn(), signInUrl: () => "/auth/login" };
});
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { toast } from "svelte-sonner";
import { api } from "$lib/api";
import { app, route } from "$lib/app.svelte";
import { flightStatus } from "$lib/flightstatus.svelte";
import * as drivingModule from "$lib/driving-routes";
import * as snapshotsModule from "$lib/map-snapshots";
import * as offlineModule from "$lib/offline";
import { state } from "../test/fixtures";
import Settings from "./Settings.svelte";

const file = (name = "backup.json.gz") => new File(["x"], name, { type: "application/gzip" });
const inspected = { created: "2026-09-01T10:00:00Z", source: "postgres", counts: { trips: 3, loyalty_ids: 2 }, current: { trips: 1 }, database: "postgres" };

const flush = async () => {
  await tick();
  await new Promise<void>((resolve) => setImmediate(resolve));
  await tick();
};
beforeEach(() => { vi.mocked(api).mockReset(); app.state = state(); });
afterEach(() => { app.state = null; flightStatus.list = null; route.sub = ""; route.query = ""; history.replaceState(null, "", "/"); });

describe("Settings flight status", () => {
  beforeEach(() => { route.sub = "account"; });

  const usage = (extra = {}) => ({ enabled: true, month: "2026-11", used: 12, limit: 400, paused: null, sources: [], statuses: [], ...extra });

  it("shows the calls used this month out of the limit", async () => {
    vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/flight-status" ? usage() : {}) as never);
    render(Settings);
    expect(await screen.findByText("12 of 400 calls used this month")).toBeInTheDocument();
    expect(within(screen.getByTestId("flight-status-usage")).getByText("Flight status")).toBeInTheDocument();
  });

  it("says it’s off without the key", async () => {
    vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/flight-status" ? usage({ enabled: false, used: 0 }) : {}) as never);
    render(Settings);
    expect(await screen.findByText("Live flight status is off. See below for how to turn it on.")).toBeInTheDocument();
  });

  it("shows each source’s calls when both are set up", async () => {
    const sources = [{ name: "aerodatabox", used: 12, limit: 400, paused: null }, { name: "flightaware", used: 5, limit: 100, paused: null }];
    vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/flight-status" ? usage({ sources }) : {}) as never);
    render(Settings);
    expect(await screen.findByText("AeroDataBox 12 of 400, FlightAware 5 of 100 calls used this month")).toBeInTheDocument();
  });

  it("shows nothing until it knows", () => {
    render(Settings);
    expect(screen.queryByTestId("flight-status-usage")).toBeNull();
  });
});

describe("Settings account", () => {
  beforeEach(() => { route.sub = "account"; });

  it("says who is signed in, with a Sign out button", () => {
    render(Settings);
    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.getByText("ada@example.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("says it runs without sign-in, and has nothing to sign out of", () => {
    app.state = state({ user: { name: null, email: null, local: true } });
    render(Settings);
    expect(screen.getByText("Running without sign-in")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete account…" })).toBeNull();
  });

  it("offers to delete the account below who is signed in, asking the server nothing until it’s opened", async () => {
    vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/account/deletion"
      ? { last_member: false, deleted_trips: [], kept_trips: 1, deleted_bookings: 0, snapshot: "made-up" } : {}) as never);
    render(Settings);
    expect(vi.mocked(api).mock.calls.map(([path]) => path)).not.toContain("/api/account/deletion");
    await userEvent.click(screen.getByRole("button", { name: "Delete account…" }));
    expect(await screen.findByText(/1 trip stays for the members who can see it/)).toBeInTheDocument();
  });

  it("signs out, then goes where the server says", async () => {
    const fake = { href: "" };
    const fetched = vi.fn();
    vi.stubGlobal("location", fake);
    vi.stubGlobal("fetch", fetched);
    vi.mocked(api).mockResolvedValue({ redirect: "/auth/signed-out" });
    render(Settings);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(api).toHaveBeenCalledWith("/auth/logout", { method: "POST" });
    await waitFor(() => expect(fake.href).toBe("/auth/signed-out"));
    expect(fetched).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("forgets the drive routes held in this tab before the session ends", async () => {
    const forget = vi.spyOn(drivingModule, "clearRouteCache");
    vi.stubGlobal("location", { href: "" });
    vi.mocked(api).mockResolvedValue({ redirect: "/auth/signed-out" });
    render(Settings);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(forget).toHaveBeenCalled());
    vi.unstubAllGlobals();
  });

  it("forgets the map addresses held in this tab before the session ends", async () => {
    const forget = vi.spyOn(snapshotsModule, "clearSnapshots");
    vi.stubGlobal("location", { href: "" });
    vi.mocked(api).mockResolvedValue({ redirect: "/auth/signed-out" });
    render(Settings);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(forget).toHaveBeenCalled());
    vi.unstubAllGlobals();
  });

  it("clears the trip saved on this device before the session ends", async () => {
    const order: string[] = [];
    vi.spyOn(offlineModule, "clearSaved").mockImplementation(async () => { order.push("cleared"); });
    vi.mocked(api).mockImplementation((async (path: string) => { order.push(path); return { redirect: "/auth/signed-out" }; }) as never);
    vi.stubGlobal("location", { href: "", pathname: "/", hash: "" });
    render(Settings);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(order).toContain("/auth/logout"));
    expect(order.indexOf("cleared")).toBeLessThan(order.indexOf("/auth/logout"));
    vi.unstubAllGlobals();
  });

  it("stays signed in, and says why, when the saved trip can't be removed", async () => {
    vi.spyOn(offlineModule, "clearSaved").mockRejectedValue(new Error("Couldn’t remove the saved trip from this device."));
    render(Settings);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn’t remove the saved trip from this device."));
    expect(api).not.toHaveBeenCalledWith("/auth/logout", expect.anything());
  });

  it("shows the version and the database", () => {
    app.state = state({ database: "postgres" });
    render(Settings);
    expect(screen.getByText("1.2.3")).toBeInTheDocument();
    expect(screen.getByText("Postgres")).toBeInTheDocument();
  });

  it("links to the privacy policy in a new tab, in a section of its own between Account and Advanced, signed in or not", () => {
    for (const user of [state().user, null]) {
      app.state = state({ user });
      const { unmount } = render(Settings);
      expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent).slice(0, 3)).toEqual(["Account", "Privacy", "Advanced: for whoever runs Waypoint"]);
      const row = within(screen.getByRole("region", { name: "Privacy" })).getByText("Privacy policy").parentElement!;
      const link = within(row).getByRole("link", { name: "Read the policy" });
      expect(link).toHaveAttribute("href", "https://anthonypluth.github.io/Waypoint/privacy/policy/");
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      unmount();
    }
  });
});

describe("Settings sign out in the iPhone app", () => {
  const swift = readFileSync("../ios/Waypoint/UnauthorizedReport.swift", "utf8");
  const appScript = swift.split('static let script = """')[1].split('"""')[0].replace("\\(handlerName)", "waypointUnauthorized");
  const PAGE = "https://waypoint.example.com/#settings/account";
  const NOT_FINISHED = "The app couldn’t finish signing out. Check your connection, then tap Sign out again.";
  const answer = (status: number) => Object.defineProperty(new Response("{}", { status }), "url", { value: "https://waypoint.example.com/api/state" });
  const send = XMLHttpRequest.prototype.send;
  let server: ReturnType<typeof vi.fn>;
  let reported: ReturnType<typeof vi.fn>;
  let page: { href: string };
  let order: string[];

  beforeEach(() => {
    route.sub = "account";
    order = [];
    page = { href: PAGE, origin: "https://waypoint.example.com", pathname: "/", search: "", hash: "#settings/account" } as { href: string };
    server = vi.fn(async (path: string) => { order.push(path); return answer(401); });
    reported = vi.fn();
    vi.mocked(toast.error).mockClear();
    vi.spyOn(offlineModule, "clearSaved").mockImplementation(async () => { order.push("cleared"); });
    vi.mocked(api).mockImplementation((async (path: string) => { if (path === "/auth/logout") order.push(path); return { redirect: "https://id.example.com/logout" }; }) as never);
    vi.stubGlobal("location", page);
    vi.stubGlobal("fetch", server);
    vi.stubGlobal("webkit", { messageHandlers: { waypointUnauthorized: { postMessage: reported } } });
    (0, eval)(appScript);
  });
  afterEach(() => { vi.unstubAllGlobals(); XMLHttpRequest.prototype.send = send; });

  const signOut = async () => {
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Sign out" })).toBeEnabled());
  };

  it("makes the one request whose 401 the app takes as the end of its own session, and leaves the page to the app", async () => {
    render(Settings);
    await signOut();
    expect(order).toEqual(["cleared", "/auth/logout", "/api/state"]);
    expect(reported.mock.calls).toEqual([[{ status: 401, path: "/api/state" }]]);
    expect(page.href).toBe(PAGE);
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("says so, and ends nothing, when Waypoint can’t be reached", async () => {
    vi.mocked(api).mockRejectedValue(new Error("Can’t reach Waypoint. Check your connection and try again."));
    render(Settings);
    await signOut();
    expect(toast.error).toHaveBeenCalledWith("Can’t reach Waypoint. Check your connection and try again.");
    expect(server).not.toHaveBeenCalled();
    expect(reported).not.toHaveBeenCalled();
    expect(page.href).toBe(PAGE);
  });

  it("says so when the app can’t be told, and signing out again finishes it", async () => {
    server.mockRejectedValueOnce(new TypeError("Load failed")).mockResolvedValueOnce(answer(502)).mockResolvedValueOnce(answer(200));
    render(Settings);
    for (const times of [1, 2, 3]) {
      await signOut();
      expect(vi.mocked(toast.error).mock.calls).toEqual(Array(times).fill([NOT_FINISHED]));
      expect(reported).not.toHaveBeenCalled();
      expect(page.href).toBe(PAGE);
    }
    await signOut();
    expect(reported).toHaveBeenCalledOnce();
    expect(toast.error).toHaveBeenCalledTimes(3);
  });
});

describe("Settings sections", () => {
  const SECTIONS = [
    ["Account", "#settings/account"], ["Mail & review", "#settings/mail"], ["Photos", "#settings/photos"], ["Travel preferences", "#settings/travel"],
    ["Offline & notifications", "#settings/offline"], ["Connected assistants", "#settings/assistants"], ["Backup & import", "#settings/backup"],
  ];
  const index = () => within(screen.getByRole("navigation", { name: "Settings sections" }));
  const links = () => index().getAllByRole("link");
  const switcher = () => index().getByRole("button");
  const list = () => document.getElementById("settings-sections")!;
  const isOpen = () => {
    const open = switcher().getAttribute("aria-expanded") === "true";
    expect(list().classList.contains("hidden")).toBe(!open);
    return open;
  };

  it("opens on Account, marked as the current section, with no page in between", () => {
    render(Settings);
    expect(screen.getByRole("heading", { level: 1, name: "Account" })).toBeInTheDocument();
    expect(screen.getByText("Signed in as")).toBeInTheDocument();
    expect(links().filter((a) => a.getAttribute("aria-current") === "page").map((a) => a.textContent)).toEqual(["Account"]);
    expect(screen.queryByRole("heading", { name: "Settings" })).toBeNull();
  });

  it("leaves the address and the history alone when it opens on Account", async () => {
    history.replaceState(null, "", "/#settings");
    const entries = history.length;
    render(Settings);
    await flush();
    expect(location.hash).toBe("#settings");
    expect(history.length).toBe(entries);
  });

  it.each(["", "account", "mail", "photos", "travel", "offline", "assistants", "backup"])("lists all seven sections once, each by its address, on #settings/%s", (sub) => {
    route.sub = sub;
    render(Settings);
    expect(links().map((a) => [a.textContent, a.getAttribute("href")])).toEqual(SECTIONS);
    expect(screen.queryByRole("link", { name: "All settings" })).toBeNull();
  });

  it("names the current section on the button that opens the list, closed to begin with", () => {
    route.sub = "travel";
    render(Settings);
    expect(switcher()).toHaveAccessibleName("Settings section: Travel preferences");
    expect(switcher()).toHaveAttribute("aria-controls", "settings-sections");
    expect(isOpen()).toBe(false);
  });

  it("opens the list from the button and closes it again", async () => {
    render(Settings);
    await userEvent.click(switcher());
    expect(isOpen()).toBe(true);
    await userEvent.click(switcher());
    expect(isOpen()).toBe(false);
  });

  it("closes the list on Escape and puts focus back on the button", async () => {
    render(Settings);
    await userEvent.click(switcher());
    index().getByRole("link", { name: "Photos" }).focus();
    await userEvent.keyboard("{Escape}");
    expect(isOpen()).toBe(false);
    expect(switcher()).toHaveFocus();
  });

  it("closes the list on a tap elsewhere, after what was tapped has worked", async () => {
    vi.mocked(api).mockResolvedValue({});
    render(Settings);
    await userEvent.click(switcher());
    const signOut = screen.getByRole("button", { name: "Sign out" });
    const seen: boolean[] = [];
    signOut.addEventListener("click", () => seen.push(isOpen()));
    vi.stubGlobal("location", { href: "" });
    await userEvent.click(signOut);
    vi.unstubAllGlobals();
    expect(seen).toEqual([true]);
    expect(isOpen()).toBe(false);
  });

  it.each(["Mail & review", "Account"])("closes the list when %s is chosen, the current section included", async (name) => {
    render(Settings);
    await userEvent.click(switcher());
    await userEvent.click(index().getByRole("link", { name }));
    expect(isOpen()).toBe(false);
    expect(switcher()).toHaveFocus();
  });

  it("closes the list when the section changes some other way, such as Back", async () => {
    route.sub = "mail";
    render(Settings);
    await userEvent.click(switcher());
    expect(isOpen()).toBe(true);
    route.sub = "photos";
    await flush();
    expect(isOpen()).toBe(false);
    expect(switcher()).toHaveAccessibleName("Settings section: Photos");
  });

  it("shows each group's sections on its own page", () => {
    const heading = (name: string) => screen.queryByRole("heading", { name });
    const open = (sub: string) => { route.sub = sub; return render(Settings); };
    let view = open("mail");
    expect(heading("Gmail")).not.toBeNull();
    expect(heading("AI")).not.toBeNull();
    expect(heading("Account")).toBeNull();
    expect(heading("Photos")).toBeNull();
    view.unmount();
    view = open("photos");
    expect(screen.getByRole("heading", { level: 2, name: "Photos" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Photos" })).toBeInTheDocument();
    expect(index().getByRole("link", { name: "Photos" })).toHaveAttribute("aria-current", "page");
    expect(heading("Gmail")).toBeNull();
    view.unmount();
    view = open("travel");
    for (const name of ["Home", "Distances"]) expect(heading(name)).not.toBeNull();
    expect(heading("Gmail")).toBeNull();
    expect(heading("Brand logos")).toBeNull();
    view.unmount();
    view = open("offline");
    for (const name of ["Offline access", "Reminders and calendar"]) expect(heading(name)).not.toBeNull();
    view.unmount();
    view = open("assistants");
    expect(heading("AI assistants (MCP)")).not.toBeNull();
    view.unmount();
    view = open("backup");
    for (const name of ["Data", "Import past flights"]) expect(heading(name)).not.toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Backup & import" })).toBeInTheDocument();
    view.unmount();
  });

  it("marks the current category and keeps the other sections within reach", () => {
    route.sub = "travel";
    render(Settings);
    expect(index().getByRole("link", { name: "Travel preferences" })).toHaveAttribute("aria-current", "page");
    expect(index().getByRole("link", { name: "Mail & review" })).toHaveAttribute("href", "#settings/mail");
    expect(index().getByRole("link", { name: "Mail & review" })).not.toHaveAttribute("aria-current");
  });

  it("keeps advanced app information without duplicating People navigation", () => {
    route.sub = "account";
    render(Settings);
    expect(screen.getByRole("heading", { name: "Advanced: for whoever runs Waypoint" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open People" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Household" })).toBeNull();
  });

  it("opens an old Data link on Backup & import", () => {
    route.sub = "data";
    render(Settings);
    expect(screen.getByRole("heading", { level: 1, name: "Backup & import" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download backup" })).toBeInTheDocument();
  });

  it("opens on Account for a section it doesn't have", () => {
    route.sub = "nope";
    render(Settings);
    expect(screen.getByRole("heading", { level: 1, name: "Account" })).toBeInTheDocument();
    expect(index().getByRole("link", { name: "Account" })).toHaveAttribute("aria-current", "page");
  });

  it("opens on the mail group when Google sends you back", () => {
    history.replaceState(null, "", "/?gmail=connected#settings");
    render(Settings);
    expect(screen.getByRole("heading", { level: 1, name: "Mail & review" })).toBeInTheDocument();
  });

  it("leaves the mail group for Account after Google sends you back", async () => {
    history.replaceState(null, "", "/?gmail=connected#settings");
    route.sub = "";
    render(Settings);
    await waitFor(() => expect(location.hash).toBe("#settings/mail"));
    route.sub = "";
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Account" })).toBeInTheDocument());
  });
});

describe("Settings photos", () => {
  beforeEach(() => { route.sub = "photos"; });

  it("puts Photo sharing under the library cards, for the people the viewer acts for", async () => {
    vi.mocked(api).mockImplementation(async (path: string) => {
      if (path === "/api/photo-sources") return { sources: [], permissions: [] } as never;
      if (path === "/api/photo-grants") return { people: [{ person_id: 1, prefs: { default_scope: "only_me", share_all: false }, count_token: "a".repeat(32), trips: [] }] } as never;
      if (path === "/api/people") return { people: [] } as never;
      return {} as never;
    });
    render(Settings);
    const sharing = await screen.findByRole("heading", { level: 2, name: "Photo sharing" });
    const cards = screen.getByRole("heading", { level: 2, name: "Photos" });
    expect(cards.compareDocumentPosition(sharing) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await screen.findByRole("checkbox", { name: /Share on all my trips/ })).toBeInTheDocument();
  });

  it("shows a child whose first library was just connected under Whose sharing, without reopening the page", async () => {
    let connected = false;
    const grant = (person_id: number) => ({ person_id, prefs: { default_scope: "only_me", share_all: false }, count_token: "a".repeat(32), sources: [], eligible: [], trips: [] });
    const people = [{ id: 1, display_name: "Jane Doe", first_name: "Jane", legal_name: null, aliases: [], member: true, links: [] }, { id: 3, display_name: "June Doe", first_name: "June", legal_name: null, aliases: [], member: false, links: [] }];
    vi.mocked(api).mockImplementation(async (path: string, opts?: { method?: string }) => {
      if (path === "/api/photo-sources" && opts?.method === "POST") { connected = true; return { id: 9 } as never; }
      if (path === "/api/photo-sources/test") return { name: "June", same_account: null } as never;
      if (path === "/api/photo-sources") return { sources: [], permissions: ["asset.read"] } as never;
      if (path === "/api/photo-grants") return { people: connected ? [grant(1), grant(3)] : [grant(1)] } as never;
      if (path === "/api/people") return { people } as never;
      return {} as never;
    });
    const user = userEvent.setup();
    render(Settings);
    await screen.findByRole("checkbox", { name: /Share on all my trips/ });
    expect(screen.queryByRole("group", { name: "Whose sharing" })).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Connect" }));
    await user.selectOptions(screen.getByLabelText("Whose library"), "3");
    await user.type(screen.getByLabelText("Immich address"), "https://immich.brook.example");
    await user.type(screen.getByLabelText("API key"), "madeUpKeyNumberOne0123456789abcdefghij");
    await user.click(screen.getByRole("button", { name: "Test" }));
    await user.click(await screen.findByRole("button", { name: "Save" }).then(async (b) => { await waitFor(() => expect(b).toBeEnabled()); return b; }));
    const switcher = await screen.findByRole("group", { name: "Whose sharing" });
    expect(within(switcher).getByRole("button", { name: "June Doe" })).toBeInTheDocument();
  });

  it("leaves Photo sharing out of the other groups", () => {
    route.sub = "travel";
    vi.mocked(api).mockImplementation(async () => ({}) as never);
    render(Settings);
    expect(screen.queryByRole("heading", { name: "Photo sharing" })).toBeNull();
    expect(vi.mocked(api).mock.calls.some(([path]) => path === "/api/photo-grants")).toBe(false);
  });
});

describe("Settings data", () => {
  beforeEach(() => { route.sub = "backup"; });

  it("links to the backup download and says when the last one was", () => {
    app.state = state({ last_backup: new Date().toISOString() });
    render(Settings);
    expect(screen.getByRole("link", { name: "Download backup" })).toHaveAttribute("href", "/api/backup");
    expect(screen.getByText(/Last backup/)).toBeInTheDocument();
  });

  it("says when no backup has been downloaded", () => {
    render(Settings);
    expect(screen.getByText(/No backup downloaded yet/)).toBeInTheDocument();
  });

  it("reads a chosen file and shows what it holds before anything is replaced", async () => {
    vi.mocked(api).mockResolvedValue(inspected);
    const { container } = render(Settings);
    const restore = screen.getByRole("button", { name: "Restore…" });
    expect(restore).toBeDisabled();
    await userEvent.upload(container.querySelector("[aria-labelledby=data-title] input[type=file]")!, file());
    const summary = await screen.findByTestId("backup-summary");
    expect(summary).toHaveTextContent("5 rows");
    expect(summary).toHaveTextContent("loyalty ids");
    expect(restore).toBeEnabled();
    expect(api).toHaveBeenCalledWith("/api/backup/inspect", expect.objectContaining({ method: "POST" }));
  });

  it("says why a file can't be read", async () => {
    vi.mocked(api).mockRejectedValue(new Error("Couldn’t read that backup (400)"));
    const { container } = render(Settings);
    await userEvent.upload(container.querySelector("[aria-labelledby=data-title] input[type=file]")!, file());
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn’t read that backup");
    expect(screen.getByRole("button", { name: "Restore…" })).toBeDisabled();
  });

  it("restores only after RESTORE is typed, then reports the safety copy and unreadable secrets", async () => {
    vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/restore"
      ? { ok: true, created: "2026-09-01T10:00:00Z", source: "postgres", counts: {}, safety_copy: "/data/before-restore.gz", unreadable_secrets: ["mail_password"] }
      : path === "/api/state" ? state() : inspected) as never);
    const { container } = render(Settings);
    await userEvent.upload(container.querySelector("[aria-labelledby=data-title] input[type=file]")!, file());
    await userEvent.click(await screen.findByRole("button", { name: "Restore…" }));
    const go = await screen.findByRole("button", { name: "Restore" });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox"), "RESTORE");
    await userEvent.click(go);
    expect(await screen.findByText("/data/before-restore.gz")).toBeInTheDocument();
    expect(screen.getByText(/mail_password/)).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/restore", expect.objectContaining({ method: "POST" }));
  });
});

describe("Settings photos, sharing and Needs a look stay together", () => {
  beforeEach(() => { route.sub = "photos"; });

  const people = [
    { id: 1, display_name: "Jane Doe", first_name: "Jane", legal_name: null, aliases: [], member: true, links: [] },
  ];
  const sharedTrip = (trip_id: number, name: string) => ({ trip_id, name, start_date: "2025-09-06", end_date: "2025-09-20", state: "shared", scope: "only_me", count: 12, removed_count: 0 });
  const photo = (candidates: { id: number; name: string }[]) => ({
    id: 21, person_id: 1, trip_id: null, kind: "image", taken_local: "2026-09-13T17:40:00", zone: null, latitude: null, longitude: null, location_source: null, segment_id: null,
    match: "ambiguous", distance_km: null, cluster: null, removed_at: null, candidates,
  });
  const source = (photos: number) => ({ id: 7, person_id: 1, url: "https://immich.example", label: null, status: "ok", mine: true, last_sync: "2026-11-06T11:12:00+00:00", last_error: null, photos, trips: 2 });

  function serve() {
    const world = { trips: [sharedTrip(10, "Canyon weekend"), sharedTrip(11, "Redstone weekend")], photos: 30 };
    vi.mocked(api).mockImplementation(async (path: string, opts?: { method?: string }) => {
      if (path === "/api/photo-sources") return { sources: [source(world.photos)], permissions: [] } as never;
      if (path === "/api/people") return { people } as never;
      if (path === "/api/photos/review") return { photos: [photo(world.trips.map((t) => ({ id: t.trip_id, name: t.name })))] } as never;
      if (path === "/api/photo-grants") return { people: [{ person_id: 1, prefs: { default_scope: "only_me", share_all: false }, count_token: "a".repeat(32), sources: [{ id: 7, status: "ok" }], eligible: [], trips: world.trips }] } as never;
      if (path.startsWith("/api/trips/11/photo-sharing") && opts?.method === "DELETE") { world.trips = world.trips.filter((t) => t.trip_id !== 11); world.photos = 18; return {} as never; }
      return {} as never;
    });
    return world;
  }

  it("stopping sharing on a trip takes it off the Needs a look choices and updates the library’s counts, without a reload", async () => {
    serve();
    const user = userEvent.setup();
    render(Settings);
    expect(await screen.findByText("Fits two trips: Canyon weekend and Redstone weekend.")).toBeInTheDocument();
    expect(screen.getByText(/· 30 photos on 2 trips$/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Stop sharing on Redstone weekend" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Stop sharing" }));
    expect(await screen.findByText("Could belong to Canyon weekend.")).toBeInTheDocument();
    expect(screen.getByText(/· 18 photos on 2 trips$/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Stop sharing on Redstone weekend" })).toBeNull());
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/photos/review")).toHaveLength(2);
  });

  it("a library change still reloads Photo sharing, and neither side reloads the other in a loop", async () => {
    serve();
    const user = userEvent.setup();
    render(Settings);
    await screen.findByText("Fits two trips: Canyon weekend and Redstone weekend.");
    await user.click(screen.getByRole("button", { name: "Pause, Jane Doe’s library" }));
    await waitFor(() => expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/photo-grants")).toHaveLength(2));
    await flush();
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/photo-grants")).toHaveLength(2);
    expect(vi.mocked(api).mock.calls.filter(([p]) => p === "/api/photos/review")).toHaveLength(2);
  });
});
