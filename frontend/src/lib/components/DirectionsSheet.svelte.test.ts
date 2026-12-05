// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import DirectionsSheet from "./DirectionsSheet.svelte";

describe("DirectionsSheet", () => {
  it("offers a way to get directions to the address", async () => {
    render(DirectionsSheet, { address: "1 Main St, Austin, TX 78701", open: true });
    expect(await screen.findByRole("dialog", { name: "Get directions" })).toBeTruthy();
    for (const name of ["Google Maps", "Uber", "Lyft"]) expect(screen.getByRole("link", { name })).toBeTruthy();
  });

  it("stays closed until asked", () => {
    render(DirectionsSheet, { address: "1 Main St, Austin, TX 78701" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
