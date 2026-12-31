export const SHARED_STATES = ["found", "missing"];

const flight = (number, from, to, start, end, zones) => ({ kind: "flight", provider: "Example Air", confirmation: "QW4R7T", flight_number: number, origin: from, destination: to, start_local: start, end_local: end, start_zone: zones[0], end_zone: zones[1], travelers: [], sources: {} });
const COASTS = ["America/New_York", "America/Denver"];
const FOUND = [flight("EX 410", "BOS", "DEN", "2027-03-02T07:15", "2027-03-02T10:05", COASTS), flight("EX 411", "DEN", "BOS", "2027-03-06T12:00", "2027-03-06T17:40", COASTS.toReversed())];
const MISSING = [{ kind: "hotel", provider: "Marlow Inn", confirmation: "MI2207", origin: "Marlow Inn", address: "5 Example Row, Denver, CO", start_local: "", end_local: "", start_date: "2027-04-09", end_date: "2027-04-12", travelers: [], sources: {} }];
const TEXTS = {
  found: { subject: "Your trip to Denver", lines: ["Your trip to Denver is booked.", "Confirmation QW4R7T", "EX 410, Tuesday 2 March 2027", "Boston (BOS) 7:15 AM to Denver (DEN) 10:05 AM", "EX 411, Saturday 6 March 2027", "Denver (DEN) 12:00 PM to Boston (BOS) 5:40 PM"] },
  missing: { subject: "Your stay at Marlow Inn", lines: ["Your room is booked.", "Confirmation MI2207", "Marlow Inn, 5 Example Row, Denver, CO", "9 April 2027 to 12 April 2027"] },
};

export const ITEM = 9001;
export const FIRST_SEGMENT = 9101;

export function sharedReply(state) {
  const { subject, lines } = TEXTS[state];
  return {
    ok: true, bookings: 0, review: 1, attached: false,
    on_phone: {
      item_id: ITEM, suggestions: state === "found" ? FOUND : MISSING, suggestion_error: null, says: null, left_out: 0, try_again: false, in_parts: false, segments: [], matches: 0,
      email: { subject, sender_domain: "mail.example", received: "2026-06-14", text: lines.join("\n"), html: `<div>${lines.map((line) => `<p>${line}</p>`).join("")}</div>`, truncated: false, images: [] },
    },
  };
}

export function waitingItem(state) {
  const { suggestions } = sharedReply(state).on_phone;
  return { id: ITEM, address: "", owner: "", mine: true, sender_domain: "mail.example", known_sender: false, holds_bookings: true, subject: null, has_email: false, received: "2026-06-14",
    reason: "generic", suggestions, suggestion_error: null, auto_read: true, count: 1, others: [] };
}

export function fakePhoneScript() {
  let waiting = { kind: "text", id: "made-up-share", text: "A made-up email" };
  const postMessage = async (message) => {
    if (message.type !== "pendingShare") throw new Error("Nothing is shared here.");
    const share = waiting;
    waiting = null;
    return { version: 1, share };
  };
  globalThis.webkit = { messageHandlers: { waypointPhone: { postMessage } } };
}

export async function fakePhone(page, state) {
  if (!SHARED_STATES.includes(state)) throw new Error(`fake_shared_email takes one of ${SHARED_STATES.join(", ")}`);
  let made = 0;
  await page.addInitScript(fakePhoneScript);
  await page.route("**/api/state", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), on_phone: true } });
  });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    await route.fulfill({ response, json: { ...data, items: [waitingItem(state), ...data.items] } });
  });
  await page.route("**/api/review/share", (route) => route.fulfill({ json: sharedReply(state) }));
  await page.route(`**/api/review/${ITEM}/preview`, (route) => route.fulfill({ json: { subject: null, text: "Waypoint doesn’t keep emails on this iPhone, only what it found in them. Open this one in your mail app.", html: null, truncated: false, original: true, images: 0 } }));
  await page.route(`**/api/review/${ITEM}/same`, (route) => route.fulfill({ json: { booking: null } }));
  await page.route(new RegExp(`/api/review/${ITEM}(\\?.*)?$`), (route) => route.fulfill({ json: { ok: true } }));
  await page.route("**/api/segments", (route) => (route.request().method() === "POST" ? route.fulfill({ json: { id: FIRST_SEGMENT + made++, trip_id: 1 } }) : route.fallback()));
}
