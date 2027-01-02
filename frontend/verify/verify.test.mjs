import { afterAll, describe, expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { APPLE_MAPS_URLS, auditable, baseFor, CHROMIUM_ARGS, checksAfter, contextOptions, DEFAULT_VIEWPORTS, fakeAirborne, fakeAirportDelays, fakeArchive, fakeBookings, fakeConnection, fakeImmichSource, fakeImmichTest, fakeResumeCheck, findChromium, flowProblems, FROZEN_NOW, heroFile, IMAGE_VIEWPORTS, launchOptions, lengthenNames, localBase, OFFLINE_SAVED, OPENED_PAGES, PAGES, pageBase, PHONE_AGENT, readFlows, recheck, runStep, screenshotFile, SIGNED_PAGES, snapshotStandIn, standInForApple, unknownPages, VIEWPORTS, VIRTUAL_AUTHENTICATOR, writesImage } from "./verify.mjs";

describe("fakeConnection", () => {
  it("turns a departure reply into one that lists only the airport where you change, with Priority Pass ticked", () => {
    const reply = { enabled: true, priority_pass: false, terminal: "3", gate: "A12", nearest: {}, airports: [{ iata: "LHR", role: "departure", failed: false, lounges: [] }] };
    const made = fakeConnection(reply);
    expect(made.airports.map((a) => [a.iata, a.role])).toEqual([["JFK", "connection"]]);
    expect(made.airports[0].lounges.map((l) => l.accessible)).toEqual([true, true, false]);
    expect([made.priority_pass, made.gate, made.nearest]).toEqual([true, null, null]);
  });
});

describe("lengthenNames", () => {
  it("adds the suffix to the names a list shows, at any depth, and leaves the rest of the reply as it was", () => {
    const reply = { year: null, flights: { airlines: [{ code: "DL", name: "Delta", flights: 7 }] }, stays: { hotels: [{ name: "Quay", stays: 1 }],
      longest: { hotel: "Harbour", city: "London", nights: 4, start_local: "2026-06-02T15:00" } }, places: { countries: [{ name: "US", visits: 3 }] } };
    expect(lengthenNames(reply, " (long)")).toEqual({ year: null, flights: { airlines: [{ code: "DL", name: "Delta (long)", flights: 7 }] },
      stays: { hotels: [{ name: "Quay (long)", stays: 1 }], longest: { hotel: "Harbour (long)", city: "London (long)", nights: 4, start_local: "2026-06-02T15:00" } },
      places: { countries: [{ name: "US (long)", visits: 3 }] } });
  });

  it("leaves codes, numbers and nulls alone", () => {
    expect(lengthenNames({ code: "JFK", longest: null, count: 2 }, "!")).toEqual({ code: "JFK", longest: null, count: 2 });
    expect(lengthenNames([], "!")).toEqual([]);
  });
});

describe("the audit step", () => {
  it("passes when the audit finds nothing and fails with what it finds", async () => {
    await expect(runStep({}, { audit: true }, undefined, undefined, async () => [])).resolves.toBeUndefined();
    await expect(runStep({}, { audit: true }, undefined, undefined, async () => ["color-contrast: nav"])).rejects.toThrow("a11y color-contrast: nav");
  });

  it("says so when no audit is available to run it", async () => {
    await expect(runStep({}, { audit: true })).rejects.toThrow("no audit");
  });
});

describe("flowProblems", () => {
  const ok = { name: "open-settings", page: "upcoming", steps: [{ goto: "#settings" }, { click: "text=Settings", timeout: 500 }] };

  it("accepts a well formed flow", () => expect(flowProblems(ok)).toEqual([]));

  it("names what is wrong, step by step", () => {
    expect(flowProblems({ steps: [] })).toEqual(["needs a name of letters, digits, - or _", "needs a list of steps"]);
    const bad = flowProblems({ ...ok, steps: [{ click: "a", goto: "#b" }, { fill: "text" }, { drag: "x" }] });
    expect(bad).toHaveLength(3);
    expect(bad[0]).toMatch(/step 1 must have exactly one of/);
    expect(bad[1]).toBe("step 2: fill takes a object");
    expect(bad[2]).toMatch(/step 3 must have exactly one of/);
  });

  it("takes a click that only happens when the element shows up", () => {
    expect(flowProblems({ ...ok, steps: [{ click_if_present: "text=Settings", timeout: 500 }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ click_if_present: { selector: "a" } }] })).toEqual(["step 1: click_if_present takes a string"]);
  });

  it("takes a selector to hover", () => {
    expect(flowProblems({ ...ok, steps: [{ hover: "li.row" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ hover: true }] })).toEqual(["step 1: hover takes a string"]);
  });

  it("needs a selector and a file name for a download", () => {
    expect(flowProblems({ ...ok, steps: [{ download: { selector: "button", name: "saved-image" } }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ download: { selector: "button" } }] })).toEqual(["step 1: download needs a selector and a name of letters, digits, - or _"]);
    expect(flowProblems({ ...ok, steps: [{ download: { name: "saved-image" } }] })).toEqual(["step 1: download needs a selector and a name of letters, digits, - or _"]);
    expect(flowProblems({ ...ok, steps: [{ download: { selector: "button", name: "../x" } }] })).toHaveLength(1);
  });

  it("takes an option to select by its position", () => {
    expect(flowProblems({ ...ok, steps: [{ select: { selector: "select", index: 2 } }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ select: "x" }] })).toEqual(["step 1: select takes a object"]);
  });

  it("takes a file to upload and an element to scroll to", () => {
    const steps = [{ upload: { selector: "input[type=file]", file: "tests/fixtures/flight_import/flighty.csv" } }, { scroll_to: "#import-title" }];
    expect(flowProblems({ ...ok, steps })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ upload: "x" }] })).toEqual(["step 1: upload takes a object"]);
  });

  it("takes an element to scroll under the tab bar", () => {
    expect(flowProblems({ ...ok, steps: [{ scroll_under_bar: "button" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ scroll_under_bar: true }] })).toEqual(["step 1: scroll_under_bar takes a string"]);
  });

  it("takes an audit of the page where the flow has scrolled to", () => {
    expect(flowProblems({ ...ok, steps: [{ audit: true }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ audit: "yes" }] })).toEqual(["step 1: audit takes a boolean"]);
  });

  it("takes a suffix for the names of a list, to check a long one's layout", () => {
    expect(flowProblems({ ...ok, steps: [{ long_names: ", a long name" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ long_names: 3 }] })).toEqual(["step 1: long_names takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_labels: "Japan 2026, Taxes" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_labels: 3 }] })).toEqual(["step 1: fake_labels takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_ignored: "news.example, deals.example" }, { fake_ignore: "news.example" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_ignored: 3 }] })).toEqual(["step 1: fake_ignored takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_ignore: true }] })).toEqual(["step 1: fake_ignore takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_dismiss: true }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_dismiss: "yes" }] })).toEqual(["step 1: fake_dismiss takes a boolean"]);
    expect(flowProblems({ ...ok, steps: [{ fake_destination: "Colorado & Texas" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_destination: 3 }] })).toEqual(["step 1: fake_destination takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_first_run: "connect" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_first_run: true }] })).toEqual(["step 1: fake_first_run takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_merge_warning: "Sam Doe | Mia Doe" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_merge_warning: 3 }] })).toEqual(["step 1: fake_merge_warning takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ clock: "2026-08-31T12:00:00Z" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ clock: 3 }] })).toEqual(["step 1: clock takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_immich: "Demo Person" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_immich: true }] })).toEqual(["step 1: fake_immich takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_archive: 400 }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_archive: "400" }] })).toEqual(["step 1: fake_archive takes a number"]);
    expect(flowProblems({ ...ok, steps: [{ fake_bookings: "past" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_bookings: true }] })).toEqual(["step 1: fake_bookings takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_flight_status: "in-the-air" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_flight_status: true }] })).toEqual(["step 1: fake_flight_status takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_airport_delays: "arrival" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_airport_delays: true }] })).toEqual(["step 1: fake_airport_delays takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_photo_limit: 2 }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_photo_limit: "2" }] })).toEqual(["step 1: fake_photo_limit takes a number"]);
    expect(flowProblems({ ...ok, steps: [{ fake_shell: "saved" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_shell: true }] })).toEqual(["step 1: fake_shell takes a string"]);
    expect(flowProblems({ ...ok, steps: [{ fake_shared_email: "found" }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_shared_email: true }] })).toEqual(["step 1: fake_shared_email takes a string"]);
  });

  it("makes a delayed flight status one of a flight six minutes late that is in the air, fetched a minute before now", () => {
    const delayed = { segment_id: 4, state: "delayed", dep_scheduled: "2026-06-19T11:30", dep_estimated: "2026-06-19T12:20", dep_actual: null, arr_scheduled: "2026-06-19T14:35", arr_estimated: "2026-06-19T15:25", arr_actual: null, arr_gate: null, delay_minutes: 50, dep_gate: "A12" };
    const now = Date.parse("2026-06-19T14:35:00Z");
    expect(fakeAirborne(delayed, now)).toEqual({
      ...delayed, state: "departed", dep_actual: "2026-06-19T11:36", dep_estimated: null, arr_estimated: "2026-06-19T14:35", arr_gate: "A3", delay_minutes: null, fetched_at: "2026-06-19T14:34:00.000Z",
    });
  });

  it("gives the demo's one delayed flight two delays at its arrival airport, five minutes old, and no other flight any", () => {
    const made = fakeAirportDelays({ statuses: [{ segment_id: 3, state: "landed" }, { segment_id: 4, state: "delayed" }] }, Date.parse("2026-06-19T14:35:00Z"));
    expect(made.flights.map((f) => [f.segment_id, f.as_of, f.delays.map((d) => [d.airport, d.kind])])).toEqual([[4, "2026-06-19T14:30:00.000Z", [["JFK", "arrivals"], ["JFK", "ground_delay"]]]]);
  });

  it("makes a made-up archive of the asked size from a trip of the demo, with ids of their own", () => {
    const model = { id: 7, name: "Demo", segments: [{ id: 70, trip_id: 7, provider: "X" }] };
    const made = fakeArchive([model], 120);
    expect(made).toHaveLength(120);
    expect(new Set(made.map((t) => t.id)).size).toBe(120);
    expect(made.every((t) => t.id > 7 && t.segments[0].trip_id === t.id)).toBe(true);
    expect(fakeArchive([], 5)).toEqual([]);
  });

  it("adds a train, a rental car, parking, a visit and a changed stay to a trip, with ids of their own, and leaves a trip with no bookings as it is", () => {
    const model = { id: 4, start_date: "2025-06-12", segments: [{ id: 40, kind: "flight", status: "confirmed", start_local: "2025-06-12T09:00", end_local: "2025-06-12T10:00", travelers: [] }] };
    const made = fakeBookings(model);
    expect(made.segments.map((s) => [s.kind, s.status])).toEqual([["flight", "confirmed"], ["train", "confirmed"], ["car", "confirmed"], ["parking", "confirmed"], ["visit", "confirmed"], ["hotel", "changed"]]);
    expect(new Set(made.segments.map((s) => s.id)).size).toBe(6);
    expect(made.segments.every((s) => s.trip_id === 4 || s.id === 40)).toBe(true);
    expect(made.segments[5].end_local).toBe("2025-06-15T11:00");
    const empty = { id: 5, start_date: null, segments: [] };
    expect(fakeBookings(empty)).toBe(empty);
  });

  it("answers an Immich test with a made-up user, a refused key or an unreachable server, and makes the library a save would", () => {
    expect(fakeImmichTest("Demo Person")).toEqual({ status: 200, json: { name: "Demo Person", same_account: null } });
    expect(fakeImmichTest("refused")).toMatchObject({ status: 400, json: { error: expect.stringContaining("didn’t accept") } });
    expect(fakeImmichTest("unreachable")).toMatchObject({ status: 502 });
    expect(fakeImmichSource({ person_id: 3, url: "https://photos.immich.example/", key: "secret" }, 9000)).toEqual({ id: 9000, person_id: 3, url: "https://photos.immich.example",
      label: null, status: "ok", mine: true, last_sync: null, last_error: null, photos: 0, trips: 0 });
  });

  it("asks about a resume with a count that grows, and a snapshot that changes, after the trips change", () => {
    expect(flowProblems({ ...ok, steps: [{ fake_resume: 12 }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ fake_resume: "12" }] })).toEqual(["step 1: fake_resume takes a number"]);
    const before = fakeResumeCheck(12, 0, [3, 4]);
    const after = fakeResumeCheck(12, 1, [3, 4]);
    expect(before).toMatchObject({ asks: true, count: 12, grants: [{ trip_id: 3 }, { trip_id: 4 }] });
    expect(after.count).toBe(15);
    expect(after.snapshot).not.toBe(before.snapshot);
    expect(before.snapshot).toHaveLength(32);
  });

  it("takes a download to click and save, named", () => {
    expect(flowProblems({ ...ok, steps: [{ download: { selector: "button", name: "saved-image" } }] })).toEqual([]);
    expect(flowProblems({ ...ok, steps: [{ download: "x" }] })).toEqual(["step 1: download takes a object"]);
  });

  it("takes phone_agent as true or false", () => {
    expect(flowProblems({ ...ok, phone_agent: true })).toEqual([]);
    expect(flowProblems({ ...ok, phone_agent: "yes" })).toEqual(["phone_agent is true or false"]);
  });
  it("takes the laptop, wide and zoomed viewports a flow asks for", () => expect(flowProblems({ ...ok, viewports: ["laptop", "wide", "zoomed"] })).toEqual([]));
  it("rejects a viewport it doesn't know", () => expect(flowProblems({ ...ok, viewports: ["watch"] })).toEqual(["unknown viewport watch"]));

  it("rejects a page the app doesn't have, so a typo can't pass for a clean run", () => {
    expect(flowProblems({ ...ok, page: "setings" })).toEqual(["unknown page setings"]);
    expect(unknownPages(["upcoming", "setings"])).toEqual(["setings"]);
    expect(unknownPages(PAGES)).toEqual([]);
  });

  it("rejects a scheme: the app is dark only", () => {
    expect(flowProblems({ ...ok, scheme: "dark" })).toEqual(["scheme is not an option: the app is dark only"]);
    expect(flowProblems(ok)).toEqual([]);
  });

  it("has the app's pages", () => expect(PAGES).toEqual(["upcoming", "trips", "trip", "flight", "stats", "people", "review", "settings", "lounges", "flightaware", "reminders", "settingsapp", "layover", "bookings", "replay", "tripmap", "shared", "sharedmissing", "design", "oauth-approve"]));

  it("opens the trip page on the signed-in server, from the trips list", () => {
    expect(SIGNED_PAGES).toEqual(["trip"]);
    expect(OPENED_PAGES.settings.from).toBe("settings");
    expect(OPENED_PAGES.settings.tapIfPresent).toContain("settings-sections");
    expect(OPENED_PAGES.settings.ready).toContain("#settings-sections >> visible=true");
    expect(OPENED_PAGES.flightaware.from).toBe("settings/account");
    expect(OPENED_PAGES.flightaware.ready).toContain("#flightstatus-title");
    expect(OPENED_PAGES.reminders.from).toBe("settings/offline");
    expect(OPENED_PAGES.reminders.ready).toContain("[data-testid='ntfy']");
    expect(OPENED_PAGES.settingsapp).toMatchObject({ from: "settings/offline", shell: "saved" });
    expect(OPENED_PAGES.settingsapp.ready).toContain("[data-testid='lock-screen-flight'] [role='switch']");
    expect(OPENED_PAGES.lounges.from).toBe("settings/travel");
    expect(OPENED_PAGES.lounges.ready).toContain("#lounges-title");
    expect(OPENED_PAGES.trip.from).toBe("trips");
    expect(OPENED_PAGES.trip.ready).toContain("[data-testid='trip-hero'] img");
    expect(OPENED_PAGES.tripmap.from).toBe("upcoming");
    expect(OPENED_PAGES.tripmap.ready).toContain("[data-testid='trip-map'] [data-stops] span");
    expect([OPENED_PAGES.shared.shared, OPENED_PAGES.sharedmissing.shared]).toEqual(["found", "missing"]);
    expect(OPENED_PAGES.flight.from).toBe("trips");
    expect(OPENED_PAGES.flight.tap).toBe("a[data-flight-link]:has-text('LHR → JFK')");
    expect(OPENED_PAGES.flight.expand).toBeUndefined();
    expect(OPENED_PAGES.flight.follow).toBeUndefined();
    expect(OPENED_PAGES.flight.ready).toContain("[data-testid='flight-booking']");
    expect(OPENED_PAGES.flight.ready).toContain("[data-testid='flight-live']");
    expect(OPENED_PAGES.flight.airportDelays).toBe("arrival");
    expect(OPENED_PAGES.flight.ready).toContain("[data-testid='airport-delays'] li");
    expect(OPENED_PAGES.layover.airportDelays).toBeUndefined();
    expect(OPENED_PAGES.flight.ready).toContain("[data-testid='lounges'][data-airport='LHR'] li");
    expect(OPENED_PAGES.replay.from).toBe("trips?year=2025");
    expect(OPENED_PAGES.replay.still).toBe("input[aria-label='Position along the route']");
    expect(OPENED_PAGES.replay.ready).toContain("[data-mapkit] [data-stop='San Francisco'] svg");
    expect(pageBase({ base: "http://a", signedBase: "http://b" }, "trip")).toBe("http://b");
    expect(pageBase({ base: "http://a", signedBase: "http://b" }, "trips")).toBe("http://a");
    expect(() => pageBase({ base: "http://a" }, "trip")).toThrow("page trip needs the signed-in demo server");
  });
});

describe("screenshotFile", () => {
  it("names one image for a shot, with no viewport-only variant", () => {
    expect(screenshotFile("upcoming", "phone")).toBe("upcoming-phone.png");
    expect(screenshotFile("flow-open-settings-settings-open", "desktop")).toBe("flow-open-settings-settings-open-desktop.png");
    expect(screenshotFile("upcoming", "phone")).not.toContain("-top");
  });

  it("names a page's first-screen image beside its full-page one", () => {
    expect(heroFile("upcoming", "phone")).toBe("upcoming-phone-hero.png");
    expect(heroFile("trips", "desktop")).toBe("trips-desktop-hero.png");
  });

  it("sets up offline access on localhost with a passkey that has PRF, and waits for the saved line", () => {
    expect(localBase("http://127.0.0.1:8765")).toBe("http://localhost:8765");
    expect(localBase("http://localhost:8765")).toBe("http://localhost:8765");
    expect(VIRTUAL_AUTHENTICATOR).toMatchObject({ transport: "internal", hasPrf: true, isUserVerified: true, hasUserVerification: true });
    expect(OFFLINE_SAVED).toContain("offline-saved");
  });

  it("writes images at phone and desktop only, and checks the extra widths without one", () => {
    expect(IMAGE_VIEWPORTS).toEqual(["phone", "desktop"]);
    expect(DEFAULT_VIEWPORTS).toEqual(["phone", "desktop"]);
    expect(["phone", "desktop", "laptop", "wide", "zoomed"].filter(writesImage)).toEqual(["phone", "desktop"]);
  });

  it("freezes the clock on a fixed date", () => expect(FROZEN_NOW).toBe("2026-06-15T12:00:00Z"));
});

describe("CHROMIUM_ARGS", () => {
  it("rasters in one thread, without partial raster and with a fixed colour profile and no sub-pixel text, so an edge comes out the same every run", () => {
    expect(CHROMIUM_ARGS).toEqual(["--force-color-profile=srgb", "--disable-lcd-text", "--num-raster-threads=1", "--disable-partial-raster"]);
  });
});

describe("findChromium", () => {
  const tree = (files) => ({ exists: (p) => files.some((f) => f === p || f.startsWith(`${p}/`)), list: () => ["ffmpeg-1011", "chromium-1194", "chromium-1200"] });

  it("uses the newest preinstalled Chromium, wherever its folder is", () => {
    const { exists, list } = tree(["/opt/pw-browsers/chromium-1194/chrome-linux/chrome"]);
    expect(findChromium({}, exists, list)).toBe("/opt/pw-browsers/chromium-1194/chrome-linux/chrome");
    const both = tree(["/opt/pw-browsers/chromium-1194/chrome-linux/chrome", "/opt/pw-browsers/chromium-1200/chrome-linux64/chrome"]);
    expect(findChromium({}, both.exists, both.list)).toBe("/opt/pw-browsers/chromium-1200/chrome-linux64/chrome");
  });

  it("follows PLAYWRIGHT_BROWSERS_PATH, and leaves it to Playwright when there is no Chromium", () => {
    const { exists, list } = tree(["/x/chromium-1194/chrome-linux/chrome"]);
    expect(findChromium({ PLAYWRIGHT_BROWSERS_PATH: "/x" }, exists, list)).toBe("/x/chromium-1194/chrome-linux/chrome");
    expect(findChromium({ PLAYWRIGHT_BROWSERS_PATH: "/nowhere" }, exists, list)).toBeUndefined();
  });
});

describe("launchOptions and contextOptions", () => {
  it("launch the browser the same way for a run and for a control session", () => {
    expect(launchOptions().args).toEqual(CHROMIUM_ARGS);
  });

  it("make the dark UTC context a visit gets, with the phone agent only at phone width", () => {
    expect(contextOptions("desktop")).toEqual({ viewport: VIEWPORTS.desktop, colorScheme: "dark", timezoneId: "UTC", reducedMotion: "no-preference" });
    expect(contextOptions("phone", { phoneAgent: true }).userAgent).toBe(PHONE_AGENT);
    expect(contextOptions("desktop", { phoneAgent: true }).userAgent).toBeUndefined();
    expect(contextOptions("phone", { reducedMotion: "reduce" }).reducedMotion).toBe("reduce");
  });
});

describe("readFlows", () => {
  const folder = mkdtempSync(join(tmpdir(), "waypoint-flows-"));
  const write = (name, text) => writeFileSync(join(folder, name), text);
  afterAll(() => rmSync(folder, { recursive: true, force: true }));

  it("reads every flow of the repository", () => {
    const { flows, error } = readFlows(join(import.meta.dirname, "flows"));
    expect(error).toBeUndefined();
    expect(flows.length).toBeGreaterThan(50);
  });

  it("says which file is not JSON or not a flow, instead of ending the process", () => {
    write("a.json", JSON.stringify({ name: "a", steps: [{ goto: "#trips" }] }));
    write("b.json", "{ nope");
    expect(readFlows(folder).error).toMatch(/^flow b\.json isn't valid JSON/);
    write("b.json", JSON.stringify({ name: "b", steps: [] }));
    expect(readFlows(folder).error).toBe("flow b.json: needs a list of steps");
    write("b.json", JSON.stringify({ name: "b", steps: [{ goto: "#people" }] }));
    expect(readFlows(folder).flows.map((f) => f.name)).toEqual(["a", "b"]);
    expect(readFlows(join(folder, "none"))).toEqual({ flows: [] });
  });
});

describe("the assertions a screenshot must not undo", () => {
  const expectText = { expect_text: { selector: "h1", text: "Trips" } };

  it("are the expect_text steps since the last action", () => {
    let checks = [];
    checks = checksAfter(checks, expectText);
    checks = checksAfter(checks, { wait_for: "ul" });
    checks = checksAfter(checks, { screenshot: "a" });
    checks = checksAfter(checks, { scroll_to: "#x" });
    checks = checksAfter(checks, { scroll_under_bar: "button" });
    checks = checksAfter(checks, { expect_text: { selector: "main", text: "Jane" }, timeout: 500 });
    expect(checks).toHaveLength(2);
    expect(checksAfter(checks, { click: "a" })).toEqual([]);
    expect(checksAfter(checks, { goto: "#people" })).toEqual([]);
    expect(checksAfter(checks, { reload: true })).toEqual([]);
  });

  const pageShowing = (text) => ({ waitForTimeout: async () => {}, locator: () => ({ first: () => ({ waitFor: async () => {}, innerText: async () => text }) }) });

  it("hold, or are named when the page no longer shows them", async () => {
    expect(await recheck(pageShowing("Trips and more"), [expectText])).toBeNull();
    expect(await recheck(pageShowing("Settings"), [])).toBeNull();
    const lost = await recheck(pageShowing("Settings"), [expectText], 1);
    expect(lost).toContain("no longer holds after the screenshot");
    expect(lost).toContain('expected "Trips" in h1, found "Settings"');
  });
});

describe("signed_in flows", () => {
  const ok = { name: "photos", steps: [{ goto: "#settings" }] };
  it("takes true or false", () => {
    expect(flowProblems({ ...ok, signed_in: true })).toEqual([]);
    expect(flowProblems({ ...ok, signed_in: "yes" })).toEqual(["signed_in is true or false"]);
  });
  it("audits an HTML page and not a JSON reply or an image", () => {
    expect(auditable("text/html; charset=utf-8")).toBe(true);
    expect(auditable("application/xhtml+xml")).toBe(true);
    expect(auditable(undefined)).toBe(true);
    for (const type of ["application/json", "image/png", "image/jpeg", "text/plain"]) expect(auditable(type)).toBe(false);
  });
  it("runs a flow on the signed-in server and everything else on the local one", () => {
    const env = { base: "http://127.0.0.1:1", signedBase: "http://127.0.0.1:2" };
    expect(baseFor(env, { ...ok, signed_in: true })).toBe("http://127.0.0.1:2");
    expect(baseFor(env, ok)).toBe("http://127.0.0.1:1");
    expect(baseFor(env, { ...ok, signed_in: false })).toBe("http://127.0.0.1:1");
  });
  it("refuses a signed-in flow when no signed-in server was started", () => {
    expect(() => baseFor({ base: "http://127.0.0.1:1" }, { ...ok, signed_in: true })).toThrow(/needs the signed-in demo server/);
  });
});

describe("expect_absent", () => {
  const page = (calls) => ({ locator: (selector) => ({ first: () => ({ waitFor: async (options) => { calls.push({ selector, options }); } }) }) });
  it("waits for nothing to match the selector within the step's timeout", async () => {
    const calls = [];
    await runStep(page(calls), { expect_absent: "section[aria-label='Route replay']", timeout: 2500 });
    expect(calls).toEqual([{ selector: "section[aria-label='Route replay']", options: { state: "detached", timeout: 2500 } }]);
  });
  it("is a step the flow checker knows, and leaves a check on the page alone", () => {
    expect(flowProblems({ name: "no-replay", steps: [{ expect_absent: "button" }] })).toEqual([]);
    expect(flowProblems({ name: "no-replay", steps: [{ expect_absent: true }] })).toEqual(["step 1: expect_absent takes a string"]);
    expect(checksAfter([{ selector: "ul" }], { expect_absent: "button" })).toEqual([{ selector: "ul" }]);
  });
});

describe("mapkit flows", () => {
  const ok = { name: "replay", steps: [{ goto: "#trips" }] };
  it("takes none, error or blocked", () => {
    for (const mode of ["none", "error", "blocked"]) expect(flowProblems({ ...ok, mapkit: mode })).toEqual([]);
    expect(flowProblems({ ...ok, mapkit: true })).toEqual(["mapkit is one of none, error, blocked"]);
    expect(flowProblems({ ...ok, mapkit: "fake" })).toEqual(["mapkit is one of none, error, blocked"]);
  });
  it("runs a none flow only on the server with no key, which it needs started, and the rest on the keyed servers", () => {
    const env = { base: "http://127.0.0.1:1", signedBase: "http://127.0.0.1:2", noKeyBase: "http://127.0.0.1:3" };
    expect(baseFor(env, { ...ok, mapkit: "none" })).toBe("http://127.0.0.1:3");
    expect(baseFor(env, ok)).toBe("http://127.0.0.1:1");
    for (const mode of ["error", "blocked"]) expect(baseFor(env, { ...ok, mapkit: mode })).toBe("http://127.0.0.1:1");
    expect(baseFor(env, { ...ok, mapkit: "error", signed_in: true })).toBe("http://127.0.0.1:2");
    expect(() => baseFor({ base: "http://127.0.0.1:1" }, { ...ok, mapkit: "none" })).toThrow(/needs the demo server with no MapKit key/);
  });
  it("keeps a none flow off the signed-in server, which has a key", () => {
    expect(flowProblems({ ...ok, mapkit: "none", signed_in: true })).toEqual(["mapkit none runs on a server that isn't signed in"]);
  });
  it("answers Apple's hosts itself: the stand-in for the script by default, a refusal for the rest", async () => {
    const routes = [];
    const ctx = { route: async (pattern, handler) => routes.push({ pattern, handler }) };
    const seen = [];
    const answer = async (mode, url) => {
      routes.length = 0;
      await standInForApple(ctx, mode, (u) => seen.push(u));
      const out = {};
      await routes[0].handler({ request: () => ({ url: () => url }), fulfill: (o) => { out.fulfilled = o; }, abort: (reason) => { out.aborted = reason; } });
      return out;
    };
    const script = "https://cdn.apple-mapkit.com/mk/5.x.x/mapkit.js";
    const standIn = await answer(undefined, script);
    expect(routes[0].pattern).toBe(APPLE_MAPS_URLS);
    expect(standIn.fulfilled.headers["Access-Control-Allow-Origin"]).toBe("*");
    expect(standIn.fulfilled.body).toContain("window.mapkit");
    expect(standIn.fulfilled.body).not.toContain("__fail(\"Unauthorized\")");
    expect((await answer("error", script)).fulfilled.body).toContain("__fail(\"Unauthorized\")");
    expect((await answer("blocked", script)).aborted).toBe("blockedbyclient");
    expect((await answer("none", script)).aborted).toBe("blockedbyclient");
    expect((await answer(undefined, "https://cdn.apple-mapkit.com/tiles/1.png")).aborted).toBe("blockedbyclient");
  });
  it("answers a snapshot address with a stand-in image of the size asked, and refuses it with no key or a blocked Apple", async () => {
    const routes = [];
    const ctx = { route: async (pattern, handler) => routes.push({ pattern, handler }) };
    const answer = async (mode, url) => {
      routes.length = 0;
      await standInForApple(ctx, mode);
      const out = {};
      await routes[0].handler({ request: () => ({ url: () => url }), fulfill: (o) => { out.fulfilled = o; }, abort: (reason) => { out.aborted = reason; } });
      return out;
    };
    const snapshot = "https://snapshot.apple-mapkit.com/api/v1/snapshot?center=40.27,-108.43&z=5&size=352x168&scale=2&colorScheme=dark&signature=x";
    for (const mode of [undefined, "error"]) {
      const got = await answer(mode, snapshot);
      expect(got.fulfilled.contentType).toBe("image/svg+xml");
      expect(got.fulfilled.body).toContain('width="352" height="168"');
      expect(got.fulfilled.body).toContain("Legal");
    }
    for (const mode of ["none", "blocked"]) expect((await answer(mode, snapshot)).aborted).toBe("blockedbyclient");
    expect((await answer(undefined, "https://snapshot.apple-mapkit.com/api/v2/other")).aborted).toBe("blockedbyclient");
    expect(snapshotStandIn("not a size")).toContain('width="400" height="200"');
  });
  it("tells the run about every request to an Apple host, so a flow with no key can fail on one", async () => {
    const routes = [];
    const ctx = { route: async (pattern, handler) => routes.push({ pattern, handler }) };
    const seen = [];
    await standInForApple(ctx, "none", (u) => seen.push(u));
    await routes[0].handler({ request: () => ({ url: () => "https://cdn.apple-mapkit.com/mk/5.x.x/mapkit.js" }), fulfill: () => {}, abort: () => {} });
    expect(seen).toEqual(["https://cdn.apple-mapkit.com/mk/5.x.x/mapkit.js"]);
  });
});
