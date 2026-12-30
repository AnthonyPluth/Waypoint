// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));

import { api } from "$lib/api";
import type { AiSettings } from "$lib/api-types";
import AiSection from "./AiSection.svelte";

const URL_PROBLEM = { variable: "WAYPOINT_OLLAMA_URL", problem: "isn’t a usable web address" };
const MODEL_PROBLEM = { variable: "WAYPOINT_OLLAMA_MODEL", problem: "isn’t a usable model name" };
const on: AiSettings = { model: "llama3.1", missing: [], invalid: [] };
const off: AiSettings = { model: null, missing: ["WAYPOINT_OLLAMA_URL", "WAYPOINT_OLLAMA_MODEL"], invalid: [] };

beforeEach(() => { vi.mocked(api).mockReset(); });

const status = async (settings: AiSettings) => {
  vi.mocked(api).mockResolvedValue(settings as never);
  const { unmount } = render(AiSection);
  const text = (await screen.findByRole("status")).textContent;
  unmount();
  return text;
};

describe("Settings → AI", () => {
  it("says the AI is on, with the model’s name, and has nothing to fill in or save", async () => {
    vi.mocked(api).mockResolvedValue(on as never);
    render(AiSection);
    expect((await screen.findByRole("status")).textContent).toBe("On, using llama3.1.");
    expect(api).toHaveBeenCalledWith("/api/ai");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("says the AI is off and names only the variables that aren’t set", async () => {
    expect(await status(off)).toBe("Off. Set WAYPOINT_OLLAMA_URL and WAYPOINT_OLLAMA_MODEL on the server.");
    expect(await status({ ...off, missing: ["WAYPOINT_OLLAMA_MODEL"] })).toBe("Off. Set WAYPOINT_OLLAMA_MODEL on the server.");
  });

  it("says which variable is wrong and what is wrong with it", async () => {
    expect(await status({ model: null, missing: [], invalid: [URL_PROBLEM] })).toBe("Off. WAYPOINT_OLLAMA_URL isn’t a usable web address.");
    expect(await status({ model: null, missing: ["WAYPOINT_OLLAMA_MODEL"], invalid: [URL_PROBLEM] }))
      .toBe("Off. WAYPOINT_OLLAMA_URL isn’t a usable web address. WAYPOINT_OLLAMA_MODEL isn’t set.");
    expect(await status({ model: null, missing: [], invalid: [URL_PROBLEM, MODEL_PROBLEM] }))
      .toBe("Off. WAYPOINT_OLLAMA_URL isn’t a usable web address. WAYPOINT_OLLAMA_MODEL isn’t a usable model name.");
  });

  it("holds only the heading and the status", async () => {
    vi.mocked(api).mockResolvedValue(on as never);
    render(AiSection);
    await screen.findByRole("status");
    expect(screen.getByRole("region", { name: "AI" }).textContent?.replace(/\s+/g, " ").trim()).toBe("AI On, using llama3.1.");
  });

  it("says when it can’t load, with Try again", async () => {
    vi.mocked(api).mockRejectedValueOnce(new Error("Offline."));
    render(AiSection);
    expect(await screen.findByText("Offline.")).toBeInTheDocument();
    vi.mocked(api).mockResolvedValue(on as never);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/^On, using/)).toBeInTheDocument();
    expect(screen.queryByText("Offline.")).toBeNull();
  });
});
