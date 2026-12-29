// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { AeroDataBoxSettings, FlightAwareSettings } from "$lib/api-types";
import { toast } from "svelte-sonner";
import FlightSourceForm from "./FlightSourceForm.svelte";

const off: FlightAwareSettings = { has_key: false, key_from_environment: false, limit: 100, used: 0, month: "2026-12", paused: null };
const on: FlightAwareSettings = { has_key: true, key_from_environment: false, limit: 100, used: 7, month: "2026-12", paused: null };
const SECRET = "made-up-aeroapi-key-1234";

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); });

const serve = <T,>(path: string, current: T, post: (b: Record<string, unknown>) => T | Error = () => current) =>
  vi.mocked(api).mockImplementation(async (p: string, opts?: { method?: string; body?: unknown }) => {
    if (p !== path) return {} as never;
    if (opts?.method !== "POST") return current as never;
    const r = post(opts.body as Record<string, unknown>);
    if (r instanceof Error) throw r;
    return r as never;
  });

describe("Settings → FlightAware", () => {
  const path = "/api/flightaware-settings";

  it("says the key is not set, and offers no way to remove it", async () => {
    serve(path, off);
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Not set");
    expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull();
    expect(screen.queryByTestId("aerodatabox-alerts-state")).toBeNull();
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("0 of 100 requests used this month");
  });

  it("says a key is set without ever showing it, and shows this month’s usage", async () => {
    serve(path, on);
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Set");
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(screen.getByLabelText(/Replace the key/)).toHaveAttribute("type", "password");
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("7 of 100 requests used this month");
  });

  it("saves a key, sends nothing else, and clears the field", async () => {
    serve(path, off, () => on);
    render(FlightSourceForm, { source: "flightaware" });
    await userEvent.type(await screen.findByLabelText(/^Key/), SECRET);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("FlightAware settings saved"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { key: SECRET } });
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(document.body.textContent).not.toContain(SECRET);
  });

  it("saves a new monthly limit alone", async () => {
    serve(path, on, () => ({ ...on, limit: 250 }));
    render(FlightSourceForm, { source: "flightaware" });
    const box = await screen.findByLabelText(/Monthly limit/);
    await userEvent.clear(box);
    await userEvent.type(box, "250");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { limit: 250 } }));
  });

  it("says why FlightAware is paused", async () => {
    serve(path, { ...on, paused: { until: "2026-12-07T15:30:00+00:00", reason: "key" } });
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-paused")).toHaveTextContent(/FlightAware didn’t accept this key/);
  });

  it("removes the key", async () => {
    serve(path, on, () => off);
    render(FlightSourceForm, { source: "flightaware" });
    await userEvent.click(await screen.findByRole("button", { name: "Remove key" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("FlightAware key removed"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { key: "" } });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent("Not set");
  });

  it("shows a key the server supplies as set there, with nothing to type or remove and the limit still editable", async () => {
    const supplied = { ...on, key_from_environment: true };
    serve(path, supplied, () => ({ ...supplied, limit: 250 }));
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent(/^Set on the server$/);
    expect(screen.getByText("This key comes from the server’s environment. Change or remove it there, then restart Waypoint.")).toBeInTheDocument();
    expect(document.querySelector("input[type=password]")).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Change the monthly limit first.");
    const box = screen.getByLabelText(/Monthly limit/);
    await userEvent.clear(box);
    await userEvent.type(box, "250");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { limit: 250 } }));
  });

  it("says where to correct a refused key that the server supplies", async () => {
    serve(path, { ...on, key_from_environment: true, paused: { until: "2026-12-07T15:30:00+00:00", reason: "key" } });
    render(FlightSourceForm, { source: "flightaware" });
    const paused = await screen.findByTestId("flightaware-paused");
    expect(paused).toHaveTextContent(/FlightAware didn’t accept this key.*Correct it on the server, then restart Waypoint/);
    expect(paused).not.toHaveTextContent("save it again");
  });

  it("asks for something to save, and shows the server’s refusal without the key", async () => {
    serve(path, off, () => new Error("That doesn’t look like a FlightAware AeroAPI key"));
    render(FlightSourceForm, { source: "flightaware" });
    await userEvent.click(await screen.findByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a key or change the monthly limit first.");
    await userEvent.type(screen.getByLabelText(/^Key/), "bad key");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That doesn’t look like a FlightAware AeroAPI key");
  });
});

describe("Settings → AeroDataBox", () => {
  const path = "/api/aerodatabox-settings";
  const none: AeroDataBoxSettings = { has_key: false, key_from_environment: false, has_alerts_key: false, alerts_key_from_environment: false, limit: 400, used: 0, month: "2026-12", paused: null };
  const both: AeroDataBoxSettings = { has_key: true, key_from_environment: false, has_alerts_key: true, alerts_key_from_environment: false, limit: 400, used: 12, month: "2026-12", paused: null };
  const KEY = "made-up-rapidapi-key-5678";
  const MARKET = "made-up-market-key-9012";

  it("says neither key is set, with the default limit", async () => {
    serve(path, none);
    render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByTestId("aerodatabox-key-state")).toHaveTextContent("Not set");
    expect(screen.getByTestId("aerodatabox-alerts-state")).toHaveTextContent("Not set");
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
    expect(screen.getByTestId("aerodatabox-usage")).toHaveTextContent("0 of 400 requests used this month");
  });

  it("says both keys are set without ever showing either", async () => {
    serve(path, both);
    render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByTestId("aerodatabox-key-state")).toHaveTextContent("Set");
    expect(screen.getByTestId("aerodatabox-alerts-state")).toHaveTextContent("Set");
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(screen.getByLabelText(/Replace the key/)).toHaveAttribute("type", "password");
    expect(screen.getByLabelText(/Replace the alerts key/)).toHaveAttribute("type", "password");
    expect(screen.getByTestId("aerodatabox-usage")).toHaveTextContent("12 of 400 requests used this month");
  });

  it("saves both keys at once, sends nothing else and clears the fields", async () => {
    serve(path, none, () => both);
    render(FlightSourceForm, { source: "aerodatabox" });
    await userEvent.type(await screen.findByLabelText(/^Key/), KEY);
    await userEvent.type(screen.getByLabelText(/^Alerts key/), MARKET);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("AeroDataBox settings saved"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { key: KEY, alerts_key: MARKET } });
    expect(screen.getByLabelText(/Replace the key/)).toHaveValue("");
    expect(document.body.textContent).not.toContain(KEY);
    expect(document.body.textContent).not.toContain(MARKET);
  });

  it("removes each key on its own", async () => {
    serve(path, both, (b) => ("alerts_key" in b ? { ...both, has_alerts_key: false } : { ...both, has_key: false }));
    render(FlightSourceForm, { source: "aerodatabox" });
    await userEvent.click(await screen.findByRole("button", { name: "Remove alerts key" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Alerts key removed"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { alerts_key: "" } });
    expect(await screen.findByTestId("aerodatabox-alerts-state")).toHaveTextContent("Not set");
    expect(screen.getByTestId("aerodatabox-key-state")).toHaveTextContent("Set");
    await userEvent.click(screen.getByRole("button", { name: "Remove key" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("AeroDataBox key removed"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { key: "" } });
  });

  it("saves a new monthly limit alone", async () => {
    serve(path, both, () => ({ ...both, limit: 100 }));
    render(FlightSourceForm, { source: "aerodatabox" });
    const box = await screen.findByLabelText(/Monthly limit/);
    await userEvent.clear(box);
    await userEvent.type(box, "100");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { limit: 100 } }));
  });

  it("shows each key the server supplies on its own, and the other as before", async () => {
    serve(path, { ...both, key_from_environment: true });
    const first = render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByTestId("aerodatabox-key-state")).toHaveTextContent(/^Set on the server$/);
    expect(screen.getByTestId("aerodatabox-alerts-state")).toHaveTextContent(/^Set$/);
    expect(screen.queryByLabelText(/Replace the key/)).toBeNull();
    expect(screen.getByLabelText(/Replace the alerts key/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull();
    expect(screen.getByRole("button", { name: "Remove alerts key" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a key or change the monthly limit first.");
    first.unmount();

    serve(path, { ...both, alerts_key_from_environment: true });
    render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByTestId("aerodatabox-alerts-state")).toHaveTextContent(/^Set on the server$/);
    expect(screen.getByTestId("aerodatabox-key-state")).toHaveTextContent(/^Set$/);
    expect(screen.queryByLabelText(/alerts key/)).toBeNull();
    expect(screen.getByText(/Turns on pushes for gate, delay and baggage changes.*This key comes from the server’s environment/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove key" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove alerts key" })).toBeNull();
  });

  it("says why AeroDataBox is paused: a refused key, a rate limit, the monthly limit", async () => {
    const until = "2026-12-07T15:30:00+00:00";
    for (const [reason, text] of [["key", /AeroDataBox didn’t accept this key/], ["rate", /too many requests/], ["limit", /Monthly limit reached/]] as const) {
      serve(path, { ...both, paused: { until, reason } });
      const { unmount } = render(FlightSourceForm, { source: "aerodatabox" });
      expect(await screen.findByTestId("aerodatabox-paused")).toHaveTextContent(text);
      expect(screen.getByTestId("aerodatabox-usage")).not.toHaveTextContent("paused");
      unmount();
    }
  });
});
