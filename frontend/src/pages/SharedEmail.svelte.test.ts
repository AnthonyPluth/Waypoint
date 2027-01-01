// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), apiImage: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { AiSuggestion, Person, ReviewCandidate, SharedOnPhone, SharedToReview } from "$lib/api-types";
import { app } from "$lib/app.svelte";
import { anyDirty } from "$lib/drafts.svelte";
import { viewport } from "$lib/phone.svelte";
import { forgetShare, openShare } from "$lib/shared-email.svelte";
import { showShare } from "$lib/sharing";
import { toast } from "svelte-sonner";
import { segment, state, trip } from "../test/fixtures";
import SharedEmail from "./SharedEmail.svelte";

const OUT = { kind: "flight", provider: "Example Air", confirmation: "QW4R7T", origin: "BOS", destination: "DEN", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05", flight_number: "EX 410" } as AiSuggestion;
const BACK = { ...OUT, origin: "DEN", destination: "BOS", start_local: "2027-03-06T12:00", end_local: "2027-03-06T17:40", flight_number: "EX 411" } as AiSuggestion;
const STAY = { kind: "hotel", provider: "Sample Lodge", confirmation: "SL1", origin: "Sample Lodge", address: "5 Example Row, Denver, CO", start_local: "2027-03-02T15:00", end_local: "2027-03-06T11:00" } as AiSuggestion;
const GAPS = { kind: "hotel", provider: "Marlow Inn", origin: "Marlow Inn", start_local: "", end_local: "", start_date: "2027-04-09", end_date: "2027-04-12" } as AiSuggestion;
const EMAIL = { subject: "Your trip", sender_domain: "mail.example", received: "2026-12-29", text: "Your trip to Denver", html: "<p>Your trip to <b>Denver</b></p>", truncated: false, images: [] };

const found = (suggestions: AiSuggestion[], extra: Partial<SharedOnPhone> = {}): SharedOnPhone => ({ item_id: 5, suggestions, suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email: EMAIL, ...extra });
let share: SharedToReview;
let calls: [string, string, unknown][];
let same: ReviewCandidate | null;
let refuse: Record<string, string>;
let made: number;
let people: Partial<Person>[];
let review: string[];

beforeEach(() => {
  [calls, same, refuse, made, review, people] = [[], null, {}, 40, [], []];
  vi.mocked(toast.error).mockReset();
  vi.mocked(api).mockReset().mockImplementation((async (path: string, opts?: { method?: string; body?: unknown }) => {
    const method = opts?.method ?? "GET";
    if (method !== "GET") calls.push([method, path, opts?.body]);
    const no = Object.keys(refuse).find((part) => `${method} ${path}`.startsWith(part));
    if (no) throw new Error(refuse[no]);
    if (path === "/api/state") return state({ on_phone: true });
    if (path === "/api/people") return { people };
    if (path === "/api/trips") return { trips: [trip([segment({ id: 71 }), segment({ id: 72, kind: "hotel", origin: "Sample Lodge", destination: null })], { id: 9 })] };
    if (path === "/api/review/share") return share;
    if (path.endsWith("/same")) return { booking: same };
    if (path.endsWith("/attach")) return { ok: true, segment_id: 72 };
    if (path === "/api/segments") return { id: ++made, trip_id: 9 };
    if (method === "DELETE") { review.push(path); return { ok: true }; }
    throw new Error(`unexpected ${path}`);
  }) as never);
  app.state = state({ on_phone: true });
  location.hash = "#upcoming";
  viewport.split = false;
});
afterEach(() => { const open = openShare(); if (open) forgetShare(open); app.state = null; viewport.split = false; });

async function shows(what: SharedOnPhone, bookings = 0) {
  share = { ok: true, bookings, review: what.item_id === null ? 0 : 1, attached: false, on_phone: what };
  showShare({ kind: "text", id: "made-up-share", text: "x" });
  const page = render(SharedEmail);
  await screen.findByTestId("shared-mail");
  calls.length = 0;
  return page;
}
const card = (n: number) => screen.getAllByTestId("shared-booking")[n];
const settled = () => new Promise((done) => setTimeout(done, 20));
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const posted = (path: string) => calls.filter(([method, p]) => method === "POST" && p === path);
const mailPage = () => screen.getByTestId("preview-html").shadowRoot?.innerHTML ?? "";

describe("while the email is read", () => {
  it("says so with no invented progress, and that Review will have it", async () => {
    share = { ok: true, bookings: 0, review: 0, attached: false };
    vi.mocked(api).mockImplementation(() => new Promise(() => {}));
    showShare({ kind: "text", text: "x" });
    render(SharedEmail);
    expect(screen.getByRole("status")).toHaveTextContent("Reading your email… This can take up to half a minute.");
    const bar = screen.getByRole("progressbar", { name: "Reading your email" });
    expect(bar).not.toHaveAttribute("aria-valuenow");
    expect(document.body.textContent).not.toMatch(/\d+\s*%/);
  });

  it("says what went wrong when it couldn't be sent, and tries again", async () => {
    refuse = { "POST /api/review/share": "Waypoint was closed." };
    showShare({ kind: "text", text: "x" });
    render(SharedEmail);
    expect(await screen.findByRole("alert")).toHaveTextContent("Waypoint was closed.");
    refuse = {};
    share = { ok: true, bookings: 0, review: 1, attached: false, on_phone: found([OUT]) };
    await press("Try again");
    expect(await screen.findByText("BOS → DEN")).toBeInTheDocument();
  });
});

describe("one complete booking", () => {
  it("never takes the company from the sender's address", async () => {
    await shows(found([{ ...OUT, provider: undefined } as unknown as AiSuggestion]));
    expect(card(0)).toHaveTextContent("Airline Not found in the email");
    await press("Add another leg or booking");
    for (const field of screen.getAllByLabelText("Provider")) expect(field).toHaveValue("");
    await press("Edit BOS → DEN");
    for (const field of screen.getAllByLabelText("Provider")) expect(field).toHaveValue("");
  });

  it("shows its details, adds it with one tap and takes the email off Review", async () => {
    await shows(found([OUT]));
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found 1 booking. Check it against the email, then add it.");
    expect(card(0)).toHaveTextContent("Example Air EX 410");
    expect(within(card(0)).getByText("QW4R7T")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Add all/ })).toBeNull();
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByText("Added to your trips")).toBeInTheDocument();
    expect(posted("/api/segments").map(([, , body]) => body)).toEqual([{ kind: "flight", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05", provider: "Example Air", confirmation: "QW4R7T", origin: "BOS", destination: "DEN", details: { flight_number: "EX 410" } }]);
    await waitFor(() => expect(review).toEqual(["/api/review/5?segment=41&only=1&keep_matches=1"]));
    expect(screen.getByRole("link", { name: "Open trip: BOS → DEN" })).toHaveAttribute("href", "#trip/9");
    expect(screen.getByRole("status")).toHaveTextContent("All done. What you added is in your trips.");
    expect(screen.getByRole("link", { name: "Done" })).toHaveAttribute("href", "#upcoming");
  });

  it("keeps the booking as it is and says why when it couldn't be added", async () => {
    refuse = { "POST /api/segments": "That time doesn’t exist." };
    await shows(found([OUT]));
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByRole("alert")).toHaveTextContent("That time doesn’t exist.");
    expect([card(0).dataset.state, review]).toEqual(["open", []]);
  });

  it("names a traveller who is in the household as that person, and adds nothing while it can't tell who is", async () => {
    people = [{ id: 3, display_name: "Jane Doe", legal_name: null, aliases: [] }];
    refuse = { "GET /api/people": "Waypoint couldn’t load People." };
    await shows(found([{ ...OUT, travelers: [{ name: "Jane Doe", seat: "4A" }, { name: "Sam Printed", seat: "4B" }] } as unknown as AiSuggestion]));
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByRole("alert")).toHaveTextContent("Waypoint couldn’t load People.");
    expect([posted("/api/segments"), review]).toEqual([[], []]);
    refuse = {};
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByText("Added to your trips")).toBeInTheDocument();
    expect(posted("/api/segments").map(([, , body]) => (body as { travelers: unknown }).travelers)).toEqual([[{ person_id: 3, seat: "4A" }, { person_id: null, name: "Sam Printed", seat: "4B" }]]);
  });

  it("says when it was added but Review couldn't be tidied", async () => {
    refuse = { "DELETE /api/review": "No" };
    await shows(found([OUT]));
    await press("Add to my trips: BOS → DEN");
    await waitFor(() => expect(toast.error).toHaveBeenCalledExactlyOnceWith("Added, but couldn’t take it off Review: No"));
    expect(card(0).dataset.state).toBe("added");
  });

  it("offers to fill in a booking that is already there instead of adding a second one", async () => {
    same = { segment_id: 72, trip_id: 9, trip_name: "Trip to Denver", kind: "flight", provider: null, origin: "BOS", destination: "DEN", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05" };
    await shows(found([OUT]));
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByRole("group", { name: "This looks like a booking you already have" })).toHaveTextContent("Trip to Denver");
    expect(posted("/api/segments")).toEqual([]);
    await press("Fill in that booking");
    expect(await screen.findByText("Filled in your booking")).toBeInTheDocument();
    expect([posted("/api/segments").length, posted("/api/review/5/attach").length]).toEqual([0, 1]);
    expect(review).toEqual(["/api/review/5?segment=72&only=1&keep_matches=1"]);
  });

  it("adds it apart, or goes back, when it isn't the one already there", async () => {
    same = { segment_id: 72, trip_id: 9, trip_name: "Weekend away", kind: "flight", provider: null, origin: "BOS", destination: "DEN", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05" };
    await shows(found([OUT]));
    await press("Add to my trips: BOS → DEN");
    await screen.findByRole("group", { name: "This looks like a booking you already have" });
    await press("Go back");
    await press("Add to my trips: BOS → DEN");
    await userEvent.click(await screen.findByRole("button", { name: "Add as a separate booking" }));
    expect(await screen.findByText("Added to your trips")).toBeInTheDocument();
    expect(posted("/api/segments")).toHaveLength(1);
  });
});

describe("several bookings", () => {
  it("adds them all, asking about each, and leaves Review only at the end", async () => {
    await shows(found([OUT, BACK, STAY]));
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found 3 bookings.");
    await press("Add all 3");
    await waitFor(() => expect(screen.getAllByText("Added to your trips")).toHaveLength(3));
    expect(posted("/api/segments").map(([, , body]) => (body as { start_local: string }).start_local)).toEqual(["2027-03-02T07:15", "2027-03-06T12:00", "2027-03-02T15:00"]);
    await waitFor(() => expect(review).toEqual(["/api/review/5?suggestion=1&segment=41", "/api/review/5?suggestion=1&segment=42", "/api/review/5?segment=41&segment=42&segment=43&only=1&keep_matches=1"]));
  });

  it("adds one, tied to the email at once, skips one and leaves the third in Review in its right place", async () => {
    const page = await shows(found([OUT, BACK, STAY]));
    await press("Add to my trips: DEN → BOS");
    await screen.findByText("Added to your trips");
    await press("Skip Sample Lodge");
    expect(await screen.findByText("Skipped")).toBeInTheDocument();
    expect(review).toEqual(["/api/review/5?suggestion=2&segment=41"]);
    expect(screen.getByText(/Anything you haven’t added or skipped waits in Review/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Decide later" })).toHaveAttribute("href", "#review");
    expect(anyDirty()).toBe(false);
    page.unmount();
    await waitFor(() => expect(review).toEqual(["/api/review/5?suggestion=2&segment=41", "/api/review/5?suggestion=2"]));
  });

  it("leaves a skipped booking in Review as it was when the skip is undone, whatever came before", async () => {
    const page = await shows(found([OUT, BACK]));
    await press("Skip BOS → DEN");
    await press("Undo skipping BOS → DEN");
    expect(card(0).dataset.state).toBe("open");
    expect([anyDirty(), review]).toEqual([false, []]);
    expect(screen.getByText(/Anything you haven’t added or skipped waits in Review/)).toBeInTheDocument();
    await press("Skip BOS → DEN");
    await press("Skip DEN → BOS");
    await press("Undo skipping DEN → BOS");
    await press("Undo skipping BOS → DEN");
    page.unmount();
    await settled();
    expect(calls).toEqual([]);
  });

  it("takes what was skipped off Review only once the page is left, so closing the app loses nothing", async () => {
    const page = await shows(found([OUT, BACK]));
    await press("Skip DEN → BOS");
    await press("Skip BOS → DEN");
    expect(screen.getByRole("status")).toHaveTextContent("All done. You skipped everything in this email.");
    await settled();
    expect(calls).toEqual([]);
    page.unmount();
    await waitFor(() => expect(review).toEqual(["/api/review/5?only=1&keep_matches=1"]));
    expect(posted("/api/segments")).toEqual([]);
  });

  it("still ties the email to what was added when the rest was skipped", async () => {
    const page = await shows(found([OUT, BACK]));
    await press("Skip DEN → BOS");
    await press("Add to my trips: BOS → DEN");
    await screen.findByText("Added to your trips");
    await waitFor(() => expect(review).toEqual(["/api/review/5?suggestion=1&segment=41"]));
    expect(screen.getByRole("link", { name: "Done" })).toBeInTheDocument();
    page.unmount();
    await waitFor(() => expect(review).toEqual(["/api/review/5?suggestion=1&segment=41", "/api/review/5?segment=41&only=1&keep_matches=1"]));
  });

  it("adds a booking whose skip was undone like any other", async () => {
    await shows(found([OUT]));
    await press("Skip BOS → DEN");
    await press("Undo skipping BOS → DEN");
    await press("Add to my trips: BOS → DEN");
    expect(await screen.findByText("Added to your trips")).toBeInTheDocument();
    expect(posted("/api/review/5/same")).toHaveLength(1);
    expect(review).toEqual(["/api/review/5?segment=41&only=1&keep_matches=1"]);
  });

  it("says so when what was skipped couldn't be taken off Review", async () => {
    refuse = { "DELETE /api/review": "No" };
    const page = await shows(found([OUT]));
    await press("Skip BOS → DEN");
    page.unmount();
    await waitFor(() => expect(toast.error).toHaveBeenCalledExactlyOnceWith("Couldn’t take what you skipped off Review: No"));
  });

  it("adds only the ones with every detail when another lacks one", async () => {
    await shows(found([OUT, BACK, GAPS]));
    await press("Add the 2 with every detail");
    await waitFor(() => expect(screen.getAllByText("Added to your trips")).toHaveLength(2));
    expect(card(2).dataset.state).toBe("open");
  });
});

describe("a missing detail", () => {
  it("is blank and marked, and the booking can't be added until it is filled in", async () => {
    await shows(found([GAPS]));
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found 1 booking, but not every detail. Fill in what’s missing, then add it.");
    expect(card(0)).toHaveTextContent("3 details missing");
    expect(within(card(0)).getAllByText("Missing")).toHaveLength(3);
    expect(card(0)).toHaveTextContent("Fri, Apr 9, 2027, no time");
    expect(screen.queryByRole("button", { name: /^Add to my trips/ })).toBeNull();
    await press("Fill in what’s missing: Marlow Inn");
    const checkIn = screen.getByLabelText(/^Check-in/);
    expect(checkIn).toHaveFocus();
    expect(checkIn).toHaveValue("");
    expect(checkIn).toHaveAttribute("aria-invalid", "true");
    expect(checkIn).toHaveAccessibleDescription("Missing the time. The day in the email is Fri, Apr 9, 2027.");
    await press("Add to my trips");
    expect(calls).toEqual([]);
    await fireEvent.input(checkIn, { target: { value: "2027-04-09T15:00" } });
    await fireEvent.input(screen.getByLabelText(/^Check-out/), { target: { value: "2027-04-12T11:00" } });
    await userEvent.type(screen.getByLabelText(/^Address/), "8 Example Square, Portland, ME");
    expect(card(0)).not.toHaveTextContent("missing");
    await press("Add to my trips");
    expect(await screen.findByText("Added to your trips")).toBeInTheDocument();
    expect(posted("/api/segments")[0][2]).toMatchObject({ kind: "hotel", start_local: "2027-04-09T15:00", end_local: "2027-04-12T11:00", details: { address: "8 Example Square, Portland, ME" } });
  });

  it("can be a flight number, which has a field to fill in", async () => {
    await shows(found([{ ...OUT, flight_number: undefined } as AiSuggestion]));
    expect(within(card(0)).getByText("Not found in the email")).toBeInTheDocument();
    await press("Edit BOS → DEN");
    await userEvent.type(screen.getByLabelText("Flight number"), "EX 410");
    await press("Done");
    expect(card(0)).toHaveTextContent("Example Air EX 410");
    expect(anyDirty()).toBe(true);
  });
});

describe("the email", () => {
  it("is shown through the safe renderer when asked for, and says it is gone on leaving", async () => {
    const page = await shows(found([OUT], { email: { ...EMAIL, html: '<p onclick="x()">Your trip to <b>Denver</b></p><script>x()</script><img data-i="0" alt="Map">', images: [{ type: "image/png", data: "iVBORw0KGgo=" }] } }));
    expect(screen.getByRole("region", { name: "The email you shared" })).toHaveTextContent("mail.example · Sent Tue, Dec 29");
    expect(screen.getByText("Waypoint doesn’t keep this email. Once you leave this page, it’s gone from here.")).toBeInTheDocument();
    expect(screen.queryByTestId("preview-html")).toBeNull();
    await press("Show email");
    expect(mailPage()).toContain("<b>Denver</b>");
    expect(mailPage()).not.toMatch(/onclick|<script/);
    await waitFor(() => expect(mailPage()).toContain('src="data:image/png;base64,iVBORw0KGgo="'));
    await press("Hide email");
    expect(screen.queryByTestId("preview-html")).toBeNull();
    page.unmount();
    expect(openShare()).toBeNull();
  });

  it("stands beside the bookings with no button at desktop width", async () => {
    viewport.split = true;
    await shows(found([OUT]));
    expect(mailPage()).toContain("Denver");
    expect(screen.queryByRole("button", { name: "Show email" })).toBeNull();
  });
});

describe("a warning", () => {
  it("counts as decided, for the next one that waits, only when nothing of it is left to do", async () => {
    const decided = () => waitFor(() => expect(openShare()?.decided).toBe(true));
    await shows(found([OUT, BACK]));
    expect(openShare()?.decided).toBe(false);
    await press("Skip BOS → DEN");
    await settled();
    expect(openShare()?.decided).toBe(false);
    await press("Skip DEN → BOS");
    await decided();
    await press("Undo skipping DEN → BOS");
    await waitFor(() => expect(openShare()?.decided).toBe(false));
  });

  it.each([["has no booking", found([], { item_id: null }), true], ["was added without a question", found([], { item_id: null, segments: [71] }), true], ["leaves a reminder in Review", found([], { says: "Apple’s model couldn’t read this email." }), false]])("counts an email that %s as decided or not", async (_, what, expected) => {
    await shows(what);
    await settled();
    expect(openShare()?.decided).toBe(expected);
  });

  it("is shown once, above the bookings, until each is decided", async () => {
    const said = "Apple’s model took this email for a cancellation. Check that a booking still stands before you add it.";
    await shows(found([OUT], { suggestion_error: said, says: said }));
    expect(screen.getByRole("note")).toHaveTextContent(said);
    await press("Skip BOS → DEN");
    await screen.findByText("Skipped");
    expect(screen.queryByRole("note")).toBeNull();
  });

  it.each([
    [1, false, "One booking in this email couldn’t be read."], [2, false, "2 bookings in this email couldn’t be read."],
    [0, true, "It’s a long email, so check that nothing is left out or listed twice."],
    [1, true, "One booking in this email couldn’t be read. It’s a long email, so check that nothing is left out or listed twice."],
  ])("says plainly that %i couldn't be read, in parts %s", async (left_out, in_parts, says) => {
    await shows(found([OUT], { suggestion_error: "Only 1 of the AI’s 2 bookings could be used.", left_out, in_parts }));
    expect(screen.getByRole("note").textContent).toBe(says);
  });

  it("says so in the heading when none of them could be", async () => {
    await shows(found([], { suggestion_error: "None of the AI’s 2 bookings could be used.", left_out: 2 }));
    expect(screen.getByRole("status")).toHaveTextContent("2 bookings in this email couldn’t be read. Try again, or add the booking yourself from the email below. If you leave, a reminder waits in Review.");
    expect(document.body.textContent).not.toContain("the AI");
  });
});

describe("no booking to check", () => {
  it("says there is none, shows the email and lets one be added by hand", async () => {
    await shows(found([], { item_id: null }));
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found no booking in this email.");
    expect(mailPage()).toContain("Denver");
    await press("Add by hand");
    expect(screen.getByLabelText("What is it?")).toHaveFocus();
    expect(screen.queryByText(/details missing/)).toBeNull();
    expect(within(card(0)).getAllByText("Flight", { ignore: "option" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Leave without adding" })).toHaveAttribute("href", "#upcoming");
    await press("Add to my trips");
    expect(await screen.findByText("4 details missing")).toBeInTheDocument();
    expect(calls).toEqual([]);
    await press("Cancel this booking");
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found no booking in this email.");
  });

  it("doesn't offer to try again where Apple's model isn't available", async () => {
    const says = "Apple’s model isn’t available on this iPhone, so this email wasn’t read.";
    await shows(found([], { suggestion_error: says, says, try_again: false }));
    expect(screen.getByRole("status").textContent?.replace(/\s+/g, " ").trim()).toBe(`${says} Add the booking yourself from the email below. If you leave, a reminder waits in Review.`);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add by hand" }).className).toContain("bg-action");
  });

  it.each(["Apple’s model is busy or over its limit, so this email wasn’t read.", "Apple’s model took too long, so this email wasn’t read."])("says “%s” and what to do next", async (said) => {
    await shows(found([], { suggestion_error: said, says: said }));
    expect(screen.getByRole("status")).toHaveTextContent(`${said} Try again, or add the booking yourself from the email below. If you leave, a reminder waits in Review.`);
    expect(screen.queryByRole("note")).toBeNull();
    await press("Add by hand");
    expect(screen.getByText("Not sure yet? You can leave this page. A reminder of this email waits in Review.")).toBeInTheDocument();
    await press("Cancel this booking");
    share = { ok: true, bookings: 0, review: 1, attached: false, on_phone: found([OUT], { item_id: 6 }) };
    await press("Try again");
    expect(await screen.findByText("BOS → DEN")).toBeInTheDocument();
    await waitFor(() => expect(review).toEqual(["/api/review/5?only=1"]));
  });
});

describe("bookings that are in the trips already", () => {
  it("shows what was added without a question and opens the trip", async () => {
    await shows(found([], { item_id: null, segments: [71] }), 1);
    expect(screen.getByRole("status")).toHaveTextContent("This email’s booking is now in your trips. It had every detail, so you weren’t asked first. Open the trip to check or change it.");
    expect(await screen.findByTestId("already-added")).toHaveTextContent("JFK → LHR");
    expect(screen.getByRole("link", { name: "Open trip: Trip to London" })).toHaveAttribute("href", "#trip/9");
    expect(screen.getByRole("button", { name: "Add another leg or booking" })).toBeInTheDocument();
  });

  it("says when the email is about one that was there before", async () => {
    await shows(found([], { item_id: null, segments: [71] }));
    expect(screen.getByRole("status")).toHaveTextContent("This email is about a booking you already have.");
  });

  it("says when something in the email couldn't be read, and lets it be added", async () => {
    await shows(found([], { segments: [71, 72] }), 2);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("2 bookings from this email are now in your trips, but Waypoint couldn’t read everything in it. Check the email for anything left out, and add it here. If you leave, a reminder waits in Review."));
    expect(screen.getByRole("button", { name: "Add by hand" })).toBeInTheDocument();
    expect(mailPage()).toContain("Denver");
  });

  it("sends a question about which booking it is to Review", async () => {
    await shows(found([], { matches: 1 }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("The booking in this email fits more than one you already have. Choose which one in Review."));
    expect(screen.getByRole("link", { name: "Open Review" })).toHaveAttribute("href", "#review");
    expect(screen.queryByRole("button", { name: "Add by hand" })).toBeNull();
  });

  it("sends that question to Review too when it comes with bookings to check, once those are done", async () => {
    await shows(found([OUT], { matches: 1 }));
    expect(screen.getByRole("status")).toHaveTextContent("Waypoint found 1 booking. Check it against the email, then add it.");
    await press("Skip BOS → DEN");
    expect(screen.getByRole("status").textContent).toBe("Another booking in this email fits more than one you already have. Choose which one in Review.");
    await press("Undo skipping BOS → DEN");
    await press("Add to my trips: BOS → DEN");
    await screen.findByText("Added to your trips");
    expect(screen.getByRole("status").textContent).toBe("What you added is in your trips. Another booking in this email fits more than one you already have. Choose which one in Review.");
    expect(screen.getByRole("link", { name: "Open Review" })).toHaveAttribute("href", "#review");
    expect(screen.queryByRole("link", { name: "Done" })).toBeNull();
    await waitFor(() => expect(review).toEqual(["/api/review/5?segment=41&only=1&keep_matches=1"]));
  });

  it("counts what still needs a check beside what was added", async () => {
    await shows(found([GAPS], { segments: [71] }), 1);
    expect(screen.getByRole("status")).toHaveTextContent("1 booking from this email is now in your trips, and Waypoint found 1 more, but not every detail.");
    expect(await screen.findByTestId("already-added")).toBeInTheDocument();
  });
});
