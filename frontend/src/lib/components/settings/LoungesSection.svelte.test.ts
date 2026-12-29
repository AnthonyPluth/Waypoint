// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { LoungeSettings } from "$lib/api-types";
import { toast } from "svelte-sonner";
import LoungesSection from "./LoungesSection.svelte";

const known = ["Amex Centurion", "Admirals Club", "Chase Sapphire Lounge", "Priority Pass", "Capital One Lounge", "Delta Sky Club", "United Club"];
const off: LoungeSettings = { enabled: false, missing: ["WAYPOINT_OLLAMA_URL", "WAYPOINT_OLLAMA_MODEL", "WAYPOINT_SEARXNG_URL"], invalid: [], known, networks: [] };
const on: LoungeSettings = { ...off, enabled: true, missing: [] };

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); });

type Body = { networks?: string[] };
const serve = (current: LoungeSettings, post: (b: Body) => LoungeSettings | Error = (b = {}) => ({ ...current, ...b })) =>
  vi.mocked(api).mockImplementation(async (_p: string, opts?: { method?: string; body?: unknown }) => {
    if (opts?.method !== "POST") return current as never;
    const r = post(opts.body as Body);
    if (r instanceof Error) throw r;
    return r as never;
  });

describe("Settings → Airport lounges", () => {
  it("holds only the heading, the status, the lookup and the networks", async () => {
    for (const [settings, text] of [[on, "On."], [{ ...off, missing: ["WAYPOINT_SEARXNG_URL"] }, "Off. Set WAYPOINT_SEARXNG_URL on the server."]] as [LoungeSettings, string][]) {
      serve(settings);
      const { unmount } = render(LoungesSection);
      await screen.findByRole("status");
      expect(screen.getByRole("region", { name: "Airport lounges" }).textContent?.replace(/\s+/g, " ").trim())
        .toBe(`Airport lounges ${text} Look up lounges now Lounge networks your household belongs to ${known.join("")}`);
      expect(screen.queryByRole("textbox")).toBeNull();
      unmount();
    }
  });

  it("says lounges are on, or which variables aren’t set, or what is wrong with one", async () => {
    for (const [settings, text] of [
      [on, "On."],
      [off, "Off. Set WAYPOINT_OLLAMA_URL, WAYPOINT_OLLAMA_MODEL and WAYPOINT_SEARXNG_URL on the server."],
      [{ ...off, missing: ["WAYPOINT_SEARXNG_URL"] }, "Off. Set WAYPOINT_SEARXNG_URL on the server."],
      [{ ...off, missing: [], invalid: [{ variable: "WAYPOINT_SEARXNG_URL", problem: "is too long" }] }, "Off. WAYPOINT_SEARXNG_URL is too long."],
      [{ ...off, missing: ["WAYPOINT_OLLAMA_MODEL", "WAYPOINT_SEARXNG_URL"], invalid: [{ variable: "WAYPOINT_OLLAMA_URL", problem: "isn’t a usable web address" }] },
        "Off. WAYPOINT_OLLAMA_URL isn’t a usable web address. WAYPOINT_OLLAMA_MODEL and WAYPOINT_SEARXNG_URL aren’t set."],
    ] as [LoungeSettings, string][]) {
      serve(settings);
      const { unmount } = render(LoungesSection);
      expect((await screen.findByRole("status")).textContent).toBe(text);
      unmount();
    }
  });

  it("lists the networks with the household’s ticked and saves a change at once", async () => {
    serve({ ...off, networks: ["Priority Pass"] });
    render(LoungesSection);
    const boxes = await screen.findAllByRole("checkbox");
    expect(boxes).toHaveLength(7);
    expect(screen.getByRole("checkbox", { name: "Priority Pass" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Amex Centurion" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "United Club" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/lounge-settings", { method: "POST", body: { networks: ["Priority Pass", "United Club"] } }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Priority Pass" }));
    await waitFor(() => expect(api).toHaveBeenLastCalledWith("/api/lounge-settings", { method: "POST", body: { networks: ["United Club"] } }));
  });

  it("looks up lounges now when lounges are on, and says it started", async () => {
    serve(on);
    render(LoungesSection);
    const button = await screen.findByRole("button", { name: "Look up lounges now" });
    expect(button).toBeEnabled();
    await userEvent.click(button);
    expect(await screen.findByText("Looking up lounges for upcoming flights…")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/lounges/refresh", { method: "POST" });
    expect(screen.getByRole("button", { name: "Look up lounges now" })).toBeEnabled();
  });

  it("settles on a final line a few seconds after the lookup started", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      serve(on);
      render(LoungesSection);
      await userEvent.click(await screen.findByRole("button", { name: "Look up lounges now" }));
      expect(await screen.findByText("Looking up lounges for upcoming flights…")).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(5100);
      expect(await screen.findByText("Started. Lounges will appear on each flight once read.")).toBeInTheDocument();
      expect(screen.queryByText("Looking up lounges for upcoming flights…")).toBeNull();
    } finally { vi.useRealTimers(); }
  });

  it("disables the lookup while it is sending", async () => {
    let finish: () => void = () => {};
    vi.mocked(api).mockImplementation(async (_p: string, opts?: { method?: string }) => {
      if (opts?.method !== "POST") return on as never;
      await new Promise<void>((resolve) => { finish = resolve; });
      return { started: true } as never;
    });
    render(LoungesSection);
    await userEvent.click(await screen.findByRole("button", { name: "Look up lounges now" }));
    expect(await screen.findByRole("button", { name: "Starting…" })).toBeDisabled();
    finish();
    expect(await screen.findByText("Looking up lounges for upcoming flights…")).toBeInTheDocument();
  });

  it("shows why a lookup was refused, such as one already running", async () => {
    serve(on);
    const current = vi.mocked(api).getMockImplementation()!;
    vi.mocked(api).mockImplementation(async (p: string, opts?: { method?: string; body?: unknown }) => {
      if (p === "/api/lounges/refresh") throw new Error("A lounge lookup is already running.");
      return current(p, opts as never);
    });
    render(LoungesSection);
    await userEvent.click(await screen.findByRole("button", { name: "Look up lounges now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A lounge lookup is already running.");
    expect(screen.queryByText("Looking up lounges for upcoming flights…")).toBeNull();
  });

  it("keeps the lookup off while lounges are off, and the networks can still be chosen", async () => {
    serve(off);
    render(LoungesSection);
    expect(await screen.findByRole("button", { name: "Look up lounges now" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "United Club" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Saved"));
    expect(api).toHaveBeenCalledWith("/api/lounge-settings", { method: "POST", body: { networks: ["United Club"] } });
    expect(screen.getByRole("checkbox", { name: "United Club" })).toBeChecked();
  });

  it("shows why a network couldn’t be saved", async () => {
    serve(on, () => new Error("Choose networks from the list"));
    render(LoungesSection);
    await userEvent.click(await screen.findByRole("checkbox", { name: "United Club" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose networks from the list");
  });

  it("says when the settings can’t be loaded and tries again", async () => {
    vi.mocked(api).mockRejectedValueOnce(new Error("down")).mockResolvedValue(off as never);
    render(LoungesSection);
    expect(await screen.findByRole("status")).toHaveTextContent("down");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/^Off\. Set/)).toBeInTheDocument();
  });
});
