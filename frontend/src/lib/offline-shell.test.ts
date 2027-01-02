// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./contract", () => ({ apiCall: vi.fn() }));
vi.mock("./api", () => ({ api: vi.fn(), onDenied: vi.fn() }));

import { apiCall } from "./contract";
import { onDenied } from "./api";
import { clearSaved } from "./offline";
import { clearOnDenied, offline, offlineWorking, refreshOffline, removeOffline, switchSaving, syncSavedTrip, turnOnOffline, askAboutOffline } from "./offline.svelte";
import { endShellSession, inOldShell, inShell, phoneBridge, phonePendingShare, phoneReminders, savePhoneBackup, shellBridge, shellBrightness, shellLoad, shellStatus } from "./offline-shell";
import { installPhone, installShell, type FakeShell } from "../test/fake-shell";
import { segment, trip } from "../test/fixtures";

const copy = (id: number, name: string, savedAt: number) => ({ savedAt, messages: [], trip: { ...trip([segment({ start_local: "2026-11-22T10:00", end_local: "2026-11-22T18:00" })]), id, name } });
const SAVED_AT = Date.UTC(2026, 10, 20, 7, 0);
const reset = () => Object.assign(offline, { syncing: false, oldApp: false, checked: false, setUp: false, hasCopy: false, savedAt: null, off: false, damaged: false, supported: true, reason: "", declined: false, failed: false, trips: [] });

beforeEach(() => { reset(); vi.mocked(apiCall).mockReset(); vi.mocked(onDenied).mockReset(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("the shell marker", () => {
  it("is the native offline handler on window.webkit, and nothing else", () => {
    expect(inShell()).toBe(false);
    vi.stubGlobal("webkit", { messageHandlers: { waypointUnauthorized: { postMessage: vi.fn() } } });
    expect(inShell()).toBe(false);
    vi.stubGlobal("webkit", { messageHandlers: { waypointOffline: {} } });
    expect(inShell()).toBe(false);
    expect(shellBridge({})).toBeNull();
    installShell();
    expect(inShell()).toBe(true);
  });
});

describe("a shared email the app holds", () => {
  it("is read field by field, with nothing else taken along", async () => {
    const phone = installPhone();
    expect(await phonePendingShare()).toBeNull();
    phone.reply = { version: 1, share: { kind: "file", id: "made-up-share", name: "Shared.eml", file: "QQ==", text: null, more: "no" } };
    expect(await phonePendingShare()).toEqual({ kind: "file", id: "made-up-share", name: "Shared.eml", file: "QQ==" });
    expect(phone.posts).toEqual([{ type: "pendingShare" }, { type: "pendingShare" }]);
  });

  it("comes only from the app that has no server, which is no offline shell, and never from the other one", async () => {
    installPhone();
    expect([phoneBridge() !== null, inShell(), inOldShell()]).toEqual([true, false, false]);
    const shell = installShell();
    expect(phoneBridge()).toBeNull();
    await expect(phonePendingShare()).rejects.toThrow("The app sent an unreadable shared email.");
    expect(shell.posts).toEqual([]);
  });

  it.each([null, "text", { version: 2, share: null }, { version: 1 }, { version: 1, share: { kind: "photo" } }, { version: 1, share: { kind: "text", text: 4 } }])("is refused when the reply is %j", async (reply) => {
    installPhone().reply = reply;
    await expect(phonePendingShare()).rejects.toThrow("The app sent an unreadable shared email.");
  });
});

describe("a backup the app saves", () => {
  const PASSWORD = "a made-up password";

  it.each([true, false])("is asked for with its password, and the app says whether the file was saved (%s)", async (saved) => {
    const phone = installPhone();
    phone.reply = { version: 1, saved };
    expect(await savePhoneBackup(PASSWORD)).toBe(saved);
    expect(phone.posts).toEqual([{ type: "saveBackup", password: PASSWORD }]);
  });

  it.each([null, {}, { saved: true }, { version: 2, saved: true }, { version: 1, saved: "yes" }])("fails when the reply is %j", async (reply) => {
    installPhone().reply = reply;
    await expect(savePhoneBackup(PASSWORD)).rejects.toThrow("The app sent an unreadable reply about the backup.");
  });

  it("fails without the app that has no server, and hands the other one no password", async () => {
    await expect(savePhoneBackup(PASSWORD)).rejects.toThrow("This page can’t save a backup.");
    const shell = installShell();
    await expect(savePhoneBackup(PASSWORD)).rejects.toThrow("This page can’t save a backup.");
    expect(shell.posts).toEqual([]);
  });
});

describe("the reminders on an iPhone without a server", () => {
  it.each(["allowed", "denied", "unasked"] as const)("are asked for by name, and the app says iOS’s permission is %s and whether they are set", async (permission) => {
    const phone = installPhone();
    phone.reply = { version: 1, permission, set: permission === "allowed" };
    expect(await phoneReminders("state")).toEqual({ permission, set: permission === "allowed" });
    expect(phone.posts).toEqual([{ type: "reminders", ask: "state" }]);
  });

  it("are none in the hidden test, in a browser and in the app for a server", async () => {
    installPhone().reply = { version: 1, permission: null };
    expect(await phoneReminders("allow")).toBeNull();
    vi.unstubAllGlobals();
    expect(await phoneReminders("allow")).toBeNull();
    const shell = installShell();
    expect(await phoneReminders("allow")).toBeNull();
    expect(shell.posts).toEqual([]);
  });

  it.each([null, {}, { permission: null }, { version: 2, permission: "allowed", set: true }, { version: 1, permission: "allowed" }, { version: 1, permission: "maybe", set: true }])("fail when the reply is %j", async (reply) => {
    installPhone().reply = reply;
    await expect(phoneReminders("state")).rejects.toThrow("The app sent an unreadable reply about reminders.");
  });
});

describe("ending the app’s session", () => {
  it("tells the app what a refused request tells it", () => {
    const postMessage = vi.fn();
    vi.stubGlobal("webkit", { messageHandlers: { waypointUnauthorized: { postMessage } } });
    expect(endShellSession()).toBe(true);
    expect(postMessage).toHaveBeenCalledExactlyOnceWith({ status: 401, path: "/api/account" });
  });

  it("does nothing outside the app", () => {
    expect(endShellSession()).toBe(false);
    expect(endShellSession({ webkit: { messageHandlers: { waypointUnauthorized: {} } } })).toBe(false);
  });
});

describe("in the iPhone app", () => {
  let shell: FakeShell;
  beforeEach(() => { shell = installShell({ trips: [copy(1, "Trip to London", SAVED_AT), copy(2, "Trip to Paris", SAVED_AT)], savedAt: SAVED_AT }); });

  it("is supported and takes its settings state from the bridge, with no vault and no server call", async () => {
    await refreshOffline();
    expect(shell.posts).toEqual([{ type: "status" }]);
    expect(offline).toMatchObject({ checked: true, supported: true, reason: "", setUp: true, off: false, damaged: false, hasCopy: true, savedAt: SAVED_AT });
    expect(offline.trips).toEqual([{ id: 1, name: "Trip to London" }, { id: 2, name: "Trip to Paris" }]);
    expect(offlineWorking()).toBe(true);
    expect(askAboutOffline()).toBe(false);
    expect(apiCall).not.toHaveBeenCalled();
  });

  it("reads the optional syncing and lastSaveFailed flags, and treats a missing one as false", async () => {
    shell.syncing = true; shell.lastSaveFailed = true;
    await refreshOffline();
    expect(offline).toMatchObject({ syncing: true, failed: true, hasCopy: true });
    expect(offlineWorking()).toBe(false);
    shell.replies.set("status", { version: 1, saving: true, savedAt: SAVED_AT, trips: [{ id: 1, name: "Trip to London" }] });
    await refreshOffline();
    expect(offline).toMatchObject({ syncing: false, failed: false });
    expect(await shellStatus()).toMatchObject({ syncing: false, lastSaveFailed: false });
    shell.replies.set("status", { version: 1, saving: true, syncing: "yes", savedAt: null, trips: [] });
    await refreshOffline();
    expect(offline.damaged).toBe(true);
    shell.replies.set("status", { version: 1, saving: true, lastSaveFailed: 1, savedAt: null, trips: [] });
    await refreshOffline();
    expect(offline).toMatchObject({ damaged: true, syncing: false });
  });

  it("shows saving switched off, with nothing saved", async () => {
    shell.saving = false; shell.trips = [];
    await refreshOffline();
    expect(offline).toMatchObject({ supported: true, setUp: true, off: true, hasCopy: false, savedAt: null, trips: [] });
    expect(offlineWorking()).toBe(false);
  });

  it("marks the copy damaged when the app's reply is unreadable, and never invents trips", async () => {
    for (const bad of [null, "x", { version: 2, saving: true, savedAt: null, trips: [] }, { version: 1, saving: "yes", savedAt: null, trips: [] }, { version: 1, saving: true, savedAt: "now", trips: [] }, { version: 1, saving: true, savedAt: 1, trips: [{ id: "1", name: "x" }] }]) {
      shell.replies.set("status", bad);
      await refreshOffline();
      expect(offline).toMatchObject({ checked: true, damaged: true, hasCopy: false, trips: [] });
    }
    shell.replies.set("status", Promise.reject(new Error("gone")));
    await refreshOffline();
    expect(offline.damaged).toBe(true);
  });

  it("asks the app for full brightness and back, and refuses a reply that doesn't match", async () => {
    await expect(shellBrightness(true)).resolves.toBe(true);
    await expect(shellBrightness(false)).resolves.toBe(true);
    expect(shell.posts).toEqual([{ type: "brightness", full: true }, { type: "brightness", full: false }]);
    shell.replies.set("brightness", { version: 1, full: false });
    await expect(shellBrightness(true)).rejects.toThrow("unreadable brightness");
  });

  it("loads the saved trips over the bridge", async () => {
    const loaded = await shellLoad();
    expect(shell.posts).toEqual([{ type: "load" }]);
    expect(loaded).toEqual(shell.trips);
    shell.replies.set("load", { version: 2, trips: [] });
    await expect(shellLoad()).rejects.toThrow("unreadable");
    shell.replies.set("load", { version: 1, trips: "no" });
    await expect(shellLoad()).rejects.toThrow("unreadable");
    shell.replies.set("status", { version: 3 });
    await expect(shellStatus()).rejects.toThrow("unreadable");
  });

  it("turns saving off through the bridge and shows nothing saved", async () => {
    await refreshOffline();
    await switchSaving(false);
    expect(shell.posts.at(-1)).toEqual({ type: "setSaving", on: false });
    expect(offline).toMatchObject({ off: true, hasCopy: false, savedAt: null, trips: [] });
    await switchSaving(true);
    expect(shell.posts.at(-1)).toEqual({ type: "setSaving", on: true });
    expect(offline.off).toBe(false);
    expect(apiCall).not.toHaveBeenCalled();
  });

  it("turns saving on from the offline setup, without a device check", async () => {
    shell.saving = false;
    expect(await turnOnOffline()).toBeNull();
    expect(shell.posts).toEqual([{ type: "setSaving", on: true }]);
    expect(offline).toMatchObject({ setUp: true, off: false });
    shell.replies.set("setSaving", null);
    expect((await turnOnOffline())?.code).toBe("failed");
  });

  it("removes the saved trips with Remove, and clears them when the session is denied", async () => {
    await refreshOffline();
    await removeOffline();
    expect(shell.posts.at(-1)).toEqual({ type: "remove" });
    expect(offline).toMatchObject({ hasCopy: false, savedAt: null, trips: [], setUp: true });
    shell.trips = [copy(1, "Trip to London", SAVED_AT)];
    clearOnDenied();
    await vi.mocked(onDenied).mock.calls[0][0]();
    expect(shell.posts.at(-1)).toEqual({ type: "remove" });
    expect(shell.trips).toEqual([]);
    expect(offline.hasCopy).toBe(false);
    shell.trips = [copy(1, "Trip to London", SAVED_AT)];
    await clearSaved();
    expect(shell.trips).toEqual([]);
  });

  it("leaves syncing to the app, and only re-reads the status", async () => {
    await syncSavedTrip();
    expect(shell.posts).toEqual([{ type: "status" }]);
    expect(apiCall).not.toHaveBeenCalled();
    expect(offline.hasCopy).toBe(true);
  });
});

describe("in an installed app too old for the bridge", () => {
  it("is recognised by the older app's own handler or Capacitor, and never when the bridge is there", () => {
    expect(inOldShell({})).toBe(false);
    expect(inOldShell({ webkit: { messageHandlers: { waypointUnauthorized: {} } } })).toBe(true);
    expect(inOldShell({ Capacitor: { isNativePlatform: () => true } })).toBe(true);
    expect(inOldShell({ Capacitor: { isNativePlatform: () => false } })).toBe(false);
    expect(inOldShell({ webkit: { messageHandlers: { waypointUnauthorized: {}, waypointOffline: { postMessage: () => {} } } } })).toBe(false);
  });

  it("marks the app as old, keeps the vault untouched and offers nothing", async () => {
    vi.stubGlobal("webkit", { messageHandlers: { waypointUnauthorized: { postMessage: vi.fn() } } });
    await refreshOffline();
    expect(offline).toMatchObject({ checked: true, oldApp: true, supported: false, setUp: false });
    expect(apiCall).not.toHaveBeenCalled();
  });
});

describe("in a browser, with no marker", () => {
  it("leaves the browser path as it was: no bridge call, the vault decides", async () => {
    const post = vi.fn();
    vi.stubGlobal("webkit", undefined);
    await refreshOffline();
    expect(post).not.toHaveBeenCalled();
    expect(inShell()).toBe(false);
    expect(offline.setUp).toBe(false);
    expect(offline.checked).toBe(true);
    expect(offline.oldApp).toBe(false);
    await expect(shellStatus()).rejects.toThrow("Not running in the Waypoint app");
  });
});
