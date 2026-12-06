// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { toast } from "svelte-sonner";
import { describe, expect, it, vi } from "vitest";
import DirectionsButton from "./DirectionsButton.svelte";

describe("DirectionsButton", () => {
  it("opens the map apps for the place in the link, and gives focus back on close", async () => {
    render(DirectionsButton, { url: "https://www.google.com/maps/search/?api=1&query=Terminal%201%2C%204300%20Glumack%20Drive%2C%20St.%20Paul%2C%20MN%2055111" });
    const button = screen.getByRole("button", { name: "Directions" });
    expect(button).toHaveAttribute("aria-haspopup", "dialog");
    await userEvent.click(button);
    expect(await screen.findByText("Terminal 1, 4300 Glumack Drive, St. Paul, MN 55111")).toBeTruthy();
    for (const name of ["Google Maps", "Uber", "Lyft"]) expect(screen.getByRole("link", { name })).toBeTruthy();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(button).toHaveFocus());
  });

  it("dismisses any toast so nothing covers the sheet's options", async () => {
    const dismiss = vi.spyOn(toast, "dismiss");
    render(DirectionsButton, { url: "https://www.google.com/maps/search/?api=1&query=Somewhere" });
    await userEvent.click(screen.getByRole("button", { name: "Directions" }));
    expect(dismiss).toHaveBeenCalled();
    dismiss.mockRestore();
  });

  it("stays a plain link when the link names no place", () => {
    render(DirectionsButton, { url: "https://maps.example/dir" });
    expect(screen.getByRole("link", { name: "Directions" })).toHaveAttribute("href", "https://maps.example/dir");
  });
});
