// @vitest-environment jsdom
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { protectDemo } from "./readonly";

const settle = () => new Promise<void>((resolve) => setTimeout(resolve));
async function show(hash: string): Promise<(name: string) => HTMLButtonElement> {
  history.replaceState(null, "", `/${hash}`);
  document.body.innerHTML = `
    <nav aria-label="Settings sections"><button aria-expanded="false" aria-controls="settings-sections">Settings section: Connected assistants</button></nav>
    <main><button>Sign out</button><button>Look up lounges now</button><button>Show all 10</button></main>
    <nav aria-label="Main"><button aria-expanded="false" aria-controls="more-menu">More</button></nav>`;
  await settle();
  return (name) => [...document.querySelectorAll("button")].find((b) => b.textContent === name)!;
}

beforeAll(() => protectDemo());
afterEach(() => { document.body.innerHTML = ""; history.replaceState(null, "", "/"); });

describe("the read-only demo's Settings", () => {
  it.each(["#settings", "#settings/account", "#settings/assistants"])("switches off everything that acts on %s and leaves what only shows", async (hash) => {
    const button = await show(hash);
    expect(button("Sign out").disabled).toBe(true);
    expect(button("Look up lounges now").disabled).toBe(true);
    expect(button("Show all 10").disabled).toBe(false);
  });

  it.each(["#settings", "#settings/assistants"])("keeps the section list and More working on %s", async (hash) => {
    const button = await show(hash);
    expect(button("Settings section: Connected assistants").disabled).toBe(false);
    expect(button("More").disabled).toBe(false);
  });
});
