import { chromium } from "@playwright/test";
import { createHash, randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { animationsRunning, auditPage } from "./a11y.mjs";
import { fakePhone } from "./fake-phone.mjs";
import { fakeShellScript, SHELL_STATES } from "./fake-shell.mjs";
import { planVisits, runPool, summarize, urlsOf } from "./jobs.mjs";

export const PHONE_AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1";
export const VIEWPORTS = { phone: { width: 440, height: 956 }, desktop: { width: 1280, height: 800 }, laptop: { width: 1024, height: 768 }, wide: { width: 1440, height: 900 }, zoomed: { width: 853, height: 533 } };
export const DEFAULT_VIEWPORTS = ["phone", "desktop"];
export const IMAGE_VIEWPORTS = ["phone", "desktop"];
export const CHROMIUM_ARGS = ["--force-color-profile=srgb", "--disable-lcd-text", "--num-raster-threads=1", "--disable-partial-raster"];
export const launchOptions = () => ({ executablePath: findChromium(), args: CHROMIUM_ARGS });
export const contextOptions = (viewport, { reducedMotion = "no-preference", phoneAgent = false } = {}) => ({ viewport: VIEWPORTS[viewport], colorScheme: "dark", timezoneId: "UTC", reducedMotion, ...(phoneAgent && viewport === "phone" ? { userAgent: PHONE_AGENT } : {}) });
export const prepareContext = (ctx, now) => ctx.clock.setFixedTime(now);
export const SETTLE_MS = 300;
export const FROZEN_NOW = "2026-06-15T12:00:00Z";
export const PAGES = ["upcoming", "trips", "trip", "flight", "stats", "people", "review", "settings", "lounges", "flightaware", "reminders", "settingsapp", "layover", "bookings", "replay", "tripmap", "shared", "sharedmissing", "design", "oauth-approve"];
export const OWN_PAGES = ["oauth-approve"];
export const SIGNED_PAGES = ["trip"];
export const OPENED_PAGES = { settings: { from: "settings", tapIfPresent: "button[aria-controls='settings-sections'] >> visible=true", ready: ["#flightstatus-title", "[data-testid='flightaware-usage']", "[data-testid='aerodatabox-usage']", "#settings-sections >> visible=true"] },
  flightaware: { from: "settings/account", ready: ["#flightstatus-title", "[data-testid='flightaware-usage']", "[data-testid='aerodatabox-usage']"] },
  reminders: { from: "settings/offline", ready: ["#reminders-title", "[data-testid='ntfy']", "[data-testid='calendar-feed']"] },
  settingsapp: { from: "settings/offline", shell: "saved", ready: ["[data-testid='offline-saved']", "[data-testid='lock-screen-flight'] [role='switch']", "[data-testid='calendar-feed']"] },
  lounges: { from: "settings/travel", ready: ["#lounges-title", "button:has-text('Look up lounges now')"] },
  trip: { from: "trips", open: "a[href^='#trip/']:has-text('Denver') >> visible=true", ready: ["[data-testid='trip-hero'] img", "[data-testid='trip-summary']", "[data-testid='photo-days'] [data-photo] img"] },
  bookings: { from: "trips", open: "a[href^='#trip/']:has-text('San Francisco'):has-text('May 11') >> visible=true", phone: true, tapIfPresent: "button[aria-haspopup=dialog]:has-text('Bookings') >> visible=true", ready: ["[data-testid='past-trip']", "[data-testid='past-bookings']"] },
  flight: { from: "trips", open: "a[href^='#trip/']:has-text('London') >> visible=true", tap: "a[data-flight-link]:has-text('LHR → JFK')", airborne: { at: "2026-06-19T14:35:00Z", tap: "article[data-state='in-the-air'] a[data-live-link]" }, airportDelays: "arrival", ready: ["[data-testid='flight-live']", "[data-testid='airport-delays'] li", "[data-testid='flight-booking']", "[aria-label='Flight timeline'] li", "[data-tracker][aria-label^='Flight progress']", "[data-testid='lounges'][data-airport='LHR'] li"] },
  shared: { from: "upcoming", shared: "found", ready: ["[data-testid='shared-booking'] >> nth=1", "button:has-text('Add all 2')"] },
  sharedmissing: { from: "upcoming", shared: "missing", ready: ["[data-testid='shared-booking']", "button:has-text('Fill in what’s missing')"] },
  layover: { from: "trips", open: "a[href^='#trip/']:has-text('London') >> visible=true", tap: "a[data-flight-link]:has-text('LHR → JFK')", airborne: { at: "2026-06-19T14:35:00Z", tap: "article[data-state='in-the-air'] a[data-live-link]" }, fake: "connection", phone: true, ready: ["[data-testid='lounges'][data-airport='JFK'] li", "[data-testid='lounge-actions']"] },
  tripmap: { from: "upcoming", open: "a[href^='#trip/']:not([href*='segment']):has-text('London') >> visible=true", ready: ["[data-testid='trip-bookings'] section[aria-label='Then'] ul", "[data-testid='trip-summary']", "[data-testid='trip-map'] [data-stops] span"] },
  replay: { from: "trips?year=2025", open: "a[href^='#trip/']:has-text('San Francisco') >> visible=true", still: "input[aria-label='Position along the route']", ready: ["section[aria-label='Route replay'] [data-testid='replay-map'] [data-mapkit]", "[data-mapkit] [data-stop='San Francisco'] svg"] } };

export function findChromium(env = process.env, exists = existsSync, list = readdirSync) {
  const root = env.PLAYWRIGHT_BROWSERS_PATH || "/opt/pw-browsers";
  if (!exists(root)) return undefined;
  for (const dir of list(root).filter((d) => d.startsWith("chromium-")).sort().reverse()) {
    for (const sub of ["chrome-linux64/chrome", "chrome-linux/chrome"]) {
      const p = join(root, dir, sub);
      if (exists(p)) return p;
    }
  }
  return undefined;
}

export const screenshotFile = (name, viewport) => `${name}-${viewport}.png`;
export const heroFile = (name, viewport) => `${name}-${viewport}-hero.png`;
export const writesImage = (viewport) => IMAGE_VIEWPORTS.includes(viewport);
export const localBase = (base) => base.replace("127.0.0.1", "localhost");
export const VIRTUAL_AUTHENTICATOR = { protocol: "ctap2", ctap2Version: "ctap2_1", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true, hasPrf: true };
export const MAPKIT_MODES = ["none", "error", "blocked"];
export const APPLE_MAPS_URLS = "https://*.apple-mapkit.com/**";
export const OFFLINE_SAVED = "[data-testid='offline-saved']:text-matches('^\\s*Saved [0-9]|^\\s*Saved just now')";

const ACTIONS = { goto: "string", click: "string", click_if_present: "string", hover: "string", select: "object", fill: "object", press: "object", upload: "object", download: "object", scroll_to: "string", scroll_under_bar: "string", audit: "boolean", authenticator: "string", offline: "boolean", reload: "boolean", clock: "string", long_names: "string", fake_labels: "string", fake_ignored: "string", fake_ignore: "string", fake_dismiss: "boolean", fake_destination: "string", fake_first_run: "string", fake_merge_warning: "string", fake_archive: "number", fake_bookings: "string", fake_flight_status: "string", fake_airport_delays: "string", fake_lounges: "string", fake_photo_limit: "number", fake_immich: "string", fake_resume: "number", fake_shell: "string", fake_shared_email: "string", wait_for: "string", expect_absent: "string", expect_text: "object", screenshot: "string" };
const LONG_NAME_KEYS = new Set(["name", "city", "hotel"]);

export function lengthenNames(value, suffix) {
  if (Array.isArray(value)) return value.map((v) => lengthenNames(v, suffix));
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, LONG_NAME_KEYS.has(k) && typeof v === "string" ? v + suffix : lengthenNames(v, suffix)]));
}
const ARCHIVE_PLACES = [["Lisbon", "TAP Air Portugal"], ["Denver", "United Airlines"], ["Tokyo", "All Nippon Airways"], ["Chicago", "American Airlines"], ["Reykjavik", "Icelandair"], ["Mexico City", "Delta Air Lines"], ["Sydney", "Qantas"], ["Seattle", "Alaska Airlines"], ["Rome", "ITA Airways"], ["Vancouver", "Air Canada"]];

export const IMMICH_REFUSED = "Immich didn’t accept this library’s API key (check it, and the permissions it was given).";
export const IMMICH_UNREACHABLE = "Couldn’t reach Immich.";

export function fakeImmichTest(mode) {
  if (mode === "refused") return { status: 400, json: { error: IMMICH_REFUSED } };
  if (mode === "unreachable") return { status: 502, json: { error: IMMICH_UNREACHABLE } };
  return { status: 200, json: { name: mode, same_account: null } };
}

export function fakeImmichSource(body, id) {
  return { id, person_id: body?.person_id ?? null, url: String(body?.url ?? "").replace(/\/+$/, ""), label: null, status: "ok", mine: true,
    last_sync: null, last_error: null, photos: 0, trips: 0 };
}

export const RESUME_CHANGED = "Your trips changed meanwhile; try again";

export function fakeResumeCheck(count, round, tripIds) {
  return { asks: true, count: count + 3 * round, grants: tripIds.map((trip_id) => ({ trip_id, changed: 1, window: null })), snapshot: `fake-snapshot-${round}`.padEnd(32, "0") };
}

const LATE_MINUTES = 6;

export function fakeAirborne(status, now) {
  const left = new Date(`${status.dep_scheduled}Z`);
  left.setUTCMinutes(left.getUTCMinutes() + LATE_MINUTES);
  return {
    ...status, state: "departed", dep_actual: left.toISOString().slice(0, 16), dep_estimated: null, arr_estimated: status.arr_scheduled, arr_actual: null,
    arr_gate: "A3", delay_minutes: null, fetched_at: new Date(now - 60_000).toISOString(),
  };
}

export function fakeAirportDelays(list, now) {
  const quiet = { airport: "JFK", reason: null, until: null, average: null, shortest: null, longest: null, trend: null };
  const delays = [
    { ...quiet, kind: "arrivals", shortest: 46, longest: 60, trend: "worse", reason: "thunderstorms" },
    { ...quiet, kind: "ground_delay", average: 37, longest: 71, reason: "thunderstorms" },
  ];
  return { flights: list.statuses.filter((st) => st.state === "delayed").map((st) => ({ segment_id: st.segment_id, as_of: new Date(now - 5 * 60_000).toISOString(), delays })) };
}

const loungeAt = (name, terminal, location, gates, networks, via) => ({ name, terminal, side: "airside", location, gates, networks, hours: "5:00 am to 10:00 pm", accessible: via.length > 0, via, other_terminal: false, security_again: false, corrected: false });

export function fakeConnection(reply) {
  const there = reply.airports[0];
  const lounges = [loungeAt("Admirals Club", "8", "Beside gate 6, past the central atrium", ["6", "8"], ["Admirals Club"], ["Admirals Club"]),
    loungeAt("Terrace Lounge", "8", "Upper level, by the food court", ["2", "4"], ["Priority Pass"], ["Priority Pass"]),
    loungeAt("Summit Lounge", "4", "Concourse B, beside gate B20", ["B20", "B22"], ["Amex Centurion"], [])];
  return { ...reply, priority_pass: true, gate: null, nearest: null, airports: [{ ...there, iata: "JFK", role: "connection", lounges }] };
}

export function fakeArchive(trips, count) {
  const model = trips.find((t) => t.segments.length) ?? trips[0];
  if (!model) return [];
  const first = Math.max(0, ...trips.map((t) => t.id)) + 1;
  return Array.from({ length: count }, (_, i) => {
    const [city, airline] = ARCHIVE_PLACES[i % ARCHIVE_PLACES.length];
    const year = 2025 - Math.floor(i / 60);
    const month = String(1 + (i % 12)).padStart(2, "0");
    const day = String(1 + (i % 27)).padStart(2, "0");
    const start = `${year}-${month}-${day}`;
    const end = `${year}-${month}-${String(Number(day) + 1).padStart(2, "0")}`;
    const id = first + i;
    const segments = model.segments.slice(0, 1).map((s) => ({ ...s, id: id * 10, trip_id: id, provider: airline, destination: city, start_local: `${start}T09:00`, end_local: `${end}T12:00` }));
    return { ...model, id, name: `Trip to ${city} ${i + 1}`, destination: city, start_date: start, end_date: end, segments, emails: 0, can_clear_emails: false };
  });
}

export function fakeBookings(trip) {
  const model = trip.segments[0];
  if (!model) return trip;
  const day = trip.start_date ?? model.start_local.slice(0, 10);
  const next = Math.max(0, ...trip.segments.map((s) => s.id)) + 1;
  const made = (n, extra) => ({ ...model, id: next + n, trip_id: trip.id, status: "confirmed", provider: null, origin: null, destination: null, details: {}, itinerary: [], days: [], logo: null, logo_label: null, hotel_brand: null, has_email: false, email_update: null, gate_code: null, price: null, links: { app: null, open: null, open_kind: null, directions: null, call: null }, ...extra });
  const added = [
    made(0, { kind: "train", provider: "Coast Line 14", origin: "Portland", destination: "Seattle", confirmation: "TR55P9", start_local: `${day}T08:10`, end_local: `${day}T11:45`, start_zone: "America/Los_Angeles", end_zone: "America/Los_Angeles", details: { seat: "21B, 21A", cabin: "Business" }, price: { amount_minor: 9600, currency: "USD", source: "manual" } }),
    made(3, { kind: "car", provider: "Example Rentals", origin: "Grand Junction Regional Airport", destination: "Flagstaff Pulliam Airport", confirmation: "R4T9W2", start_local: `${day}T11:30`, end_local: `${nextDay(day)}T14:00`, details: { car_class: "Compact SUV", address: "1100 Walker Field Drive, Grand Junction" }, price: { amount_minor: 61200, currency: "USD", source: "manual" } }),
    made(4, { kind: "parking", origin: "Airport long-term parking", confirmation: "PK3318", start_local: `${day}T06:00`, end_local: `${nextDay(day)}T22:00`, details: { address: "Denver Airport, Lot C", space_type: "Covered", vehicle: "Subaru Outback", notes: "Shuttle every 10 minutes from the lot" }, price: { amount_minor: 8400, currency: "USD", source: "manual" } }),
    made(1, { kind: "visit", destination: "US", confirmation: null, start_local: `${day}T00:00`, end_local: `${day}T00:00`, details: { notes: "Staying at Sam’s" } }),
    made(5, { kind: "hotel", status: "changed", origin: "Red Cliff Lodge", destination: "Moab", confirmation: "RC7741", start_local: `${day}T15:00`, end_local: `${nextDay(day)}T11:00`, details: { address: "1500 Red Cliffs Road, Moab, UT 84532", room: "King, 214" }, price: { amount_minor: 128400, currency: "USD", source: "manual" } }),
  ];
  return { ...trip, segments: [...trip.segments, ...added] };
}

const nextDay = (day) => new Date(Date.parse(`${day}T00:00:00Z`) + 3 * 86_400_000).toISOString().slice(0, 10);

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, "..", "..");
const fakeSource = (mode) => ["fake-mapkit.js", ...(mode === "error" ? ["fake-mapkit-error.js"] : [])].map((f) => readFileSync(join(HERE, f), "utf8")).join("\n");
const CROSS_ORIGIN = { "Access-Control-Allow-Origin": "*" };

export const SNAPSHOT_PATH = "/api/v1/snapshot";
const SNAPSHOT_SIZE = /^(\d{2,3})x(\d{2,3})$/;

export function snapshotStandIn(size) {
  const [w, h] = (SNAPSHOT_SIZE.exec(size ?? "") ?? ["", "400", "200"]).slice(1);
  const roads = "M-10,70 Q120,10 260,60 T420,20 M-10,150 Q90,110 210,140 T420,110 M80,-10 Q120,90 90,210 M300,-10 Q330,70 290,210";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 400 200" preserveAspectRatio="none"><rect width="400" height="200" fill="#1d222b"/><ellipse cx="130" cy="110" rx="90" ry="44" fill="#1f2a26"/><ellipse cx="230" cy="130" rx="46" ry="42" fill="#1f2a26"/><path d="M280,-5 L300,30 L292,62 L250,92 L310,126 L308,160 L288,205 L405,205 L405,-5 Z" fill="#13202f"/><path d="${roads}" fill="none" stroke="#3a4150" stroke-width="2.2"/><path d="M-10,100 Q140,60 420,90 M180,-10 Q210,100 150,210" fill="none" stroke="#2a303c" stroke-width="1"/><text x="8" y="194" font-family="sans-serif" font-size="10" font-weight="600" fill="#ffffff" fill-opacity=".72">Maps</text><text x="364" y="194" font-family="sans-serif" font-size="9" fill="#ffffff" fill-opacity=".55">Legal</text></svg>`;
}

export async function standInForApple(ctx, mode, onRequest = () => {}) {
  const refused = mode === "none" || mode === "blocked";
  await ctx.route(APPLE_MAPS_URLS, (route) => {
    onRequest(route.request().url());
    const asked = new URL(route.request().url());
    if (!refused && asked.pathname === SNAPSHOT_PATH) {
      return route.fulfill({ status: 200, contentType: "image/svg+xml", headers: CROSS_ORIGIN, body: snapshotStandIn(asked.searchParams.get("size")) });
    }
    if (!refused && /\/mapkit\.js$/.test(new URL(route.request().url()).pathname)) {
      return route.fulfill({ status: 200, contentType: "application/javascript", headers: CROSS_ORIGIN, body: fakeSource(mode) });
    }
    return route.abort("blockedbyclient");
  });
}
export const unknownPages = (names) => names.filter((n) => !PAGES.includes(n));

export function flowProblems(flow) {
  const out = [];
  if (!flow || typeof flow.name !== "string" || !/^[\w-]+$/.test(flow.name)) out.push("needs a name of letters, digits, - or _");
  if (!Array.isArray(flow?.steps) || !flow.steps.length) out.push("needs a list of steps");
  for (const [i, s] of (flow?.steps ?? []).entries()) {
    const keys = Object.keys(s).filter((k) => k !== "timeout");
    if (keys.length !== 1 || !(keys[0] in ACTIONS)) out.push(`step ${i + 1} must have exactly one of ${Object.keys(ACTIONS).join(", ")}`);
    else if (typeof s[keys[0]] !== ACTIONS[keys[0]]) out.push(`step ${i + 1}: ${keys[0]} takes a ${ACTIONS[keys[0]]}`);
    else if (keys[0] === "download" && (typeof s.download?.selector !== "string" || !/^[\w-]+$/.test(s.download?.name ?? ""))) out.push(`step ${i + 1}: download needs a selector and a name of letters, digits, - or _`);
  }
  if (flow?.page !== undefined && !PAGES.includes(flow.page)) out.push(`unknown page ${flow.page}`);
  for (const v of flow?.viewports ?? []) if (!(v in VIEWPORTS)) out.push(`unknown viewport ${v}`);
  if (flow?.host !== undefined && !/^[\w.-]+$/.test(flow.host)) out.push("host is a host name such as localhost");
  if (flow?.allow_console !== undefined && !(Array.isArray(flow.allow_console) && flow.allow_console.every((t) => typeof t === "string"))) out.push("allow_console is a list of texts");
  if (flow?.phone_agent !== undefined && typeof flow.phone_agent !== "boolean") out.push("phone_agent is true or false");
  if (flow?.signed_in !== undefined && typeof flow.signed_in !== "boolean") out.push("signed_in is true or false");
  if (flow?.mapkit !== undefined && !MAPKIT_MODES.includes(flow.mapkit)) out.push(`mapkit is one of ${MAPKIT_MODES.join(", ")}`);
  else if (flow?.mapkit === "none" && flow.signed_in === true) out.push("mapkit none runs on a server that isn't signed in");
  if (flow?.scheme !== undefined) out.push("scheme is not an option: the app is dark only");
  return out;
}

const REDIRECT = "http://127.0.0.1:33418/callback";
const pkce = () => { const verifier = randomBytes(32).toString("base64url"); return { verifier, challenge: createHash("sha256").update(verifier).digest("base64url") }; };

export async function seedAssistants(browser, base) {
  const ctx = await browser.newContext();
  try {
    const post = (path, options) => ctx.request.post(`${base}${path}`, { headers: { "X-Waypoint": "1", Origin: base }, ...options });
    const register = async (name) => (await (await post("/oauth/register", { data: { client_name: name, redirect_uris: [REDIRECT] } })).json()).client_id;
    const askUrl = (clientId, challenge) => `${base}/oauth/authorize?` + new URLSearchParams({ response_type: "code", client_id: clientId,
      redirect_uri: REDIRECT, scope: "read write", state: "demo", code_challenge: challenge, code_challenge_method: "S256", resource: `${base}/mcp` });
    await post("/api/mcp-settings/writes", { data: { allow: true } });
    for (const [name, change] of [["Claude", true], ["Claude Code", false]]) {
      const { verifier, challenge } = pkce();
      const clientId = await register(name);
      const page = await ctx.newPage();
      const answered = new Promise((resolve) => page.on("requestfailed", (r) => { if (r.url().startsWith(REDIRECT)) resolve(r.url()); }));
      await page.goto(askUrl(clientId, challenge));
      if (change) await page.locator("input[name=write]").check();
      await page.locator("button[value=allow]").click();
      await answered;
      const code = new URL(await answered).searchParams.get("code");
      if (!code) throw new Error(`seeding ${name}: the approval page gave no code`);
      const token = await (await post("/oauth/token", { form: { grant_type: "authorization_code", code, redirect_uri: REDIRECT, client_id: clientId,
        code_verifier: verifier, resource: `${base}/mcp` } })).json();
      if (!token.access_token) throw new Error(`seeding ${name}: no token (${JSON.stringify(token).slice(0, 80)})`);
      if (change) await post("/mcp", { headers: { Authorization: `Bearer ${token.access_token}`, "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
        data: { jsonrpc: "2.0", id: 1, method: "tools/list" } });
      await page.close();
    }
    return askUrl(await register("Claude Desktop"), pkce().challenge);
  } finally { await ctx.close(); }
}

async function addAuthenticator(page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", { options: VIRTUAL_AUTHENTICATOR });
}

export async function setUpOffline(page, base, timeout = 10000) {
  await addAuthenticator(page);
  await page.goto(`${localBase(base)}/#settings/offline`, { waitUntil: "networkidle" });
  await page.locator("button:has-text('Set up offline access')").first().click({ timeout });
  await page.locator("button:has-text('Turn on with')").first().click({ timeout });
  await page.locator(OFFLINE_SAVED).first().waitFor({ timeout });
  await page.mouse.move(0, 0);
}

export async function runStep(page, step, shot, saveDownload, audit = undefined) {
  const timeout = step.timeout ?? 10000;
  if ("authenticator" in step) {
    await addAuthenticator(page);
  } else if ("offline" in step) {
    await page.context().setOffline(step.offline);
  } else if ("clock" in step) {
    await page.clock.setFixedTime(new Date(step.clock));
  } else if ("reload" in step) {
    await page.reload({ waitUntil: "domcontentloaded", timeout });
  } else if ("fake_labels" in step) {
    const names = step.fake_labels.split(",").map((n) => n.trim()).filter(Boolean);
    await page.route("**/api/mailboxes/*/labels", async (route) => {
      if (route.request().method() === "POST") return route.fulfill({ json: { ok: true } });
      return route.fulfill({ json: { labels: names.map((name, i) => ({ id: `Label_${i + 1}`, name, count: (i + 1) * 4, picked: false })) } });
    });
  } else if ("fake_ignored" in step) {
    let domains = step.fake_ignored.split(",").map((n) => n.trim()).filter(Boolean);
    await page.route("**/api/mailboxes/*/ignored", (route) => route.fulfill({ json: { domains } }));
    await page.route("**/api/mailboxes/*/unignore", async (route) => {
      domains = domains.filter((d) => d !== route.request().postDataJSON()?.domain);
      await route.fulfill({ json: { started: true } });
    });
  } else if ("fake_ignore" in step) {
    await page.route("**/api/review/*/ignore", (route) => route.fulfill({ json: { ok: true, mailbox_id: 1, domain: step.fake_ignore } }));
  } else if ("fake_dismiss" in step) {
    const gone = new Set();
    await page.route("**/api/review/*", (route) => {
      if (route.request().method() !== "DELETE") return route.fallback();
      gone.add(Number(new URL(route.request().url()).pathname.split("/").pop()));
      return route.fulfill({ json: { ok: true } });
    });
    await page.route("**/api/review", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      await route.fulfill({ response, json: { ...data, items: data.items.filter((i) => !gone.has(i.id)) } });
    });
  } else if ("fake_destination" in step) {
    await page.route("**/api/state", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), ai: true } });
    });
    await page.route("**/api/trips/*/destination/suggest", (route) => route.fulfill({ json: { suggestion: step.fake_destination } }));
  } else if ("fake_first_run" in step) {
    const mailbox = { id: 1, address: "jane@example.test", status: "connected", last_error: null, last_scan: null, scan_error: null, scanning: step.fake_first_run === "scanning", scan_notice: null,
      scan_summary: null, reading_again: null, labels_picked: 0, share_review: false };
    const mailboxes = step.fake_first_run === "connect" ? [] : [mailbox];
    await page.route("**/api/trips", (route) => route.fulfill({ json: { trips: [] } }));
    await page.route("**/api/people/claim-suggestions", (route) => route.fulfill({ json: { guests: [] } }));
    await page.route("**/api/mailboxes", (route) => route.fulfill({ json: { configured: true, mailboxes } }));
    await page.route("**/api/state", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), review_count: step.fake_first_run === "review" ? 3 : 0 } });
    });
  } else if ("fake_archive" in step) {
    const made = new Map();
    await page.route("**/api/trips", async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const added = fakeArchive(body.trips, step.fake_archive);
      for (const t of added) made.set(String(t.id), t);
      await route.fulfill({ response, json: { ...body, trips: [...body.trips, ...added] } });
    });
    await page.route(/\/api\/trips\/\d+(\/places)?$/, (route) => {
      const [, id, places] = /\/api\/trips\/(\d+)(\/places)?$/.exec(new URL(route.request().url()).pathname) ?? [];
      const t = made.get(id);
      if (!t || route.request().method() !== "GET") return route.fallback();
      return route.fulfill({ json: places ? { home: null, airports: [], cities: [], stays: [] } : t });
    });
  } else if ("fake_bookings" in step) {
    await page.route(/\/api\/trips\/\d+$/, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      await route.fulfill({ response, json: fakeBookings(await response.json()) });
    });
  } else if ("fake_flight_status" in step) {
    await page.route("**/api/flight-status", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      const data = await response.json();
      const now = await page.evaluate(() => Date.now());
      await route.fulfill({ response, json: { ...data, statuses: data.statuses.map((st) => (st.state === "delayed" ? fakeAirborne(st, now) : st)) } });
    });
  } else if ("fake_airport_delays" in step) {
    if (step.fake_airport_delays !== "arrival") throw new Error("fake_airport_delays takes arrival");
    await page.route("**/api/airport-delays", async (route) => {
      const response = await route.fetch({ url: new URL("/api/flight-status", route.request().url()).href });
      const now = await page.evaluate(() => Date.now());
      await route.fulfill({ response, json: fakeAirportDelays(await response.json(), now) });
    });
  } else if ("fake_lounges" in step) {
    if (step.fake_lounges !== "connection") throw new Error("fake_lounges takes connection");
    await page.route(/\/api\/segments\/\d+\/lounges$/, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      await route.fulfill({ response, json: fakeConnection(await response.json()) });
    });
  } else if ("fake_shell" in step) {
    if (!SHELL_STATES.includes(step.fake_shell)) throw new Error(`fake_shell takes one of ${SHELL_STATES.join(", ")}`);
    await page.addInitScript(fakeShellScript, step.fake_shell);
  } else if ("fake_shared_email" in step) {
    await fakePhone(page, step.fake_shared_email);
  } else if ("fake_photo_limit" in step) {
    const limit = step.fake_photo_limit;
    await page.route(/\/api\/trips\/\d+\/photos$/, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      const data = await response.json();
      const photos = data.photos.slice(0, limit);
      const kept = new Set(photos.map((p) => p.id));
      await route.fulfill({ response, json: { ...data, photos, best: data.best.filter((id) => kept.has(id)), counts: { ...data.counts, total: photos.length } } });
    });
    await page.route(/\/api\/trips\/\d+\/summary$/, async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      await route.fulfill({ response, json: { ...data, photos: { total: Math.min(data.photos.total, limit), inferred: Math.min(data.photos.inferred, limit) } } });
    });
  } else if ("fake_merge_warning" in step) {
    const [first, second] = step.fake_merge_warning.split("|").map((part) => part.split(",").map((n) => n.trim()).filter(Boolean));
    const named = (names = []) => names.map((name, i) => ({ id: i + 1, name }));
    await page.route("**/api/trips/*/merge", async (route) => {
      if (route.request().postDataJSON()?.confirm) return route.continue();
      return route.fulfill({ status: 409, json: { error: "Merging these trips changes who sees what.", see_booking: named(first), see_trip: named(second) } });
    });
  } else if ("fake_immich" in step) {
    const made = [];
    const answer = fakeImmichTest(step.fake_immich);
    await page.route(/\/api\/photo-sources\/(\d+\/)?test$/, (route) => route.request().method() === "POST" ? route.fulfill(answer) : route.fallback());
    await page.route("**/api/photo-sources", async (route) => {
      if (route.request().method() === "POST") {
        if (answer.status !== 200) return route.fulfill(answer);
        const created = fakeImmichSource(route.request().postDataJSON(), 9000 + made.length);
        made.push(created);
        return route.fulfill({ json: created });
      }
      const response = await route.fetch();
      const body = await response.json();
      await route.fulfill({ response, json: { ...body, sources: [...(body.sources ?? []), ...made] } });
    });
  } else if ("fake_resume" in step) {
    let round = 0;
    let paused = true;
    const tripIds = async () => {
      const found = await page.request.get(new URL("/api/photo-grants", page.url()).href).then((r) => r.json(), () => ({ people: [] }));
      return (found.people?.[0]?.trips ?? []).slice(0, 2).map((t) => t.trip_id);
    };
    await page.route("**/api/photo-sources", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      const body = await response.json();
      const first = (body.sources ?? []).findIndex((s) => s.mine);
      const sources = (body.sources ?? []).map((s, i) => (i === first && paused ? { ...s, status: "off", last_error: null } : s));
      await route.fulfill({ response, json: { ...body, sources } });
    });
    await page.route("**/api/photo-sources/*/resume", async (route) => route.fulfill({ json: fakeResumeCheck(step.fake_resume, round, await tripIds()) }));
    await page.route(/\/api\/photo-sources\/\d+$/, async (route) => {
      if (route.request().method() !== "POST" || route.request().postDataJSON()?.paused !== false) return route.fallback();
      if (route.request().postDataJSON().snapshot !== fakeResumeCheck(step.fake_resume, round, []).snapshot) return route.fulfill({ status: 400, json: { error: "That confirmation doesn’t match." } });
      if (round === 0) { round = 1; return route.fulfill({ status: 409, json: { error: RESUME_CHANGED } }); }
      paused = false;
      const response = await page.request.get(new URL("/api/photo-sources", page.url()).href);
      const body = await response.json();
      return route.fulfill({ json: body.sources.find((s) => s.mine) });
    });
  } else if ("long_names" in step) {
    await page.route("**/api/stats**", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: lengthenNames(await response.json(), step.long_names) });
    });
  } else if ("goto" in step) {
    await page.goto(step.goto.startsWith("#") ? `${page.url().split("#")[0]}${step.goto}` : step.goto.startsWith("/") ? new URL(step.goto, page.url()).href : step.goto);
  } else if ("click" in step) {
    await page.locator(step.click).first().click({ timeout });
  } else if ("click_if_present" in step) {
    const target = page.locator(step.click_if_present).first();
    const present = await target.waitFor({ state: "visible", timeout: step.timeout ?? 1000 }).then(() => true, () => false);
    if (present) await target.click({ timeout });
  } else if ("hover" in step) {
    await page.locator(step.hover).first().hover({ timeout });
  } else if ("select" in step) {
    await page.locator(step.select.selector).first().selectOption({ index: step.select.index }, { timeout });
  } else if ("fill" in step) {
    await page.locator(step.fill.selector).first().fill(step.fill.text, { timeout });
  } else if ("press" in step) {
    await page.locator(step.press.selector).first().press(step.press.key, { timeout });
  } else if ("upload" in step) {
    await page.locator(step.upload.selector).first().setInputFiles(join(REPO, step.upload.file), { timeout });
  } else if ("download" in step) {
    const pending = page.waitForEvent("download", { timeout });
    await page.locator(step.download.selector).first().click({ timeout });
    await saveDownload(step.download.name, await pending);
  } else if ("scroll_to" in step) {
    await page.locator(step.scroll_to).first().evaluate((el) => el.scrollIntoView({ block: "start" }), undefined, { timeout });
  } else if ("audit" in step) {
    if (!audit) throw new Error("no audit is available to run the audit step");
    const found = await audit();
    if (found.length) throw new Error(`a11y ${found.join(" | ")}`);
  } else if ("scroll_under_bar" in step) {
    await page.locator(step.scroll_under_bar).first().evaluate((el) => {
      const bar = [...globalThis.document.querySelectorAll("nav[aria-label='Main']")].find((n) => n.getClientRects().length > 0);
      if (!bar) throw new Error("no tab bar on this page");
      const centre = (node) => { const r = node.getBoundingClientRect(); return r.top + r.height / 2; };
      globalThis.scrollBy(0, centre(el) - centre(bar));
      if (Math.abs(centre(el) - centre(bar)) > 2) throw new Error("the page can't scroll far enough to put it under the bar");
    }, undefined, { timeout });
  } else if ("wait_for" in step) {
    await page.locator(step.wait_for).first().waitFor({ timeout });
  } else if ("expect_absent" in step) {
    await page.locator(step.expect_absent).first().waitFor({ state: "detached", timeout });
  } else if ("expect_text" in step) {
    const el = page.locator(step.expect_text.selector).first();
    await el.waitFor({ timeout });
    const until = Date.now() + timeout;
    let got = await el.innerText();
    while (!got.includes(step.expect_text.text) && Date.now() < until) {
      await page.waitForTimeout(100);
      got = await el.innerText();
    }
    if (!got.includes(step.expect_text.text)) throw new Error(`expected "${step.expect_text.text}" in ${step.expect_text.selector}, found "${got.slice(0, 80)}"`);
  } else if ("screenshot" in step) {
    await shot(step.screenshot);
  }
}

const NEUTRAL_STEPS = ["wait_for", "expect_absent", "screenshot", "scroll_to", "scroll_under_bar"];

export function checksAfter(checks, step) {
  const action = Object.keys(step).find((k) => k !== "timeout");
  if (action === "expect_text") return [...checks, step];
  return NEUTRAL_STEPS.includes(action) ? checks : [];
}

export async function recheck(page, checks, timeout = 2000) {
  for (const step of checks) {
    try { await runStep(page, { ...step, timeout }, null, null); }
    catch (e) { return `${JSON.stringify(step).slice(0, 80)} no longer holds after the screenshot: ${String(e.message).split("\n")[0]}`; }
  }
  return null;
}

export async function warmMaps(browser, base) {
  const ctx = await browser.newContext();
  try {
    const get = (path) => ctx.request.get(`${base}${path}`, { timeout: 180000 });
    const { trips } = await (await get("/api/trips")).json();
    for (const t of trips) await get(`/api/trips/${t.id}/places`);
  } finally { await ctx.close(); }
}

export async function settlePage(page, name, where, notes, scrollToTop = true) {
  if (scrollToTop) await page.evaluate(`window.scrollTo({ top: 0, left: 0, behavior: "instant" })`);
  try { await page.waitForLoadState("networkidle", { timeout: 3000 }); } catch { notes.push(`${where}: still loading after 3 s when ${name} was captured`); }
  await page.evaluate("document.fonts.ready");
  try { await page.waitForFunction(() => globalThis.document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getComputedTiming().iterations === Infinity), undefined, { timeout: 3000 }); }
  catch { notes.push(`${where}: an animation was still running after 3 s when ${name} was captured`); }
  await page.waitForTimeout(SETTLE_MS);
}

export const auditable = (contentType) => contentType === undefined || /^\s*(text\/html|application\/xhtml\+xml)\b/i.test(contentType);

async function visit(env, label, viewport, work, { audit = true, reducedMotion = "no-preference", allowConsole = [], phoneAgent = false, mapkit = undefined } = {}) {
  const { browser, now, images, out } = env;
  const ctx = await browser.newContext(contextOptions(viewport, { reducedMotion, phoneAgent }));
  try {
    await prepareContext(ctx, now);
    const where = `${label} @ ${viewport}`;
    const problems = [];
    await standInForApple(ctx, mapkit, (url) => { if (mapkit === "none") problems.push(`${where}: asked an Apple host with no MapKit key: ${new URL(url).origin}`); });
    const page = await ctx.newPage();
    const notes = [];
    const consoleErrors = [];
    page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
    page.on("pageerror", (e) => consoleErrors.push(`uncaught: ${e.message}`));
    let documentType;
    page.on("response", (r) => { if (r.request().isNavigationRequest() && r.frame() === page.mainFrame()) documentType = r.headers()["content-type"]; });
    page.on("response", (r) => { if (r.status() >= 500) problems.push(`${where}: ${r.status()} from ${r.request().method()} ${new URL(r.url()).pathname}`); });
    page.on("requestfailed", (r) => { if (r.failure()?.errorText !== "net::ERR_ABORTED") notes.push(`${where}: request failed (${r.failure()?.errorText}) ${new URL(r.url()).pathname}`); });
    const files = [];
    const shot = async (name, dir = images, hero = false) => {
      if (!writesImage(viewport)) return;
      const file = screenshotFile(name, viewport);
      await settlePage(page, name, where, notes);
      await page.screenshot({ path: join(dir, file), fullPage: true, animations: "disabled" });
      files.push(file);
      if (!hero) return;
      const top = heroFile(name, viewport);
      await page.screenshot({ path: join(dir, top), fullPage: false, animations: "disabled" });
      files.push(top);
    };
    const saveDownload = async (name, download, dir = images) => {
      if (!writesImage(viewport)) return;
      const file = screenshotFile(name, viewport);
      await download.saveAs(join(dir, file));
      files.push(file);
    };
    try {
      await work(page, shot, saveDownload);
      if (audit && auditable(documentType)) for (const p of await auditPage(page, viewport)) problems.push(`${where}: a11y ${p}`);
    } catch (e) {
      problems.push(`${where}: ${String(e.message).split("\n")[0]}`);
      await shot(`${label.replace(/\W+/g, "-")}-FAILED`, out).catch(() => {});
    }
    for (const c of consoleErrors.filter((c) => !allowConsole.some((t) => c.includes(t)))) problems.push(`${where}: console error: ${c.slice(0, 300)}`);
    return { screenshots: files, consoleErrors, problems, notes };
  } finally { await ctx.close(); }
}

export function baseFor(env, flow) {
  if (flow?.mapkit === "none") {
    if (!env.noKeyBase) throw new Error(`flow ${flow.name} needs the demo server with no MapKit key, which this run didn't start (make verify starts it for a flow that sets mapkit to none)`);
    return env.noKeyBase;
  }
  if (flow?.signed_in !== true) return env.base;
  if (!env.signedBase) throw new Error(`flow ${flow.name} needs the signed-in demo server, which this run didn't start (make verify starts it for a flow that sets signed_in)`);
  return env.signedBase;
}

export function pageBase(env, name) {
  if (!SIGNED_PAGES.includes(name)) return env.base;
  if (!env.signedBase) throw new Error(`page ${name} needs the signed-in demo server, which this run didn't start (make verify starts it for this page)`);
  return env.signedBase;
}

async function openPage(page, base, name) {
  const opened = OPENED_PAGES[name];
  const airborne = opened?.airborne;
  if (airborne) for (const step of [{ clock: airborne.at }, { fake_flight_status: "in-the-air" }]) await runStep(page, step);
  if (opened?.airportDelays) await runStep(page, { fake_airport_delays: opened.airportDelays });
  if (opened?.fake) await runStep(page, { fake_lounges: opened.fake });
  if (opened?.shell) await runStep(page, { fake_shell: opened.shell });
  if (opened?.shared) await runStep(page, { fake_shared_email: opened.shared });
  await page.goto(`${base}/#${opened ? opened.from : name}`, { waitUntil: "networkidle" });
  if (!opened) return;
  if (opened.open) await page.locator(opened.open).first().click();
  if (opened.tap) await page.locator(airborne?.tap ?? opened.tap).first().click();
  if (opened.tapIfPresent) { await page.locator(opened.ready[0]).first().waitFor({ timeout: 30000 }); const button = page.locator(opened.tapIfPresent).first(); if (await button.isVisible()) await button.click(); }
  for (const ready of opened.ready) await page.locator(ready).first().waitFor({ timeout: 30000 });
  if (opened.still) await page.locator(opened.still).first().press("End");
  await page.evaluate("document.activeElement?.blur?.()");
  await page.waitForFunction(() => [...globalThis.document.images].every((img) => { const r = img.getBoundingClientRect(); return r.right <= 0 || r.left >= globalThis.innerWidth || r.bottom <= 0 || (img.complete && img.naturalWidth > 0); }), undefined, { timeout: 10000 });
  await page.waitForLoadState("networkidle");
}

export function runVisit(env, v) {
  const { approveUrl } = env;
  if (v.kind === "flow") {
    const { flow } = v;
    return visit(env, `flow ${flow.name}`, v.viewport, async (page, shot, saveDownload) => {
      const base = baseFor(env, flow);
      await page.goto(`${flow.host ? base.replace("127.0.0.1", flow.host) : base}/#${flow.page ?? "upcoming"}`, { waitUntil: "networkidle" });
      let checks = [];
      const shotChecked = async (file) => {
        await shot(file, env.out);
        const lost = await recheck(page, checks);
        if (lost) throw new Error(lost);
      };
      for (const [i, step] of flow.steps.entries()) {
        try { await runStep(page, step, (n) => shotChecked(`flow-${flow.name}-${n}`), (n, d) => saveDownload(`flow-${flow.name}-${n}`, d, env.out), () => auditPage(page, v.viewport)); }
        catch (e) { throw new Error(`step ${i + 1} (${JSON.stringify(step).slice(0, 80)}): ${String(e.message).split("\n")[0]}`, { cause: e }); }
        checks = checksAfter(checks, step);
      }
      await shotChecked(`flow-${flow.name}`);
    }, { allowConsole: flow.allow_console, phoneAgent: flow.phone_agent === true, mapkit: flow.mapkit });
  }
  if (v.kind === "reduced") {
    return visit(env, `reduced motion ${v.name}`, v.viewport, async (page) => {
      await openPage(page, pageBase(env, v.name), v.name);
      const moving = await animationsRunning(page);
      if (moving.length) throw new Error(`animations still run under prefers-reduced-motion: ${moving.slice(0, 5).join(", ")}`);
    }, { audit: false, reducedMotion: "reduce" });
  }
  const { base } = env;
  return visit(env, v.name, v.viewport, async (page, shot) => {
    if (OWN_PAGES.includes(v.name)) {
      if (!approveUrl) throw new Error("no approval page: seeding the demo assistants failed");
      await page.goto(approveUrl, { waitUntil: "networkidle" });
      await page.locator("button[value=allow]").waitFor({ timeout: 10000 });
    } else if (SIGNED_PAGES.includes(v.name)) {
      await openPage(page, localBase(pageBase(env, v.name)), v.name);
    } else {
      await setUpOffline(page, base);
      await page.goto("about:blank");
      await openPage(page, localBase(base), v.name);
    }
    await shot(v.name, env.images, true);
  }, { phoneAgent: OPENED_PAGES[v.name]?.phone === true });
}

export function readFlows(flowsDir) {
  if (!existsSync(flowsDir)) return { flows: [] };
  const flows = [];
  for (const f of readdirSync(flowsDir).filter((x) => x.endsWith(".json")).sort()) {
    let flow;
    try { flow = JSON.parse(readFileSync(join(flowsDir, f), "utf8")); } catch (e) { return { error: `flow ${f} isn't valid JSON (${e.message})` }; }
    const bad = flowProblems(flow);
    if (bad.length) return { error: `flow ${f}: ${bad.join("; ")}` };
    flows.push(flow);
  }
  return { flows };
}

async function main() {
  const args = process.argv.slice(2);
  const opt = (name, fallback) => { const i = args.indexOf(name); return i < 0 ? fallback : args.splice(i, 2)[1]; };
  const optAll = (name) => { const found = []; for (let i = args.indexOf(name); i >= 0; i = args.indexOf(name)) found.push(args.splice(i, 2)[1]); return found; };
  const given = optAll("--url").flatMap(urlsOf);
  const urls = [...(given.length ? given : urlsOf(process.env.WAYPOINT_VERIFY_URL))].filter((u, i, all) => all.indexOf(u) === i);
  const here = dirname(fileURLToPath(import.meta.url));
  const out = opt("--out", join(here, "../../artifacts/verify"));
  const images = opt("--images", join(here, "../../docs/src/assets/screenshots"));
  const now = new Date(opt("--now", process.env.WAYPOINT_VERIFY_NOW ?? FROZEN_NOW));
  const flowsDir = opt("--flows", join(here, "flows"));
  const only = optAll("--flow").flatMap(urlsOf);
  const signedBase = opt("--signed-url", undefined);
  const noKeyBase = opt("--no-key-url", undefined);
  if (!urls.length) { console.error("verify: no server address (--url or WAYPOINT_VERIFY_URL)"); process.exit(2); }
  const unknown = unknownPages(args);
  if (unknown.length) { console.error(`verify: no such page: ${unknown.join(", ")} (pages: ${PAGES.join(", ")})`); process.exit(2); }
  const { flows: everyFlow, error: flowError } = readFlows(flowsDir);
  if (flowError) { console.error(`verify: ${flowError}`); process.exit(2); }
  const missing = only.filter((n) => !everyFlow.some((f) => f.name === n));
  if (missing.length) { console.error(`verify: no such flow: ${missing.join(", ")}`); process.exit(2); }
  const pages = args.length ? args : PAGES;
  const flows = only.length ? everyFlow.filter((f) => only.includes(f.name)) : everyFlow;
  const visits = planVisits({ pages, flows, viewports: DEFAULT_VIEWPORTS, ownPages: OWN_PAGES, filtered: args.length > 0 || only.length > 0, flowsOnly: only.length > 0 });

  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });
  if (!args.length && !only.length) rmSync(images, { recursive: true, force: true });
  mkdirSync(images, { recursive: true });
  const started = Date.now();
  const startup = [];
  const { outcomes, failures } = await runPool({
    visits,
    workers: urls.length,
    prepare: async (worker) => {
      const base = urls[worker];
      const browser = await chromium.launch(launchOptions());
      let approveUrl = "";
      try { approveUrl = await seedAssistants(browser, base); }
      catch (e) { startup.push({ worker, reason: `seeding the demo assistants: ${String(e.message).split("\n")[0]}` }); }
      try { await warmMaps(browser, base); }
      catch (e) { startup.push({ worker, reason: `warming the map data: ${String(e.message).split("\n")[0]}` }); }
      if (signedBase && worker === 0) {
        try { await warmMaps(browser, signedBase); }
        catch (e) { startup.push({ worker, reason: `warming the map data on the signed-in server: ${String(e.message).split("\n")[0]}` }); }
      }
      if (noKeyBase && worker === 0) {
        try { await warmMaps(browser, noKeyBase); }
        catch (e) { startup.push({ worker, reason: `warming the map data on the server with no MapKit key: ${String(e.message).split("\n")[0]}` }); }
      }
      return { browser, base, signedBase, noKeyBase, approveUrl, now, images, out };
    },
    work: (v, env) => runVisit(env, v),
    release: (env) => env.browser.close(),
  });
  const { problems, notes, results } = summarize({ outcomes, failures, startup, urls });
  const seconds = Math.round((Date.now() - started) / 1000);

  writeFileSync(join(out, "report.json"), JSON.stringify({ base: urls[0], instances: urls, seconds, results, problems, notes }, null, 2));
  const shots = results.reduce((n, r) => n + r.screenshots.length, 0);
  console.log(`verify: ${results.length} visits, ${shots} screenshots in ${images}, ${seconds} s on ${urls.length} server${urls.length === 1 ? "" : "s"}`);
  for (const n of notes) console.log(`  note: ${n}`);
  for (const p of problems) console.error(`  FAIL: ${p}`);
  console.log(problems.length ? `verify: FAILED (${problems.length} problem${problems.length === 1 ? "" : "s"})` : "verify: OK, no console errors, 5xx responses or accessibility problems");
  process.exit(problems.length ? 1 : 0);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main().catch((e) => { console.error(e); process.exit(2); });
