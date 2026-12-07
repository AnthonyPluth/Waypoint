// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { FlightAwareSettings } from "$lib/api-types";
import { toast } from "svelte-sonner";
import FlightAwareSection from "./FlightAwareSection.svelte";

const off: FlightAwareSettings = { has_key: false, limit: 100, used: 0, month: "2026-12", paused: null };
const on: FlightAwareSettings = { has_key: true, limit: 100, used: 7, month: "2026-12", paused: null };
const SECRET = "made-up-aeroapi-key-1234";

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); });

const serve = (current: FlightAwareSettings, post: (b: Record<string, unknown>) => FlightAwareSettings | Error = () => current) =>
  vi.mocked(api).mockImplementation(async (path: string, opts?: { method?: string; body?: unknown }) => {
    if (path !== "/api/flightaware-settings") return {} as never;
    if (opts?.method !== "POST") return current as never;
    const r = post(opts.body as Record<string, unknown>);
    if (r instanceof Error) throw r;
    return r as never;
  });

describe("Settings → FlightAware", () => {
  it("says the key is not set, and offers no way to remove it", async () => {
    serve(off);
    render(FlightAwareSection);
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Not set");
    expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull();
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("0 of 100 requests used this month");
  });

  it("says a key is set without ever showing it, and shows this month’s usage", async () => {
    serve(on);
    render(FlightAwareSection);
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Set");
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(screen.getByLabelText(/Replace the key/)).toHaveAttribute("type", "password");
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("7 of 100 requests used this month");
  });

  it("saves a key, sends nothing else, and clears the field", async () => {
    serve(off, () => on);
    render(FlightAwareSection);
    await userEvent.type(await screen.findByLabelText(/^Key/), SECRET);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("FlightAware settings saved"));
    expect(api).toHaveBeenCalledWith("/api/flightaware-settings", { method: "POST", body: { key: SECRET } });
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(document.body.textContent).not.toContain(SECRET);
  });

  it("saves a new monthly limit alone", async () => {
    serve(on, () => ({ ...on, limit: 250 }));
    render(FlightAwareSection);
    const box = await screen.findByLabelText(/Monthly limit/);
    await userEvent.clear(box);
    await userEvent.type(box, "250");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/flightaware-settings", { method: "POST", body: { limit: 250 } }));
  });

  it("says why FlightAware is paused: a refused key, a rate limit, the monthly limit", async () => {
    const until = "2026-12-07T15:30:00+00:00";
    for (const [reason, text] of [["key", /didn’t accept this key/], ["rate", /too many requests/], ["limit", /Monthly limit reached/]] as const) {
      serve({ ...on, paused: { until, reason } });
      const { unmount } = render(FlightAwareSection);
      expect(await screen.findByTestId("flightaware-paused")).toHaveTextContent(text);
      expect(screen.getByTestId("flightaware-usage")).not.toHaveTextContent("paused");
      unmount();
    }
  });

  it("removes the key", async () => {
    serve(on, () => off);
    render(FlightAwareSection);
    await userEvent.click(await screen.findByRole("button", { name: "Remove key" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("FlightAware key removed"));
    expect(api).toHaveBeenCalledWith("/api/flightaware-settings", { method: "POST", body: { key: "" } });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Not set");
  });

  it("asks for something to save, and shows the server’s refusal without the key", async () => {
    serve(off, () => new Error("That doesn’t look like a FlightAware AeroAPI key"));
    render(FlightAwareSection);
    await userEvent.click(await screen.findByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a key or change the monthly limit first.");
    await userEvent.type(screen.getByLabelText(/^Key/), "bad key");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That doesn’t look like a FlightAware AeroAPI key");
  });
});
