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
const off: LoungeSettings = { ollama_ready: false, searxng_url: "", enabled: false, known, networks: [] };
const on: LoungeSettings = { ...off, ollama_ready: true, searxng_url: "http://searxng.local:8080", enabled: true };

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); });

type Body = { searxng_url?: string; networks?: string[] };
const serve = (current: LoungeSettings, post: (b: Body) => LoungeSettings | Error = (b = {}) => ({ ...current, ...(b.networks ? { networks: b.networks } : {}), ...(b.searxng_url !== undefined ? { searxng_url: b.searxng_url, enabled: !!b.searxng_url && current.ollama_ready } : {}) })) =>
  vi.mocked(api).mockImplementation(async (_p: string, opts?: { method?: string; body?: unknown }) => {
    if (opts?.method !== "POST") return current as never;
    const r = post(opts.body as Body);
    if (r instanceof Error) throw r;
    return r as never;
  });

describe("Settings → Airport lounges", () => {
  it("says exactly what is sent and that it needs an Ollama address first", async () => {
    serve(off);
    render(LoungesSection);
    expect(await screen.findByLabelText(/SearXNG address/)).toHaveValue("");
    expect(screen.getByText(/The only thing sent to your SearXNG is an airport’s three-letter code/)).toBeInTheDocument();
    expect(screen.getByText(/No key or paid service is needed/)).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Lounges also need an Ollama address and model");
    expect(screen.queryByRole("button", { name: "Remove address" })).toBeNull();
    expect(document.body.textContent).not.toContain("ollama.com");
  });

  it("saves an address, shows it back and clears the field", async () => {
    serve({ ...off, ollama_ready: true });
    render(LoungesSection);
    const field = await screen.findByLabelText(/SearXNG address/);
    expect(screen.getByRole("button", { name: "Save address" })).toBeDisabled();
    await userEvent.type(field, "  http://searxng.local:8080  ");
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Address saved"));
    expect(api).toHaveBeenCalledWith("/api/lounge-settings", { method: "POST", body: { searxng_url: "http://searxng.local:8080" } });
    expect(field).toHaveValue("");
    expect(screen.getByText(/Saved: http:\/\/searxng.local:8080/)).toBeInTheDocument();
    expect(screen.getByText("Lounges are on.")).toBeInTheDocument();
  });

  it("removes a saved address", async () => {
    serve(on);
    render(LoungesSection);
    await userEvent.click(await screen.findByRole("button", { name: "Remove address" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Address removed"));
    expect(api).toHaveBeenCalledWith("/api/lounge-settings", { method: "POST", body: { searxng_url: "" } });
  });

  it("shows a refused address", async () => {
    serve(off, () => new Error("The SearXNG address must be a web address"));
    render(LoungesSection);
    await userEvent.type(await screen.findByLabelText(/SearXNG address/), "x");
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("must be a web address");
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

  it("looks up lounges now when a SearXNG address and an Ollama address are saved, and says it started", async () => {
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

  it("keeps the lookup off and says why until an address is saved", async () => {
    serve({ ...off, ollama_ready: true });
    render(LoungesSection);
    expect(await screen.findByRole("button", { name: "Look up lounges now" })).toBeDisabled();
    expect(screen.getByText("Save a SearXNG address to look up lounges now.")).toBeInTheDocument();
  });

  it("says when the settings can’t be loaded and tries again", async () => {
    vi.mocked(api).mockRejectedValueOnce(new Error("down")).mockResolvedValue(off as never);
    render(LoungesSection);
    expect(await screen.findByRole("status")).toHaveTextContent("down");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText(/SearXNG address/)).toBeInTheDocument();
  });
});
