// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/svelte";
import { createRawSnippet } from "svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));

import { api } from "$lib/api";
import { forgetAirportZones } from "$lib/airport-zones";
import type { FlightStatus, Segment } from "$lib/api-types";
import { arcPoint, arcTravelled, BOARDING_MINUTES, LIVE_STATUS_STARTS_DAYS } from "$lib/flightcard";
import { instant } from "$lib/trips";
import { segment } from "../../test/fixtures";
import FlightCard from "./FlightCard.svelte";

const DEN = "America/Denver";
const AIRPORTS: Record<string, object> = {
  DEN: { code: "DEN", name: "Denver International Airport", city: "Denver", country: "US", zone: DEN },
  GJT: { code: "GJT", name: "Grand Junction Regional Airport", city: "Grand Junction", country: "US", zone: DEN },
  MTJ: { code: "MTJ", name: "Montrose Regional Airport", city: "Montrose", country: "US", zone: DEN },
  JFK: { code: "JFK", name: "John F. Kennedy International Airport", city: "New York", country: "US", zone: "America/New_York" },
  LHR: { code: "LHR", name: "Heathrow Airport", city: "London", country: "GB", zone: "Europe/London" },
};

const booked = segment({
  id: 3, provider: "Example Air", origin: "DEN", destination: "GJT", start_local: "2025-06-12T09:40", start_zone: DEN, end_local: "2025-06-12T10:52", end_zone: DEN,
  details: { flight_number: "EA 214", cabin: "Economy" }, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: "12A" }],
});
const at = (local: string) => instant(local, DEN);
const status = (now: number, minutesAgo: number, extra: Partial<FlightStatus> = {}): FlightStatus => ({
  segment_id: 3, state: "scheduled", origin: "DEN", destination: "GJT", dep_scheduled: "2025-06-12T09:40", dep_estimated: null, dep_actual: null, dep_zone: DEN,
  dep_terminal: null, dep_gate: null, arr_scheduled: "2025-06-12T10:52", arr_estimated: null, arr_actual: null, arr_zone: DEN, arr_terminal: null, arr_gate: null,
  arr_baggage: null, dep_check_in: null, delay_minutes: null, fetched_at: new Date(now - minutesAgo * 60_000).toISOString(), ...extra,
});


type Hero = { top: string | null; tone: string | null; sentence: string; big: string; quiet: string; times: [string, string]; zones: [string, string]; facts: [string, string][] };
type Case = { name: string; now: number; status?: FlightStatus; label: string; hero: Hero };
const mk = (now: number, minutesAgo: number, extra: Partial<FlightStatus>) => status(now, minutesAgo, extra);
const NOW = {
  scheduled: at("2025-06-09T08:00"), boarding: at("2025-06-12T09:15"), delayed: at("2025-06-12T08:50"), air: at("2025-06-12T10:14"),
  landed: at("2025-06-12T10:55"), cancelled: at("2025-06-12T08:30"), diverted: at("2025-06-12T10:20"), none: at("2025-06-02T08:00"),
};
const ZONES: [string, string] = ["MDT", "MDT"];
const CASES: Case[] = [
  { name: "scheduled", now: NOW.scheduled, status: mk(NOW.scheduled, 4, { dep_terminal: "B" }), label: "EA 214, Denver to Grand Junction, scheduled, departs Thu Jun 12 at 9:40 am",
    hero: { top: "In 3 days", tone: "primary", sentence: "Your flight to Grand Junction", big: "Departs 9:40 AM", quiet: "Thu Jun 12 · on time", times: ["9:40 AM", "10:52 AM"], zones: ZONES, facts: [["Terminal", "B"], ["Gate", "—Not known yet"], ["Seat", "12A"]] } },
  { name: "boarding", now: NOW.boarding, status: mk(NOW.boarding, 2, { dep_terminal: "B", dep_gate: "B14" }), label: "EA 214, Denver to Grand Junction, boarding at gate B14, departs 9:40 am",
    hero: { top: "Boarding", tone: "primary", sentence: "Boarding now, to Grand Junction", big: "Departs 9:40 AM", quiet: "Thu Jun 12 · on time", times: ["9:40 AM", "10:52 AM"], zones: ZONES, facts: [["Terminal", "B"], ["Gate", "B14"], ["Seat", "12A"]] } },
  { name: "delayed", now: NOW.delayed, label: "EA 214, Denver to Grand Junction, delayed 35 minutes, now departs 10:15 am",
    status: mk(NOW.delayed, 4, { state: "delayed", dep_estimated: "2025-06-12T10:15", arr_estimated: "2025-06-12T11:27", dep_terminal: "B", dep_gate: "B14", delay_minutes: 35 }),
    hero: { top: "Delayed", tone: "signal", sentence: "Your flight to Grand Junction", big: "Departs 10:15 AM", quiet: "35 min late · was Originally 9:40 AM", times: ["10:15 AM", "11:27 AM"], zones: ZONES, facts: [["Terminal", "B"], ["Gate", "B14"], ["Seat", "12A"]] } },
  { name: "in the air", now: NOW.air, label: "EA 214, Denver to Grand Junction, in the air, lands 10:52 am in 38 minutes",
    status: mk(NOW.air, 1, { state: "departed", dep_actual: "2025-06-12T09:46", arr_estimated: "2025-06-12T10:52", arr_terminal: "1", arr_gate: "A3" }),
    hero: { top: "38 min left", tone: "primary", sentence: "In the air to Grand Junction", big: "Lands 10:52 AM", quiet: "Updated 1 minute ago", times: ["9:46 AM", "10:52 AM"], zones: ZONES, facts: [["Arrival term", "1"], ["Arrival gate", "A3"], ["Bag claim", "—Not known yet"]] } },
  { name: "landed", now: NOW.landed, label: "EA 214, Denver to Grand Junction, landed 10:49 am, 3 minutes early",
    status: mk(NOW.landed, 1, { state: "landed", dep_actual: "2025-06-12T09:46", arr_actual: "2025-06-12T10:49", arr_terminal: "1", arr_gate: "A3" }),
    hero: { top: "3 min early", tone: "success", sentence: "You are in Grand Junction", big: "Landed 10:49 AM", quiet: "Updated 1 minute ago", times: ["9:46 AM", "10:49 AM"], zones: ZONES, facts: [["Arrival term", "1"], ["Arrival gate", "A3"], ["Bag claim", "—Not known yet"]] } },
  { name: "cancelled", now: NOW.cancelled, status: mk(NOW.cancelled, 12, { state: "cancelled", dep_gate: "B14" }), label: "EA 214, Denver to Grand Junction, cancelled",
    hero: { top: "Cancelled", tone: "signal", sentence: "Your flight to Grand Junction", big: "Cancelled", quiet: "Contact Example Air about rebooking.", times: ["9:40 AM", "10:52 AM"], zones: ZONES, facts: [["Terminal", "—Not known yet"], ["Gate", "—Not known yet"], ["Seat", "12A"]] } },
  { name: "diverted", now: NOW.diverted, label: "EA 214, Denver to Montrose, diverted, expected to land 10:41 am",
    status: mk(NOW.diverted, 3, { state: "diverted", destination: "MTJ", dep_actual: "2025-06-12T09:46", arr_estimated: "2025-06-12T10:41", arr_gate: "C2" }),
    hero: { top: "Diverted", tone: "signal", sentence: "Diverted to Montrose", big: "Lands 10:41 AM", quiet: "Was headed to Grand Junction · Updated 3 minutes ago", times: ["9:46 AM", "10:41 AM"], zones: ZONES, facts: [["Arrival term", "—Not known yet"], ["Arrival gate", "—Not known yet"], ["Bag claim", "—Not known yet"]] } },
  { name: "scheduled with no live data", now: NOW.none, label: "EA 214, Denver to Grand Junction, scheduled, no live status yet",
    hero: { top: "In 10 days", tone: "primary", sentence: "Your flight to Grand Junction", big: "Departs 9:40 AM", quiet: "Thu Jun 12 · Times from your booking.", times: ["9:40 AM", "10:52 AM"], zones: ZONES, facts: [["Terminal", "—Not known yet"], ["Gate", "—Not known yet"], ["Seat", "12A"]] } },
];

const draw = (c: { segment?: Segment; now: number; status?: FlightStatus }, extra: Record<string, unknown> = {}) =>
  render(FlightCard, { segment: c.segment ?? booked, status: c.status, liveOn: true, now: c.now, ...extra });
const flat = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim() ?? "";
const timesOf = (card: HTMLElement) => ["origin", "destination"].map((side) => card.querySelector(`[data-when='${side}'] time`)?.textContent);
const zonesOf = (card: HTMLElement) => ["origin", "destination"].map((side) => card.querySelector(`[data-zone='${side}']`)?.textContent);
const facts = (card: HTMLElement) => [...card.querySelectorAll("[data-facts] > div")].map((f) => [f.querySelector("dt")?.textContent?.trim(), f.querySelector("dd")?.textContent?.replace(/\s+/g, " ").trim()]);
const classesOf = async (c: Case) => {
  const { container, unmount } = draw(c);
  await screen.findByRole("article");
  const got = [...container.querySelectorAll("article *")].flatMap((el) => [...el.classList].filter((cls) => /^text-(primary|success|signal-ink)$/.test(cls) || /^bg-(primary|success|signal)$/.test(cls)));
  unmount();
  return [...new Set(got)].sort();
};

beforeEach(() => {
  forgetAirportZones();
  vi.mocked(api).mockReset().mockImplementation(async (path: string) => {
    const found = AIRPORTS[path.split("/").pop() ?? ""];
    if (!found) throw new Error("No such airport");
    return found;
  });
});

describe("the hero card in eight states", () => {
  it.each(CASES)("shows $name", async (c) => {
    draw(c);
    const card = await screen.findByRole("article", { name: c.label });
    const h = c.hero;
    expect(card).toHaveAttribute("data-hero");
    await waitFor(() => expect(card.querySelector("[data-sentence]")).toHaveTextContent(h.sentence));
    expect(card.querySelector("[data-top]")).toHaveTextContent(h.top as string);
    expect(card.querySelector("[data-top]")).toHaveAttribute("data-tone", h.tone as string);
    expect(flat(card.querySelector("[data-big]"))).toBe(h.big);
    expect(flat(card.querySelector("[data-quiet]"))).toBe(h.quiet);
    expect(timesOf(card)).toEqual(h.times);
    expect(zonesOf(card)).toEqual(h.zones);
    expect(facts(card)).toEqual(h.facts.map(([label, value]) => [label, value]));
    expect(card.querySelector("[data-carrier]")).toHaveTextContent("Example Air EA 214");
    expect(card.querySelector("img")).toBeNull();
  });

  it("never repeats the state, the time or the gate in the plain sentence", async () => {
    for (const c of CASES) {
      const { unmount } = draw(c);
      const card = await screen.findByRole("article");
      await waitFor(() => expect(card.querySelector("[data-sentence]")?.textContent).toMatch(/Grand Junction|Montrose/));
      expect(card.querySelector("[data-sentence]")?.textContent).not.toMatch(/\d|Delayed|Landed|gate/i);
      unmount();
    }
  });

  it("colours only by the three rules: blue for now, green for good news, amber for a change", async () => {
    expect(await classesOf(CASES[0])).toEqual(["text-primary", "text-success"]);
    expect(await classesOf(CASES[1])).toEqual(["bg-primary", "text-primary", "text-success"]);
    expect(await classesOf(CASES[2])).toEqual(["bg-signal", "text-signal-ink"]);
    expect(await classesOf(CASES[3])).toEqual(["text-primary"]);
    expect(await classesOf(CASES[4])).toEqual(["text-success"]);
    expect(await classesOf(CASES[5])).toEqual(["bg-signal"]);
    expect(await classesOf(CASES[6])).toEqual(["bg-signal", "text-primary", "text-signal-ink"]);
    expect(await classesOf(CASES[7])).toEqual(["text-primary"]);
  });

  it("is an article, not a link or a button, until it is given an address or a detail handler", async () => {
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    expect(within(card).queryByRole("link")).toBeNull();
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("marks a late landing in amber and an exact one as On time in green", async () => {
    const late = { ...CASES[4], status: mk(NOW.landed, 1, { state: "landed", dep_actual: "2025-06-12T09:46", arr_actual: "2025-06-12T11:04" }) };
    const first = draw(late);
    expect(await screen.findByText("12 min late")).toHaveClass("text-signal-ink");
    first.unmount();
    const exact = { ...CASES[4], status: mk(NOW.landed, 1, { state: "landed", dep_actual: "2025-06-12T09:46", arr_actual: "2025-06-12T10:52" }) };
    draw(exact);
    expect(await screen.findByText("On time")).toHaveClass("text-success");
  });
});

describe("times", () => {
  it("shows both changed times in amber with the booked ones struck above, and the old departure struck on the quiet line, read as Originally", async () => {
    draw(CASES[2]);
    const card = await screen.findByRole("article");
    const [dep, arr] = ["origin", "destination"].map((side) => card.querySelector(`[data-when='${side}']`) as HTMLElement);
    expect(dep).toHaveClass("text-signal-ink");
    expect(arr).toHaveClass("text-signal-ink");
    expect(dep.querySelector("s")).toHaveTextContent("Originally 9:40 AM");
    expect(arr.querySelector("s")).toHaveTextContent("Originally 10:52 AM");
    const quiet = card.querySelector("[data-quiet]") as HTMLElement;
    expect(quiet.querySelector("s")).toHaveTextContent("Originally 9:40 AM");
    expect(quiet.querySelector("span.text-signal-ink")).toHaveTextContent("35 min late");
  });

  it("leaves a time that has not changed white", async () => {
    draw(CASES[3]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-when='origin']")).not.toHaveClass("text-signal-ink");
  });

  it("strikes a cancelled flight’s times, greys the codes and draws no plane", async () => {
    draw(CASES[5]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-when='origin']")).toHaveClass("line-through", "text-label");
    expect(card.querySelector("[data-code='origin']")).toHaveClass("text-label");
    expect(card.querySelector("[data-plane]")).toBeNull();
    expect(card.querySelector("[data-travelled]")).toBeNull();
  });

  it("shows the diverted airport with the booked one struck small above it, and the new time in amber", async () => {
    draw(CASES[6]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-was]")).toHaveTextContent("GJT");
    expect(card.querySelector("[data-was]")).toHaveClass("line-through");
    expect(card.querySelector("[data-code='destination']")).toHaveTextContent("MTJ");
    expect(card.querySelector("[data-when='destination']")).toHaveClass("text-signal-ink");
    expect(card.querySelector("[data-plane]")).not.toBeNull();
  });

  it("says where it lands is not known when a diverted status names no other airport", async () => {
    draw({ now: NOW.diverted, status: mk(NOW.diverted, 3, { state: "diverted", destination: "GJT", dep_actual: "2025-06-12T09:46" }) });
    const card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-quiet]"))).toBe("Where it lands isn’t known yet. · Updated 3 minutes ago");
    expect(card.querySelector("[data-was]")).toBeNull();
  });

  it("shows each time at its own airport with its zone, never converted, and says when the arrival is a day later", async () => {
    const overnight = segment({ id: 4, provider: "American Airlines", origin: "JFK", destination: "LHR", start_local: "2026-11-20T19:00", start_zone: "America/New_York", end_local: "2026-11-21T07:10", end_zone: "Europe/London", details: { flight_number: "AA 101" } });
    draw({ segment: overnight, now: instant("2026-11-20T12:00", "America/New_York") });
    const card = await screen.findByRole("article", { name: /^AA 101, New York to London, scheduled, departs Fri Nov 20 at 7:00 pm$/ });
    expect(timesOf(card)).toEqual(["7:00 PM", "7:10 AM"]);
    expect(zonesOf(card)).toEqual(["EST", "GMT"]);
    expect(card.querySelector("[data-when='destination'] [data-later]")).toHaveTextContent("+1 day");
    expect(within(card).getByText(/, 1 day later on the calendar than departure/)).toHaveClass("sr-only");
  });

  it("puts each time in a time element with its wall-clock value", async () => {
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    expect([...card.querySelectorAll("time")].map((t) => t.getAttribute("datetime"))).toEqual(["2025-06-12T09:40", "2025-06-12T10:52"]);
  });

  it("marks the new departure of a delay past midnight as a later day", async () => {
    const late = { ...booked, start_local: "2025-06-12T23:40", end_local: "2025-06-13T00:52" };
    const now = at("2025-06-12T22:00");
    draw({ segment: late, now, status: status(now, 2, { state: "delayed", dep_scheduled: "2025-06-12T23:40", dep_estimated: "2025-06-13T00:30", arr_scheduled: "2025-06-13T00:52", arr_estimated: "2025-06-13T01:42", delay_minutes: 50 }) });
    const card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-big]"))).toBe("Departs 12:30 AM");
    expect(flat(card.querySelector("[data-quiet]"))).toBe("50 min late · was Originally 11:40 PM");
    expect(card.querySelector("[data-when='origin'] [data-later]")).toHaveTextContent("+1 day");
  });
});

describe("the baggage claim", () => {
  it("shows the belt as Bag claim as soon as it is known after landing, and nothing for a flight that is not on the ground or was diverted", async () => {
    const landed = draw({ now: NOW.landed, status: mk(NOW.landed, 1, { state: "landed", dep_actual: "2025-06-12T09:46", arr_actual: "2025-06-12T10:49", arr_terminal: "1", arr_gate: "A3", arr_baggage: "7" }) });
    expect(facts(await screen.findByRole("article"))[2]).toEqual(["Bag claim", "7"]);
    landed.unmount();
    draw({ now: NOW.diverted, status: mk(NOW.diverted, 3, { state: "diverted", destination: "MTJ", dep_actual: "2025-06-12T09:46", arr_estimated: "2025-06-12T10:41", arr_baggage: "7" }) });
    expect(facts(await screen.findByRole("article"))[2]).toEqual(["Bag claim", "—Not known yet"]);
  });
});

describe("the three facts", () => {
  it("shows Terminal, Gate and Seats before departure and Arrival term, Arrival gate and Bag claim in the air and once landed, under one hairline", async () => {
    for (const [c, labels] of [[CASES[0], "Terminal Gate Seat"], [CASES[2], "Terminal Gate Seat"], [CASES[3], "Arrival term Arrival gate Bag claim"], [CASES[4], "Arrival term Arrival gate Bag claim"]] as const) {
      const { unmount } = draw(c);
      const card = await screen.findByRole("article");
      expect(facts(card).map(([label]) => label).join(" ")).toBe(labels);
      expect(card.querySelector("[data-facts]")).toHaveClass("border-t");
      unmount();
    }
  });

  it("aligns the three facts left, centre and right, with a seat in the mono face", async () => {
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    const cols = [...card.querySelectorAll("[data-facts] > div")];
    expect(cols.map((c) => ["text-left", "text-center", "text-right"].find((k) => c.classList.contains(k)))).toEqual(["text-left", "text-center", "text-right"]);
    expect(cols[2].querySelector("dd")).toHaveClass("font-mono");
  });

  it("shows a dash with the hidden words Not known yet for each fact it doesn’t hold, and never leaves a column out", async () => {
    draw(CASES[3]);
    const card = await screen.findByRole("article");
    const unknown = [...card.querySelectorAll("[data-facts] dd")].filter((dd) => dd.textContent?.includes("Not known yet"));
    expect(unknown).toHaveLength(1);
    expect(unknown[0].querySelector("[aria-hidden='true']")).toHaveTextContent("—");
    expect(unknown[0].querySelector(".sr-only")).toHaveTextContent("Not known yet");
    expect(card.querySelectorAll("[data-facts] > div")).toHaveLength(3);
  });

  it("falls back to the booking’s terminal, and to the live one when there is one", async () => {
    const withTerminal = { ...booked, details: { ...booked.details, terminal: "T2" } };
    const first = draw({ segment: withTerminal, now: NOW.none });
    let card = await screen.findByRole("article");
    expect(card.querySelector("[data-facts] > div")).toHaveTextContent("T2");
    first.unmount();
    draw({ segment: withTerminal, now: NOW.scheduled, status: CASES[0].status });
    card = await screen.findByRole("article");
    expect(card.querySelector("[data-facts] > div")).toHaveTextContent("B");
  });

  it("lists every traveller’s seat in order, and the first seat with +N from three", async () => {
    const two = { ...booked, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: "12B" }, { id: 2, person_id: null, name: "Sam Doe", seat: "12A" }] };
    const first = draw({ segment: two, now: NOW.none });
    expect(facts(await screen.findByRole("article"))[2]).toEqual(["Seats", "12A, 12B"]);
    first.unmount();
    const three = { ...two, travelers: [...two.travelers, { id: 3, person_id: null, name: "Kim Doe", seat: "14C" }] };
    draw({ segment: three, now: NOW.none });
    expect(facts(await screen.findByRole("article"))[2]).toEqual(["Seats", "12A +2"]);
  });

  it("lists each traveller beside their seat only when the page says travellers are shown, and with two or more", async () => {
    const two = { ...booked, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: "12B" }, { id: 2, person_id: null, name: "Sam Doe", seat: "12A" }] };
    const first = draw({ segment: two, now: NOW.none });
    await screen.findByRole("article");
    expect(first.container.querySelector("[data-seats]")).toBeNull();
    first.unmount();
    const shown = draw({ segment: two, now: NOW.none }, { travellers: true });
    const list = await waitFor(() => { const el = shown.container.querySelector("[data-seats]"); expect(el).not.toBeNull(); return el as HTMLElement; });
    expect([...list.querySelectorAll("li")].map(flat)).toEqual(["JDJane Doe12B", "SDSam Doe12A"]);
    shown.unmount();
    const alone = draw({ now: NOW.none }, { travellers: true });
    await screen.findByRole("article");
    expect(alone.container.querySelector("[data-seats]")).toBeNull();
  });
});

describe("the type of the hero card", () => {
  it("sets the airport codes, the times and the seat values in Geist Mono (font-mono), and the big time in the body face", async () => {
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    for (const side of ["origin", "destination"]) {
      expect(card.querySelector(`[data-code='${side}']`)).toHaveClass("font-mono");
      expect(card.querySelector(`[data-when='${side}']`)).toHaveClass("font-mono");
    }
    expect(card.querySelector("[data-big]")).toHaveTextContent("Departs 9:40 AM");
    expect(card.querySelector("[data-big] .font-mono")).toBeNull();
    expect(card.querySelector("[data-facts] > div:last-child dd")).toHaveClass("font-mono");
  });

  it("sets the booked airport struck above a diverted flight's new one, and the struck old departure, in the mono face too", async () => {
    draw(CASES[6]);
    const diverted = await screen.findByRole("article");
    expect(diverted.querySelector("[data-was]")).toHaveClass("font-mono");
    expect(diverted.querySelector("[data-code='destination']")).toHaveClass("font-mono");
    cleanup();
    draw(CASES[2]);
    const delayed = await screen.findByRole("article");
    expect(delayed.querySelector("[data-quiet] s")).toHaveClass("font-mono");
  });

  it("sets each traveller's seat in the mono face", async () => {
    const two = { ...booked, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: "12B" }, { id: 2, person_id: null, name: "Sam Doe", seat: "12A" }] };
    draw({ segment: two, now: NOW.none }, { travellers: true });
    const list = await waitFor(() => { const el = document.querySelector("[data-seats]"); expect(el).not.toBeNull(); return el as HTMLElement; });
    expect([...list.querySelectorAll("li > span.font-mono")].map(flat)).toEqual(["12B", "12A"]);
  });

  it("has no edge and no shadow, like the booking cards, whatever its state", async () => {
    for (const c of CASES) {
      const { unmount } = draw(c);
      const card = await screen.findByRole("article");
      expect(card).toHaveClass("bg-card", "rounded-hero");
      expect(card.className).not.toMatch(/(^|\s)(border|shadow)(-|\s|$)/);
      unmount();
    }
  });

  it("keeps the focus ring of a highlighted card", async () => {
    draw(CASES[0], { highlight: true });
    expect(await screen.findByRole("article")).toHaveClass("ring-2", "ring-ring");
  });
});

describe("the traveller rows keep the two notes the footer had", () => {
  const aa = { ...booked, provider: "American Airlines" };

  it("says a traveller is not matched to a person in People, with a link, even when they are the only one", async () => {
    draw({ segment: { ...aa, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: "12B" }] }, now: NOW.none }, { travellers: true });
    const note = await waitFor(() => { const el = document.querySelector("[data-unmatched]"); expect(el).not.toBeNull(); return el as HTMLElement; });
    expect(note).toHaveTextContent("Not matched to a person in People");
    expect(note.querySelector("a")).toHaveAttribute("href", "#people");
  });

  it("says nothing for a traveller who is matched, or when the page does not show travellers", async () => {
    const first = draw({ segment: { ...aa, travelers: [{ id: 1, person_id: 1, name: "Jane Doe", seat: "12B" }, { id: 2, person_id: 2, name: "Sam Doe", seat: "12A" }] }, now: NOW.none }, { travellers: true });
    await screen.findByRole("article");
    expect(first.container.querySelector("[data-unmatched]")).toBeNull();
    first.unmount();
    const hidden = draw({ segment: { ...aa, travelers: [{ id: 1, person_id: null, name: "Jane Doe", seat: null }] }, now: NOW.none });
    await screen.findByRole("article");
    expect(hidden.container.querySelector("[data-unmatched]")).toBeNull();
  });

  it("says nobody is listed on a booking with no travellers, only where travellers are shown", async () => {
    const none = { ...aa, travelers: [] };
    const shown = draw({ segment: none, now: NOW.none }, { travellers: true });
    expect(await screen.findByText("Nobody is listed on this booking.")).toBeInTheDocument();
    shown.unmount();
    const hidden = draw({ segment: none, now: NOW.none });
    await screen.findByRole("article");
    expect(hidden.container.querySelector("[data-nobody]")).toBeNull();
  });
});

describe("what the card says without live data", () => {
  it("has no Updated line and no green on time, and names the window as a constant", async () => {
    expect(LIVE_STATUS_STARTS_DAYS).toBe(1);
    draw(CASES[7]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-updated]")).toBeNull();
    expect(card.querySelector("[data-on-time]")).toBeNull();
  });

  it("says the times are from the booking, without the window, once the flight is inside it or live status is off", async () => {
    const inside = draw({ now: at("2025-06-11T12:00") });
    expect(flat((await screen.findByRole("article")).querySelector("[data-quiet]"))).toBe("Thu Jun 12 · Times from your booking.");
    inside.unmount();
    draw({ now: NOW.none }, { liveOn: false });
    expect(flat((await screen.findByRole("article")).querySelector("[data-quiet]"))).toBe("Thu Jun 12 · Times from your booking.");
  });

  it("falls back to the booked times for a flight in the air or landed, with no Updated line", async () => {
    draw({ now: NOW.air });
    let card = await screen.findByRole("article");
    expect(card.querySelector("[data-top]")).toHaveTextContent("38 min left");
    expect(flat(card.querySelector("[data-big]"))).toBe("Lands 10:52 AM");
    expect(card.querySelector("[data-updated]")).toBeNull();
    expect(facts(card)[2]).toEqual(["Bag claim", "—Not known yet"]);
    card.remove();
    draw({ now: NOW.landed });
    card = (await screen.findAllByRole("article")).at(-1) as HTMLElement;
    expect(flat(card.querySelector("[data-big]"))).toBe("Landed 10:52 AM");
    expect(card.querySelector("[data-top]")).toBeNull();
  });
});

describe("the day and the city on the hero", () => {
  it("puts the day on a landed flight from an earlier day, in the quiet line", async () => {
    draw({ now: at("2025-06-14T09:00") });
    const card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-quiet]"))).toBe("Thu Jun 12 · Times from your booking.");
    expect(flat(card.querySelector("[data-big]"))).toBe("Landed 10:52 AM");
  });

  it("names the destination city in the sentence once it is known", async () => {
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-code='origin']")).toHaveTextContent("DEN");
    expect(card.querySelector("[data-code='destination']")).toHaveTextContent("GJT");
    await waitFor(() => expect(card.querySelector("[data-sentence]")).toHaveTextContent("Your flight to Grand Junction"));
  });

  it("says the code in the sentence when no city is known for the airport", async () => {
    vi.mocked(api).mockReset().mockImplementation(async () => { throw new Error("No such airport"); });
    draw(CASES[0]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-sentence]")).toHaveTextContent("Your flight to GJT");
  });
});

describe("a stored status that is too old to trust", () => {
  it("shows the booked times, not the old estimate, when it is over three hours old", async () => {
    const old = status(at("2025-06-12T11:00"), 300, { state: "delayed", dep_estimated: "2025-06-12T10:15", arr_estimated: "2025-06-12T11:27", delay_minutes: 35 });
    draw({ now: at("2025-06-12T11:00"), status: old });
    const card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-big]"))).toBe("Landed 10:52 AM");
    await waitFor(() => expect(card.querySelector("[data-sentence]")).toHaveTextContent("You are in Grand Junction"));
    expect(timesOf(card)).toEqual(["9:40 AM", "10:52 AM"]);
    expect(card.textContent).not.toContain("11:27");
    expect(within(card).getByText("Updated 5 h ago")).toBeInTheDocument();
  });

  it("does the same when the device is offline", async () => {
    draw({ now: NOW.delayed, status: CASES[2].status }, { online: false });
    const card = await screen.findByRole("article");
    expect(timesOf(card)).toEqual(["9:40 AM", "10:52 AM"]);
    expect(card.textContent).not.toMatch(/Originally|Delayed/);
    expect(facts(card).slice(0, 2)).toEqual([["Terminal", "B"], ["Gate", "B14"]]);
  });

  it("keeps the age of a cached gate on the quiet line, and says the times are from the booking only when no live fact is kept", async () => {
    const first = draw({ now: NOW.delayed, status: CASES[2].status }, { online: false });
    let card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-quiet]"))).toBe("Thu Jun 12 · Updated 4 minutes ago");
    first.unmount();
    draw({ now: NOW.delayed, status: mk(NOW.delayed, 4, { state: "delayed", dep_estimated: "2025-06-12T10:15", delay_minutes: 35 }) }, { online: false });
    card = await screen.findByRole("article");
    expect(flat(card.querySelector("[data-quiet]"))).toBe("Thu Jun 12 · Times from your booking.");
  });
});

describe("when live updates are paused", () => {
  it("says so in one quiet line, with or without a stored status, and says nothing otherwise", async () => {
    const until = new Date(Date.UTC(2025, 5, 13, 15, 30)).toISOString();
    const first = draw(CASES[0], { paused: { until, reason: "rate" } });
    let card = await screen.findByRole("article");
    expect(card.querySelector("[data-paused]")).toHaveAttribute("role", "status");
    expect(card.querySelector("[data-paused]")).toHaveTextContent(/^Live updates paused until .+ \(rate limit\)$/);
    first.unmount();
    draw(CASES[7], { paused: { until, reason: "limit" } });
    card = await screen.findByRole("article");
    expect(card.querySelector("[data-paused]")).toHaveTextContent(/\(monthly limit\)$/);
  });

  it("shows no line when nothing is paused", async () => {
    draw(CASES[0]);
    expect((await screen.findByRole("article")).querySelector("[data-paused]")).toBeNull();
  });
});

describe("the arc", () => {
  it("ends where the plane is, for any progress", async () => {
    for (const progress of [0.55, 1]) {
      const [x, y] = arcTravelled(progress).split(" ").slice(-2).map(Number);
      const point = arcPoint(progress);
      expect(x).toBeCloseTo(point.left, 1);
      expect(y * (46 / 40)).toBeCloseTo(point.top, 0);
    }
  });

  it("draws the tracker to the plane on the card while the flight is in the air", async () => {
    draw(CASES[3]);
    const card = await screen.findByRole("article");
    const tracker = card.querySelector<HTMLElement>("[data-tracker]")!;
    expect(tracker.dataset.progress).toBe(card.getAttribute("data-progress"));
    const progress = Number(card.getAttribute("data-progress"));
    expect(Number.parseFloat(card.querySelector<HTMLElement>("[data-tracker] [data-plane]")!.style.left)).toBeCloseTo(arcPoint(progress).left, 1);
    expect(tracker.querySelector("path[data-travelled]")).not.toBeNull();
  });

  it("draws the travelled part of the tracker solid blue, and no tracker at the origin or once landed", async () => {
    const first = draw(CASES[3]);
    let card = await screen.findByRole("article");
    expect(card.querySelector("[data-tracker] [data-travelled]")).toHaveClass("stroke-primary");
    expect(card.querySelector("[data-tracker] [data-plane]")).toHaveClass("text-primary");
    first.unmount();
    const second = draw(CASES[0]);
    card = await screen.findByRole("article");
    expect(card.getAttribute("data-progress")).toBe("0");
    expect(card.querySelector("[data-tracker]")).toBeNull();
    second.unmount();
    draw(CASES[4]);
    card = await screen.findByRole("article");
    expect(card.querySelector("[data-tracker]")).toBeNull();
  });

  it("measures how far along the flight is, and draws a tracker only in the air, never on a cancelled flight", async () => {
    const progress = async (c: Case) => { const { unmount } = draw(c); const card = await screen.findByRole("article"); const got = [card.getAttribute("data-progress"), card.querySelector("[data-tracker]") !== null]; unmount(); return got; };
    expect(await progress(CASES[0])).toEqual(["0", false]);
    const air = await progress(CASES[3]);
    expect(Number(air[0])).toBeGreaterThan(0.3);
    expect(air[1]).toBe(true);
    expect(await progress(CASES[4])).toEqual(["1", false]);
    expect(await progress(CASES[5])).toEqual([null, false]);
  });
});

describe("boarding", () => {
  it("starts BOARDING_MINUTES before departure, needs a gate and a live status, and ends at departure", async () => {
    expect(BOARDING_MINUTES).toBe(40);
    const gate = (now: number, extra: Partial<FlightStatus> = { dep_gate: "B14" }) => status(now, 1, extra);
    const state = async (now: number, st: FlightStatus | undefined) => { const { unmount } = draw({ now, status: st }); const got = (await screen.findByRole("article")).getAttribute("data-state"); unmount(); return got; };
    expect(await state(at("2025-06-12T09:00"), gate(at("2025-06-12T09:00")))).toBe("boarding");
    expect(await state(at("2025-06-12T08:59"), gate(at("2025-06-12T08:59")))).toBe("scheduled");
    expect(await state(at("2025-06-12T09:15"), gate(at("2025-06-12T09:15"), {}))).toBe("scheduled");
    expect(await state(at("2025-06-12T09:15"), undefined)).toBe("scheduled");
    expect(await state(at("2025-06-12T09:40"), gate(at("2025-06-12T09:40")))).toBe("in-the-air");
  });
});

describe("what a reader and a screen get", () => {
  it("labels the tracker once, and names the card by one phrase", async () => {
    draw(CASES[3]);
    const card = await screen.findByRole("article");
    expect(card.querySelector("[data-tracker]")).toHaveAttribute("aria-label", "Flight progress");
    expect(card.querySelector("[data-tracker] [data-plane]")).not.toBeNull();
    expect(card).toHaveAccessibleName("EA 214, Denver to Grand Junction, in the air, lands 10:52 am in 38 minutes");
  });

  it("puts the carrier and flight number as plain grey text, never a logo or a mark tile, and says the flight time between the airports", async () => {
    draw({ segment: { ...booked, logo: "/api/segments/3/logo" }, now: NOW.scheduled, status: CASES[0].status });
    const card = await screen.findByRole("article");
    expect(card.querySelector("img")).toBeNull();
    expect(card.querySelector("span.bg-avatar-1")).toBeNull();
    expect(card.querySelector("[data-carrier]")).toHaveClass("text-muted-foreground");
    expect(card.querySelector("[data-duration]")).toHaveTextContent(/^Flight time \d+h( \d+m)?$/);
  });

  it("works the flight time out from the two zones", async () => {
    draw({ segment: { ...booked, origin: "LAX", destination: "JFK", start_local: "2025-06-12T09:40", start_zone: "America/Los_Angeles", end_local: "2025-06-12T18:05", end_zone: "America/New_York" }, now: NOW.scheduled, status: CASES[0].status });
    expect(await screen.findByText("5h 25m")).toHaveAttribute("data-duration");
  });

  it("opens the booking’s detail from a last row named Confirmation, travellers and price, at least 44 px tall, above the link", async () => {
    const ondetail = vi.fn();
    draw(CASES[0], { href: "#trip/7/flight/3", ondetail });
    const row = await screen.findByRole("button", { name: "Details" });
    expect(row).toHaveClass("min-h-11", "z-10");
    row.click();
    expect(ondetail).toHaveBeenCalledWith(row);
  });

  it("expands the detail in place when it is given its state, naming the region it controls", async () => {
    const detail = createRawSnippet(() => ({ render: () => "<p>in place</p>" }));
    const view = draw(CASES[0], { ondetail: vi.fn(), detailOpen: false, detailId: "booking-detail-3", detail });
    const row = await screen.findByRole("button", { name: "Details" });
    expect(row).toHaveAttribute("aria-expanded", "false");
    expect(row).toHaveAttribute("aria-controls", "booking-detail-3");
    expect(document.getElementById("booking-detail-3")).toHaveAttribute("hidden");
    expect(screen.queryByText("in place")).toBeNull();
    view.unmount();
    draw(CASES[0], { ondetail: vi.fn(), detailOpen: true, detailId: "booking-detail-3", detail });
    const open = await screen.findByRole("button", { name: "Details" });
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(within(screen.getByRole("region", { name: "Booking detail" })).getByText("in place")).toBeInTheDocument();
  });

  it("leaves the detail row without aria-expanded when the page opens a sheet instead", async () => {
    draw(CASES[0], { ondetail: vi.fn() });
    const row = await screen.findByRole("button", { name: "Details" });
    expect(row).not.toHaveAttribute("aria-expanded");
    expect(screen.queryByRole("region", { name: "Booking detail" })).toBeNull();
  });

  it("has no detail row without a handler", async () => {
    draw(CASES[0]);
    await screen.findByRole("article");
    expect(screen.queryByRole("button", { name: "Details" })).toBeNull();
  });

  it("renders what the page puts under the facts", async () => {
    const footer = createRawSnippet(() => ({ render: () => "<p>under the facts</p>" }));
    draw(CASES[7], { footer });
    expect(within(await screen.findByRole("article")).getByText("under the facts")).toBeInTheDocument();
  });

  it("opens the live status view from a link over the card when it is given an address, named with the flight and its state", async () => {
    draw(CASES[3], { href: "#trip/7/flight/3" });
    const link = await screen.findByRole("link", { name: `${CASES[3].label}, open live status` });
    expect(link).toHaveAttribute("href", "#trip/7/flight/3");
  });

  it("keeps what the page puts under the facts above the link, so its buttons still work", async () => {
    const footer = createRawSnippet(() => ({ render: () => "<button type='button'>Edit</button>" }));
    draw(CASES[7], { href: "#trip/7/flight/3", footer });
    const edit = await screen.findByRole("button", { name: "Edit" });
    expect(edit.parentElement).toHaveClass("relative", "z-10");
  });

  it("has no link when it is not given an address", async () => {
    draw(CASES[3]);
    await screen.findByRole("article");
    expect(screen.queryByRole("link")).toBeNull();
  });
});
