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

const off: FlightAwareSettings = { has_key: false, limit: 100, used: 0, month: "2026-12", paused: null };
const on: FlightAwareSettings = { ...off, has_key: true, used: 7 };
const box: AeroDataBoxSettings = { has_key: true, limit: 400, used: 12, month: "2026-12", paused: null };
const until = "2026-12-07T15:30:00+00:00";
const SOURCES = [
  { source: "flightaware", name: "FlightAware", path: "/api/flightaware-settings", variable: "WAYPOINT_FLIGHTAWARE_KEY", settings: on },
  { source: "aerodatabox", name: "AeroDataBox", path: "/api/aerodatabox-settings", variable: "WAYPOINT_AERODATABOX_KEY", settings: box },
] as const;

const noKeyRow = () => {
  expect(document.body.textContent).not.toMatch(/AeroAPI key|RapidAPI key|Set on the server|Saved in Waypoint|Not set|older key/);
  expect([...document.querySelectorAll("input")].map((i) => i.type)).toEqual(["number"]);
  expect(screen.getAllByRole("button").map((b) => b.textContent.trim())).toEqual(["Save"]);
};

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); });

const serve = <T,>(path: string, current: T, post: (b: Record<string, unknown>) => T | Error = () => current) =>
  vi.mocked(api).mockImplementation(async (p: string, opts?: { method?: string; body?: unknown }) => {
    if (p !== path) return {} as never;
    if (opts?.method !== "POST") return current as never;
    const r = post(opts.body as Record<string, unknown>);
    if (r instanceof Error) throw r;
    return r as never;
  });

describe.each(SOURCES)("Settings → $name", ({ source, name, path, variable, settings }) => {
  it("with a key says nothing about it: the intro, what is sent, the limit and the usage are all there is", async () => {
    serve(path, settings);
    render(FlightSourceForm, { source });
    expect(await screen.findByTestId(`${source}-usage`)).toHaveTextContent(`${settings.used} of ${settings.limit} requests used this month`);
    noKeyRow();
    expect(screen.queryByTestId(`${source}-off`)).toBeNull();
    expect(screen.queryByTestId(`${source}-paused`)).toBeNull();
    expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    expect(screen.getByText("What is sent, and what it costs")).toBeInTheDocument();
    expect(screen.getByLabelText(/Monthly limit/)).toHaveValue(settings.limit);
  });

  it("with no key says it is off and which variable turns it on", async () => {
    serve(path, { ...settings, has_key: false });
    render(FlightSourceForm, { source });
    expect(await screen.findByTestId(`${source}-off`)).toHaveTextContent(`${name} is off. To turn it on, set ${variable} in Infisical or the server’s environment, then restart Waypoint.`);
    noKeyRow();
  });

  it("says why it is paused, and for a refused key which variable to correct", async () => {
    for (const [reason, text] of [["key", new RegExp(`${name} didn’t accept the key, so it isn’t asked until .*\\. Set the right one as ${variable} on the server, then restart Waypoint to try now\\.$`)],
                                  ["rate", /too many requests/], ["limit", /Monthly limit reached/]] as const) {
      serve(path, { ...settings, paused: { until, reason } });
      const { unmount } = render(FlightSourceForm, { source });
      expect(await screen.findByTestId(`${source}-paused`)).toHaveTextContent(text);
      noKeyRow();
      unmount();
    }
  });

  it("saves a changed monthly limit and nothing else", async () => {
    serve(path, settings, () => ({ ...settings, limit: 250 }));
    render(FlightSourceForm, { source });
    const limit = await screen.findByLabelText(/Monthly limit/);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Change the monthly limit first.");
    await userEvent.clear(limit);
    await userEvent.type(limit, "250");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(`${name} settings saved`));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { limit: 250 } });
    expect(screen.getByTestId(`${source}-usage`)).toHaveTextContent(`${settings.used} of 250 requests`);
  });

  it("shows the server’s refusal of a limit", async () => {
    serve(path, settings, () => new Error("The monthly limit must be between 1 and 100000"));
    render(FlightSourceForm, { source });
    await userEvent.type(await screen.findByLabelText(/Monthly limit/), "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The monthly limit must be between 1 and 100000");
  });
});

describe("Settings → AeroDataBox", () => {
  it("says it also sends alerts, and has no separate alerts key", async () => {
    serve("/api/aerodatabox-settings", box);
    render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByText(/also sends alerts for gate, delay and baggage changes/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/API\.Market/);
  });
});
