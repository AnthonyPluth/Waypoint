import { describe, expect, it } from "vitest";
import type { Lounge } from "./api-types";
import { accessText, detailsText, fixedNetworks, gatesText, networkLabel, otherNetworks } from "./lounges";

const lounge = (extra: Partial<Lounge> = {}): Lounge => ({
  name: "Admirals Club", terminal: "3", side: "airside", location: null, gates: ["A10", "A18"], networks: ["Admirals Club"], hours: "5:00 am to 9:30 pm",
  accessible: true, via: ["Admirals Club"], other_terminal: false, security_again: false, corrected: false, ...extra,
});

describe("lounge wording", () => {
  it("drops the other: prefix from a network", () => {
    expect(networkLabel("other: Plaza Premium")).toBe("Plaza Premium");
    expect(networkLabel("Priority Pass")).toBe("Priority Pass");
  });

  it("shows two gates as a range and more as a list", () => {
    expect(gatesText(["A10", "A18"])).toBe("A10–A18");
    expect(gatesText(["B7"])).toBe("B7");
    expect(gatesText(["B7", "B9", "B11"])).toBe("B7, B9, B11");
  });

  it("says how the household gets in, or that it can’t", () => {
    expect(accessText(lounge())).toBe("You can get in with Admirals Club");
    expect(accessText(lounge({ via: ["Priority Pass", "United Club"] }))).toBe("You can get in with Priority Pass or United Club");
    expect(accessText(lounge({ accessible: false, via: [], networks: ["United Club", "other: Qantas Club"] }))).toBe("Not on your networks: United Club, Qantas Club");
    expect(accessText(lounge({ accessible: false, via: [], networks: [] }))).toBe("How to get in isn’t stated");
  });

  it("says when a household correction leaves no network that gets you in, and tells fixed networks from the web’s own", () => {
    expect(accessText(lounge({ accessible: false, via: [], networks: [], corrected: true }))).toBe("No network gets you in");
    expect(accessText(lounge({ accessible: false, via: [], networks: ["other: Plaza Premium"], corrected: true }))).toBe("No network gets you in");
    expect(accessText(lounge({ accessible: false, via: [], networks: [], corrected: false }))).toBe("How to get in isn’t stated");
    expect(fixedNetworks(["Priority Pass", "other: Plaza Premium"])).toEqual(["Priority Pass"]);
    expect(otherNetworks(["Priority Pass", "other: Plaza Premium"])).toEqual(["Plaza Premium"]);
  });

  it("puts terminal, side, gates and hours on one line, and only what is known", () => {
    expect(detailsText(lounge())).toBe("Terminal 3 · After security · Gates A10–A18 · 5:00 am to 9:30 pm");
    expect(detailsText(lounge({ terminal: "International", side: "landside", gates: [], hours: null }))).toBe("International · Before security");
    expect(detailsText(lounge({ terminal: null, side: null, gates: [], hours: null }))).toBe("");
  });

});
