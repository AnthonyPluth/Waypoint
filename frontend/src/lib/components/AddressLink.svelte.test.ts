// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AddressLink from "./AddressLink.svelte";

const toasts = vi.hoisted(() => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));
vi.mock("svelte-sonner", () => toasts);

beforeEach(() => { toasts.toast.mockClear(); toasts.toast.success.mockClear(); });

describe("AddressLink", () => {
  it("copies the full address, says Copied, and opens no directions", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(AddressLink, { address: "1 Main St, Austin, TX 78701", text: "Austin, TX" });
    await userEvent.click(screen.getByRole("button", { name: "Copy address 1 Main St, Austin, TX 78701" }));
    expect(writeText).toHaveBeenCalledWith("1 Main St, Austin, TX 78701");
    expect(toasts.toast.success).toHaveBeenCalledWith("Copied");
    expect(screen.queryByRole("link", { name: "Google Maps" })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says so, without a Copied, when the copy fails", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) }, configurable: true });
    render(AddressLink, { address: "1 Main St, Austin, TX 78701" });
    await userEvent.click(screen.getByRole("button", { name: /copy address/i }));
    expect(toasts.toast.success).not.toHaveBeenCalled();
    expect(toasts.toast).toHaveBeenCalledWith(expect.stringContaining("Couldn’t copy"));
  });
});
