// @vitest-environment jsdom
import { render, screen } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));

import { api } from "$lib/api";
import type { AiSettings } from "$lib/api-types";
import AiSection from "./AiSection.svelte";

const URL_RULE = "must be a web address, such as http://ollama.local:11434, with no sign-in in it";
const MODEL_RULE = "must be a model’s name, such as llama3.1, with no spaces or quotes";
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
    expect((await screen.findByRole("status")).textContent).toBe("AI is on, with the model llama3.1.");
    expect(api).toHaveBeenCalledWith("/api/ai");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("says the AI is off and names only the variables that aren’t set", async () => {
    expect(await status(off)).toBe("AI is off. To turn it on, set WAYPOINT_OLLAMA_URL and WAYPOINT_OLLAMA_MODEL in Infisical or the server’s environment, then restart Waypoint.");
    expect(await status({ ...off, missing: ["WAYPOINT_OLLAMA_MODEL"] })).toBe("AI is off. To turn it on, set WAYPOINT_OLLAMA_MODEL in Infisical or the server’s environment, then restart Waypoint.");
  });

  it("says which variable is wrong and what is wrong with it", async () => {
    expect(await status({ model: null, missing: [], invalid: [{ variable: "WAYPOINT_OLLAMA_URL", problem: URL_RULE }] }))
      .toBe(`AI is off: WAYPOINT_OLLAMA_URL ${URL_RULE}. Correct it in Infisical or the server’s environment, then restart Waypoint.`);
    expect(await status({ model: null, missing: ["WAYPOINT_OLLAMA_MODEL"], invalid: [{ variable: "WAYPOINT_OLLAMA_URL", problem: URL_RULE }] }))
      .toBe(`AI is off: WAYPOINT_OLLAMA_URL ${URL_RULE}. WAYPOINT_OLLAMA_MODEL isn’t set. Correct them in Infisical or the server’s environment, then restart Waypoint.`);
    expect(await status({ model: null, missing: [], invalid: [{ variable: "WAYPOINT_OLLAMA_URL", problem: URL_RULE }, { variable: "WAYPOINT_OLLAMA_MODEL", problem: MODEL_RULE }] }))
      .toBe(`AI is off: WAYPOINT_OLLAMA_URL ${URL_RULE}; WAYPOINT_OLLAMA_MODEL ${MODEL_RULE}. Correct them in Infisical or the server’s environment, then restart Waypoint.`);
  });

  it("says plainly when email text is sent, and where, whether it is on or off", async () => {
    for (const settings of [on, off]) {
      vi.mocked(api).mockResolvedValue(settings as never);
      const { unmount } = render(AiSection);
      await screen.findByRole("status");
      expect(screen.getByText(/AI is used exactly when an Ollama address and a model are set on Waypoint’s server; with either missing, no email text is sent/)).toBeInTheDocument();
      expect(screen.getByText(/It goes to your own server and nowhere else/)).toBeInTheDocument();
      unmount();
    }
  });

  it("says when it can’t load, with Try again", async () => {
    vi.mocked(api).mockRejectedValueOnce(new Error("Offline."));
    render(AiSection);
    expect(await screen.findByText("Offline.")).toBeInTheDocument();
    vi.mocked(api).mockResolvedValue(on as never);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/AI is on/)).toBeInTheDocument();
    expect(screen.queryByText("Offline.")).toBeNull();
  });
});
