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
const supplied: FlightAwareSettings = { ...on, key_from_environment: true };
const typesNoKey = () => expect([...document.querySelectorAll("input")].map((i) => i.type)).toEqual(["number"]);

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

  it("says the key is not set and which variable to set, and takes no key", async () => {
    serve(path, off);
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent(/^Not set$/);
    expect(screen.getByTestId("flightaware-key-help")).toHaveTextContent("To turn this on, set WAYPOINT_FLIGHTAWARE_KEY in Infisical or the server’s environment, then restart Waypoint.");
    typesNoKey();
    expect(screen.queryByRole("button", { name: "Delete saved key" })).toBeNull();
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("0 of 100 requests used this month");
  });

  it("shows a key the server supplies as set there, with nothing to type or delete and the limit still editable", async () => {
    serve(path, supplied, () => ({ ...supplied, limit: 250 }));
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent(/^Set on the server$/);
    expect(screen.getByTestId("flightaware-key-help")).toHaveTextContent("This key comes from the server’s environment. Change or remove it there, then restart Waypoint.");
    typesNoKey();
    expect(screen.queryByRole("button", { name: "Delete saved key" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Change the monthly limit first.");
    const box = screen.getByLabelText(/Monthly limit/);
    await userEvent.clear(box);
    await userEvent.type(box, "250");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { limit: 250 } }));
  });

  it("says a key saved earlier still works, which variable to move it to, and deletes it when asked", async () => {
    serve(path, on, () => off);
    render(FlightSourceForm, { source: "flightaware" });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent(/^Saved in Waypoint$/);
    expect(screen.getByTestId("flightaware-key-help")).toHaveTextContent(/older key, saved in Waypoint. It works until you move it: set WAYPOINT_FLIGHTAWARE_KEY in Infisical/);
    expect(screen.getByTestId("flightaware-usage")).toHaveTextContent("7 of 100 requests used this month");
    typesNoKey();
    await userEvent.click(screen.getByRole("button", { name: "Delete saved key" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("This turns FlightAware off until WAYPOINT_FLIGHTAWARE_KEY is set on the server. Waypoint can’t show or restore the key.");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.body.style.pointerEvents).not.toBe("none"));
    expect(api).not.toHaveBeenCalledWith(path, expect.objectContaining({ method: "POST" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete saved key" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Saved FlightAware key deleted"));
    expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { remove_saved_key: true } });
    expect(await screen.findByTestId("flightaware-key-state")).toHaveTextContent(/^Not set$/);
  });

  it("shows the server’s refusal of a limit", async () => {
    serve(path, off, () => new Error("The monthly limit must be between 1 and 100000"));
    render(FlightSourceForm, { source: "flightaware" });
    await userEvent.type(await screen.findByLabelText(/Monthly limit/), "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The monthly limit must be between 1 and 100000");
  });

  it("says where to correct a refused key", async () => {
    const paused = { until: "2026-12-07T15:30:00+00:00", reason: "key" } as const;
    for (const [state, text] of [[supplied, /didn’t accept this key.*Correct it on the server, then restart Waypoint/],
                                 [on, /didn’t accept this key.*Set the right one as WAYPOINT_FLIGHTAWARE_KEY on the server/]] as const) {
      serve(path, { ...state, paused });
      const { unmount } = render(FlightSourceForm, { source: "flightaware" });
      expect(await screen.findByTestId("flightaware-paused")).toHaveTextContent(text);
      unmount();
    }
  });
});

describe("Settings → AeroDataBox", () => {
  const path = "/api/aerodatabox-settings";
  const box: AeroDataBoxSettings = { has_key: true, key_from_environment: false, limit: 400, used: 12, month: "2026-12", paused: null };

  it("names its own variable, takes no key, and has no separate alerts key", async () => {
    serve(path, { ...box, has_key: false });
    const first = render(FlightSourceForm, { source: "aerodatabox" });
    expect(await screen.findByTestId("aerodatabox-key-help")).toHaveTextContent(/set WAYPOINT_AERODATABOX_KEY in Infisical/);
    typesNoKey();
    expect(screen.getByText(/also sends alerts for gate, delay and baggage changes/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/API\.Market/);
    first.unmount();
    serve(path, box, () => ({ ...box, has_key: false }));
    render(FlightSourceForm, { source: "aerodatabox" });
    await userEvent.click(await screen.findByRole("button", { name: "Delete saved key" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(path, { method: "POST", body: { remove_saved_key: true } }));
    expect(await screen.findByTestId("aerodatabox-key-state")).toHaveTextContent(/^Not set$/);
  });

  it("says why AeroDataBox is paused: a refused key, a rate limit, the monthly limit", async () => {
    const until = "2026-12-07T15:30:00+00:00";
    for (const [reason, text] of [["key", /AeroDataBox didn’t accept this key/], ["rate", /too many requests/], ["limit", /Monthly limit reached/]] as const) {
      serve(path, { ...box, paused: { until, reason } });
      const { unmount } = render(FlightSourceForm, { source: "aerodatabox" });
      expect(await screen.findByTestId("aerodatabox-paused")).toHaveTextContent(text);
      expect(screen.getByTestId("aerodatabox-usage")).not.toHaveTextContent("paused");
      unmount();
    }
  });
});
