// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { api } from "$lib/api";
import type { Reminders } from "$lib/api-types";
import { app, route } from "$lib/app.svelte";
import { PHONE_HANDLER, type PhoneReminders } from "$lib/offline-shell";
import { toast } from "svelte-sonner";
import Settings from "../../../pages/Settings.svelte";
import { state } from "../../../test/fixtures";
import PhoneRemindersSection from "./PhoneRemindersSection.svelte";

const user = userEvent.setup();
const OFF = "Notifications are off for Waypoint";
const NOT_SET = "The iPhone couldn’t set all your reminders.";
let saved: Pick<Reminders, "check_in" | "day_of">;
let permission: PhoneReminders["permission"];
let isSet: boolean;
let saving: () => void;
const post = vi.fn();

const checkIn = () => screen.findByRole("checkbox", { name: /Check-in opens/ });
const dayOf = () => screen.getByRole("checkbox", { name: /Day-of summary/ });
const asked = () => post.mock.calls.map(([message]) => { expect(message).toMatchObject({ type: "reminders" }); return (message as { ask: string }).ask; });
const bodies = () => vi.mocked(api).mock.calls.filter(([, options]) => options?.method === "POST").map(([, options]) => options!.body);
const comesBack = () => document.dispatchEvent(new Event("visibilitychange"));
const withApp = (postMessage: unknown) => vi.stubGlobal("webkit", { messageHandlers: { [PHONE_HANDLER]: { postMessage } } });

beforeEach(() => {
  saved = { check_in: false, day_of: false };
  permission = "unasked";
  isSet = true;
  saving = () => {};
  vi.mocked(toast.error).mockReset();
  vi.mocked(api).mockReset();
  vi.mocked(api).mockImplementation(async (path: string, options?: { method?: string; body?: unknown }) => {
    if (path !== "/api/reminders") return {} as never;
    if (options?.method === "POST") { saving(); saved = { ...(options.body as typeof saved) }; }
    return { public_key: "", devices: [], ntfy: null, feed: false, review: true, lounge: true, ...saved } as never;
  });
  post.mockReset();
  post.mockImplementation(async ({ ask }: { ask: string }) => {
    if (ask === "allow" && permission === "unasked") permission = "allowed";
    return { version: 1, permission, set: isSet };
  });
  withApp(post);
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("reminders on the iPhone alone", () => {
  it("has two switches, both off until the person chooses, and asks iOS for nothing", async () => {
    render(PhoneRemindersSection);
    expect(await checkIn()).not.toBeChecked();
    expect(dayOf()).not.toBeChecked();
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
    expect(screen.getByText("24 hours before each flight.")).toBeInTheDocument();
    expect(screen.getByText("Today’s bookings at 7:00, wherever you are.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(asked()).toEqual(["state"]);
  });

  it("asks iOS when the first is turned on, saves the choice and looks whether it is set", async () => {
    render(PhoneRemindersSection);
    await user.click(await checkIn());
    await waitFor(() => expect(dayOf()).toBeEnabled());
    expect(await checkIn()).toBeChecked();
    expect(dayOf()).not.toBeChecked();
    expect(asked()).toEqual(["state", "allow"]);
    expect(bodies()).toEqual([{ check_in: true, day_of: false }]);

    await user.click(dayOf());
    await waitFor(() => expect(bodies()).toHaveLength(2));
    await user.click(await checkIn());
    await waitFor(() => expect(bodies()).toHaveLength(3));
    expect(bodies().slice(1)).toEqual([{ check_in: true, day_of: true }, { check_in: false, day_of: true }]);
    await waitFor(async () => expect(await checkIn()).not.toBeChecked());
    expect(dayOf()).toBeChecked();
    expect(asked()).toEqual(["state", "allow", "state", "state"]);
  });

  it("stays off and says why when iOS is told no, and leaves the saved choice as it was", async () => {
    saved = { check_in: true, day_of: true };
    post.mockImplementation(async ({ ask }: { ask: string }) => {
      if (ask === "allow") permission = "denied";
      return { version: 1, permission, set: true };
    });
    render(PhoneRemindersSection);
    await user.click(await checkIn());
    expect(await screen.findByText(OFF)).toBeInTheDocument();
    expect(screen.getByText("No reminders come until you allow them in the iPhone’s Settings.")).toBeInTheDocument();
    for (const box of [await checkIn(), dayOf()]) { expect(box).not.toBeChecked(); expect(box).toBeDisabled(); }
    await waitFor(() => expect(saved).toEqual({ check_in: true, day_of: true }));
    await user.click(await screen.findByRole("button", { name: "Open Settings" }));
    expect(asked()).toEqual(["state", "allow", "settings"]);
  });

  it("shows nothing as on once the permission is taken away, and what was chosen when it is back", async () => {
    saved = { check_in: true, day_of: false };
    permission = "allowed";
    render(PhoneRemindersSection);
    expect(await checkIn()).toBeChecked();
    permission = "denied";
    comesBack();
    expect(await screen.findByText(OFF)).toBeInTheDocument();
    expect(await checkIn()).not.toBeChecked();
    expect(await checkIn()).toBeDisabled();
    permission = "allowed";
    comesBack();
    await waitFor(() => expect(screen.queryByText(OFF)).toBeNull());
    expect(await checkIn()).toBeChecked();
    expect(dayOf()).not.toBeChecked();
    expect(bodies()).toEqual([]);
  });

  it("turns on only what the person turns on, whatever was chosen before iOS was asked", async () => {
    saved = { check_in: true, day_of: true };
    let whenAsked: typeof saved | undefined;
    post.mockImplementation(async ({ ask }: { ask: string }) => {
      if (ask === "allow") { whenAsked = { ...saved }; permission = "allowed"; }
      return { version: 1, permission, set: true };
    });
    render(PhoneRemindersSection);
    expect(await checkIn()).not.toBeChecked();
    expect(dayOf()).not.toBeChecked();
    await user.click(dayOf());
    await waitFor(() => expect(whenAsked).toEqual({ check_in: false, day_of: true }));
    await waitFor(() => expect(bodies()).toEqual([{ check_in: false, day_of: true }]));
    await waitFor(() => expect(dayOf()).toBeChecked());
    expect(await checkIn()).not.toBeChecked();
  });

  it("puts the switch back when the choice couldn’t be saved", async () => {
    permission = "allowed";
    saving = () => { throw new Error("Couldn’t save that"); };
    render(PhoneRemindersSection);
    await user.click(await checkIn());
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn’t save that"));
    await waitFor(async () => expect(await checkIn()).not.toBeChecked());
  });

  it("doesn’t ask iOS when the choice couldn’t be saved", async () => {
    saving = () => { throw new Error("Couldn’t save that"); };
    render(PhoneRemindersSection);
    await user.click(await checkIn());
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn’t save that"));
    await waitFor(async () => expect(await checkIn()).not.toBeChecked());
    expect(asked()).toEqual(["state"]);
  });

  it("says when the iPhone couldn’t set them, and tries again", async () => {
    permission = "allowed";
    isSet = false;
    render(PhoneRemindersSection);
    await checkIn();
    expect(screen.queryByText(NOT_SET)).toBeNull();
    await user.click(await checkIn());
    expect(await screen.findByText(NOT_SET)).toBeInTheDocument();
    isSet = true;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText(NOT_SET)).toBeNull());
    expect(await checkIn()).toBeChecked();
  });

  it("keeps no old switches on screen when it can’t be read", async () => {
    permission = "allowed";
    render(PhoneRemindersSection);
    await checkIn();
    post.mockRejectedValueOnce(new Error("Reminders can’t be set here."));
    comesBack();
    expect(await screen.findByText("Reminders can’t be set here.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await checkIn()).toBeInTheDocument();
  });

  it.each([["in the hidden test", vi.fn(async () => ({ version: 1, permission: null }))], ["without the app", undefined]])("offers no switch %s", async (_, postMessage) => {
    withApp(postMessage);
    render(PhoneRemindersSection);
    expect(await screen.findByText("Reminders can’t be set here.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("Settings → Offline & notifications", () => {
  beforeEach(() => { app.state = state(); route.sub = "offline"; });
  afterEach(() => { app.state = null; route.sub = ""; });

  it("has on the phone only what works there", async () => {
    app.state = state({ on_phone: true });
    render(Settings);
    expect(await checkIn()).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Reminders" })).toBeInTheDocument();
    expect(screen.getByText("Saved trips and travel reminders.")).toBeInTheDocument();
    for (const other of [/Register/, /ntfy/i, /calendar/i, /Lounge alerts/, /Booking emails to review/]) expect(screen.queryByText(other)).toBeNull();
  });

  it("is unchanged in a browser and with a server", async () => {
    render(Settings);
    expect(await checkIn()).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Reminders and calendar" })).toBeInTheDocument();
    expect(screen.getByText("Saved trips, travel reminders and your calendar subscription.")).toBeInTheDocument();
    expect(screen.getByText("Lounge alerts")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
});
