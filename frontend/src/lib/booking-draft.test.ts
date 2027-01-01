import { describe, expect, it } from "vitest";
import type { AiSuggestion } from "./api-types";
import { bodyOf, clearedFor, confirming, fingerprint, handDraft, missingIn, NOT_FOUND, readings, suggestedDraft, summaryOf, titleOf } from "./booking-draft";

const FLIGHT = { kind: "flight", provider: "Example Air", confirmation: "QW4R7T", origin: "BOS", destination: "DEN", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05", flight_number: "EX 410" } as AiSuggestion;
const STAY = { kind: "hotel", provider: "Sample Lodge", origin: "Sample Lodge", start_local: "", end_local: "", start_date: "2027-04-09", end_date: "2027-04-12" } as AiSuggestion;
const draft = (s: AiSuggestion, extra = {}) => ({ ...suggestedDraft("mail.example", s, 1), ...extra });
const rows = (s: AiSuggestion, extra = {}) => summaryOf(draft(s, extra), true);

describe("what a booking is missing", () => {
  it("is nothing when every required detail is there", () => {
    expect(missingIn(draft(FLIGHT))).toEqual({});
    expect(missingIn(draft(STAY, { start: "2027-04-09T15:00", end: "2027-04-12T11:00", startZone: "America/New_York" }))).toEqual({});
  });

  it("names each required detail and never fills one in, saying which day the email gives", () => {
    const stay = draft(STAY);
    expect(missingIn(stay)).toEqual({
      start: "Missing the time. The day in the email is Fri, Apr 9, 2027.", end: "Missing the time. The day in the email is Mon, Apr 12, 2027.",
      address: "Missing. Add the address, or choose the time zone." });
    expect([stay.start, stay.end]).toEqual(["", ""]);
    expect(Object.keys(missingIn(handDraft("mail.example")))).toEqual(["origin", "destination", "start", "end"]);
    expect(missingIn({ ...handDraft(""), ...clearedFor("cruise") })).toHaveProperty("startZone");
    expect(missingIn({ ...handDraft(""), ...clearedFor("car") })).not.toHaveProperty("destination");
  });

  it("wants an airport's code, not its city", () => {
    expect(missingIn(draft(FLIGHT, { origin: "Boston" }))).toEqual({ origin: "Enter the airport’s three-letter code, like JFK." });
    expect(missingIn(draft(FLIGHT, { origin: " bos " }))).toEqual({});
  });
});

describe("a booking in short", () => {
  it("shows a complete flight's times and code", () => {
    expect(titleOf(draft(FLIGHT))).toBe("BOS → DEN");
    expect(rows(FLIGHT)).toEqual([
      { field: "start", label: "Departs", lines: ["Tue, Mar 2, 2027, 7:15 AM"] }, { field: "end", label: "Arrives", lines: ["Tue, Mar 2, 2027, 10:05 AM"] },
      { field: "confirmation", label: "Confirmation", lines: ["QW4R7T"] }]);
  });

  it("leaves a missing detail blank and marked, with the day the email gives beside it", () => {
    expect(rows(STAY)).toEqual([
      { field: "start", label: "Check-in", lines: [], missing: true, note: "Fri, Apr 9, 2027, no time" }, { field: "end", label: "Check-out", lines: [], missing: true, note: "Mon, Apr 12, 2027, no time" },
      { field: "address", label: "Address", lines: [], missing: true }, { field: "confirmation", label: "Confirmation", lines: [], note: NOT_FOUND }]);
    expect(rows({ ...FLIGHT, origin: "", destination: "" }).filter((r) => r.missing).map((r) => r.label)).toEqual(["From", "To"]);
  });

  it("says when the email has no code or flight number, and only for a booking read from an email", () => {
    const bare = { ...FLIGHT, confirmation: undefined, flight_number: undefined } as AiSuggestion;
    expect(rows(bare).filter((r) => r.note).map((r) => r.field)).toEqual(["flight_number", "confirmation"]);
    expect(summaryOf({ ...draft(bare), suggested: false }, true).filter((r) => r.note)).toEqual([]);
  });

  it("says when the email names no company", () => {
    const unnamed = (s: AiSuggestion) => summaryOf(suggestedDraft("", { ...s, provider: undefined } as AiSuggestion, 1), true).filter((r) => r.field === "provider");
    expect(unnamed(FLIGHT)).toEqual([{ field: "provider", label: "Airline", lines: [], note: NOT_FOUND }]);
    expect(unnamed(STAY)).toEqual([{ field: "provider", label: "Booked with", lines: [], note: NOT_FOUND }]);
  });

  it("shows a price only where costs are shown", () => {
    const paid = { ...FLIGHT, price_minor: 12000, price_currency: "USD" } as AiSuggestion;
    expect(rows(paid).find((r) => r.field === "cost")?.lines).toEqual(["$120.00"]);
    expect(summaryOf(draft(paid), false).find((r) => r.field === "cost")).toBeUndefined();
  });

  it.each([
    ["hotel", { origin: "Sample Lodge" }, "Sample Lodge"], ["hotel", {}, "Example"], ["train", { origin: "Harbour St", destination: "Hill Rd" }, "Harbour St → Hill Rd"], ["train", { destination: "Hill Rd" }, "To Hill Rd"],
    ["car", { origin: "Hill Rd" }, "Example · Hill Rd"], ["cruise", { origin: "Harbour", details: { ship: "Sample Star" } }, "Sample Star · Harbour"], ["parking", { provider: "" }, "Parking"], ["flight", {}, "Flight"],
  ])("titles a %s by what is known of it", (kind, known, title) => {
    expect(titleOf({ ...handDraft("example.example"), ...clearedFor(kind), ...known })).toBe(title);
  });
});

describe("the readings of an email", () => {
  it("are one each, but the two readings of one booking are a choice", () => {
    const fixed = { ...FLIGHT, parsed: true, alternative: 1 } as AiSuggestion;
    const read = { ...FLIGHT, origin: "BWI", alternative: 1 } as AiSuggestion;
    expect(readings([STAY, read, fixed]).map((r) => [r.main.pick, r.other?.pick])).toEqual([[1, undefined], [3, 2]]);
    expect(readings([STAY, FLIGHT]).map((r) => [r.main.pick, r.other?.pick])).toEqual([[1, undefined], [2, undefined]]);
  });

  it("are unchanged until a field is", () => {
    const one = confirming(draft(FLIGHT), draft(STAY));
    expect([fingerprint(one.draft), fingerprint(one.draft.other ?? one.draft)]).toEqual([one.draft.base, one.draft.other?.base]);
    expect(fingerprint({ ...one.draft, confirmation: "OTHER1" })).not.toBe(one.draft.base);
  });

  it("become the booking that is sent, with no time or place of Waypoint's own", () => {
    expect(bodyOf(draft(FLIGHT), [])).toEqual({ kind: "flight", start_local: "2027-03-02T07:15", end_local: "2027-03-02T10:05", provider: "Example Air", confirmation: "QW4R7T", origin: "BOS", destination: "DEN", details: { flight_number: "EX 410" } });
    expect(bodyOf(draft(STAY), [])).toContain("time zone");
    expect(bodyOf(draft(FLIGHT, { cost: "abc" }), [])).toContain("Enter the cost");
  });
});
