// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/svelte";
import { tick } from "svelte";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { app, route } from "$lib/app.svelte";
import type { AppState } from "$lib/types";
import SideNav from "./SideNav.svelte";
import TabBar from "./TabBar.svelte";
import TopBar from "./TopBar.svelte";

const demoUser = { name: "Demo Person", email: "demo@example.com", local: false } as unknown as AppState["user"];
const state = (extra: Partial<AppState> = {}): AppState =>
  ({ version: "1.0", database: "postgres", user: null, last_backup: null, review_count: 0, person_id: null, ai: false, show_costs: false, ...extra });

beforeEach(() => {
  route.page = "upcoming";
  app.state = state({ review_count: 3, user: demoUser });
});
afterEach(() => {
  cleanup();
  app.state = null;
});

describe("SideNav", () => {
  it("marks only the current page with aria-current", () => {
    route.page = "trips";
    render(SideNav);
    const nav = screen.getByRole("navigation", { name: "Main" });
    const current = within(nav).getAllByRole("link").filter((a) => a.getAttribute("aria-current") === "page");
    expect(current.map((a) => a.textContent?.trim())).toEqual(["Trips"]);
  });

  it("keeps Trips current while on a trip", () => {
    route.page = "trip";
    render(SideNav);
    expect(screen.getByRole("link", { name: "Trips" }).getAttribute("aria-current")).toBe("page");
  });

  it("announces the Review count", () => {
    render(SideNav);
    expect(screen.getByRole("link", { name: /Review.*3\s*waiting/ })).toBeTruthy();
  });

  it("puts the mark first and the signed-in person last, linking to Settings", () => {
    render(SideNav);
    const links = screen.getAllByRole("link");
    expect(links[0].textContent).toContain("Waypoint");
    const chip = screen.getByTestId("side-user");
    expect(links[links.length - 1]).toBe(chip);
    expect(chip.getAttribute("href")).toBe("#settings");
    expect(chip).toHaveAccessibleName("Signed in as Demo Person");
    expect(chip).not.toHaveAttribute("aria-label");
    expect(chip.textContent).toContain("Signed in");
    expect(chip.textContent).toContain("DP");
  });

  it("stretches its dark column to the full page height while its content stays in view as the page scrolls", () => {
    render(SideNav);
    const column = screen.getByRole("complementary");
    expect(column.className).not.toContain("h-dvh");
    expect(column.className).toContain("bg-sidebar");
    const pinned = column.firstElementChild as HTMLElement;
    expect(pinned.className).toContain("sticky");
    expect(pinned.className).toContain("top-0");
    expect(pinned.className).toContain("h-dvh");
    expect(pinned.contains(screen.getByRole("navigation", { name: "Main" }))).toBe(true);
  });

  it("has no person chip when nobody is signed in", () => {
    app.state = state();
    render(SideNav);
    expect(screen.queryByTestId("side-user")).toBeNull();
  });
});

describe("TopBar", () => {
  it("is hidden from lg up, where the side nav carries the mark", () => {
    render(TopBar);
    expect(screen.getByRole("banner").className).toContain("lg:hidden");
  });

  it("names the signed-in person's avatar link by who is signed in, from text it shows to screen readers", () => {
    app.state = state({ user: demoUser });
    render(TopBar);
    const avatar = screen.getByRole("link", { name: "Signed in as Demo Person" });
    expect(avatar).toHaveAttribute("href", "#settings");
    expect(avatar).not.toHaveAttribute("aria-label");
    expect(avatar).toHaveTextContent("DP");
  });
});

describe("TabBar", () => {
  it("marks only the current tab with aria-current", () => {
    route.page = "stats";
    render(TabBar);
    const current = screen.getAllByRole("link").filter((a) => a.getAttribute("aria-current") === "page");
    expect(current.map((a) => a.textContent?.trim())).toEqual(["Stats"]);
  });

  it("marks More current on a page inside it", () => {
    route.page = "people";
    render(TabBar);
    const more = screen.getByRole("button", { name: /More/ });
    expect(more.getAttribute("aria-current")).toBe("true");
    expect(more.textContent).toContain("current page: People");
  });

  it("announces the Review count", () => {
    render(TabBar);
    expect(screen.getByRole("link", { name: /Review.*3\s*waiting/ })).toBeTruthy();
  });

  it("sits flush along the bottom edge on an opaque background, clear of the home indicator", () => {
    render(TabBar);
    const cls = screen.getByRole("navigation", { name: "Main" }).className;
    expect(cls).toContain("inset-x-0");
    expect(cls).toContain("bottom-0");
    expect(cls).toContain("bg-background");
    expect(cls).toContain("env(safe-area-inset-bottom)");
    expect(cls).not.toContain("rounded");
  });

  it("opens More, closes it on Escape and returns focus to the button", async () => {
    render(TabBar);
    const more = screen.getByRole("button", { name: /More/ });
    await fireEvent.click(more);
    expect(more.getAttribute("aria-expanded")).toBe("true");
    const menu = screen.getByRole("group", { name: "More pages" });
    expect(within(menu).getAllByRole("link").map((a) => a.textContent?.trim())).toEqual(["People", "Settings"]);
    within(menu).getByRole("link", { name: "People" }).focus();
    await fireEvent.keyDown(window, { key: "Escape" });
    await tick();
    expect(screen.queryByRole("group", { name: "More pages" })).toBeNull();
    expect(more.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(more);
  });

  it("closes More when focus moves out of it, not when it moves inside", async () => {
    render(TabBar);
    await fireEvent.click(screen.getByRole("button", { name: /More/ }));
    const people = within(screen.getByRole("group", { name: "More pages" })).getByRole("link", { name: "People" });
    await fireEvent.focusOut(screen.getByRole("button", { name: /More/ }), { relatedTarget: people });
    expect(screen.queryByRole("group", { name: "More pages" })).not.toBeNull();
    await fireEvent.focusOut(people, { relatedTarget: screen.getByRole("link", { name: "Trips" }) });
    expect(screen.queryByRole("group", { name: "More pages" })).toBeNull();
  });

  it("closes More on an outside click", async () => {
    render(TabBar);
    await fireEvent.click(screen.getByRole("button", { name: /More/ }));
    await fireEvent.pointerDown(document.body);
    await tick();
    expect(screen.queryByRole("group", { name: "More pages" })).toBeNull();
  });
});
