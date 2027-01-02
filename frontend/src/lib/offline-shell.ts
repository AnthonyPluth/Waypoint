import type { ShareToReviewBody } from "./api-types";

export const BRIDGE_HANDLER = "waypointOffline";
export const PHONE_HANDLER = "waypointPhone";
export const BRIDGE_VERSION = 1;
const UNAUTHORIZED_HANDLER = "waypointUnauthorized";

export type ShellRequest = { type: "status" } | { type: "load" } | { type: "setSaving"; on: boolean } | { type: "remove" } | { type: "sync" } | { type: "pendingArrival" } | { type: "arrivalHere" } | { type: "brightness"; full: boolean };
export type ShellTrip = { id: number; name: string };
export type ShellStatus = { version: typeof BRIDGE_VERSION; saving: boolean; syncing: boolean; lastSaveFailed: boolean; savedAt: number | null; trips: ShellTrip[] };
export type ShellLoad = { version: typeof BRIDGE_VERSION; trips: unknown[] };

export type PhoneRequest = { type: "pendingShare" } | { type: "saveBackup"; password: string } | { type: "reminders"; ask: "state" | "allow" | "settings" };

type Bridge = { postMessage: (message: ShellRequest) => Promise<unknown> };
type PhoneBridge = { postMessage: (message: PhoneRequest) => Promise<unknown> };

function handlerNamed<T extends { postMessage: unknown }>(name: string, scope: unknown): T | null {
  const handlers = (scope as { webkit?: { messageHandlers?: Record<string, unknown> } }).webkit?.messageHandlers;
  const found = handlers?.[name] as Partial<T> | undefined;
  return typeof found?.postMessage === "function" ? (found as T) : null;
}

export const shellBridge = (scope: unknown = globalThis): Bridge | null => handlerNamed<Bridge>(BRIDGE_HANDLER, scope);
export const phoneBridge = (scope: unknown = globalThis): PhoneBridge | null => handlerNamed<PhoneBridge>(PHONE_HANDLER, scope);

export const inShell = (): boolean => shellBridge() !== null;

export function inOldShell(scope: unknown = globalThis): boolean {
  if (shellBridge(scope) !== null) return false;
  const found = scope as { webkit?: { messageHandlers?: Record<string, unknown> }; Capacitor?: { isNativePlatform?: () => boolean } };
  return found.webkit?.messageHandlers?.[UNAUTHORIZED_HANDLER] !== undefined || found.Capacitor?.isNativePlatform?.() === true;
}

export function endShellSession(scope: unknown = globalThis): boolean {
  const handlers = (scope as { webkit?: { messageHandlers?: Record<string, { postMessage?: (message: unknown) => unknown } | undefined> } }).webkit?.messageHandlers;
  const handler = handlers?.[UNAUTHORIZED_HANDLER];
  if (typeof handler?.postMessage !== "function") return false;
  handler.postMessage({ status: 401, path: "/api/account" });
  return true;
}

async function ask(message: ShellRequest): Promise<unknown> {
  const bridge = shellBridge();
  if (!bridge) throw new Error("Not running in the Waypoint app.");
  return bridge.postMessage(message);
}

function readStatus(reply: unknown): ShellStatus {
  const r = reply as Partial<ShellStatus> | null;
  const trips = r?.trips;
  if (!r || typeof r !== "object" || r.version !== BRIDGE_VERSION || typeof r.saving !== "boolean"
    || !(r.syncing === undefined || typeof r.syncing === "boolean") || !(r.lastSaveFailed === undefined || typeof r.lastSaveFailed === "boolean")
    || !(r.savedAt === null || typeof r.savedAt === "number")
    || !Array.isArray(trips) || !trips.every((t) => !!t && typeof t.id === "number" && typeof t.name === "string")) {
    throw new Error("The app sent an unreadable offline status.");
  }
  return { version: BRIDGE_VERSION, saving: r.saving, syncing: r.syncing === true, lastSaveFailed: r.lastSaveFailed === true, savedAt: r.savedAt, trips: trips.map((t) => ({ id: t.id, name: t.name })) };
}

export type ShellArrival = { segmentId: number; tripId: number; lounge?: true };

const isId = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;

function readArrival(reply: unknown): ShellArrival | null {
  const r = reply as { version?: unknown; segmentId?: unknown; tripId?: unknown; lounge?: unknown } | null;
  if (!r || typeof r !== "object" || r.version !== BRIDGE_VERSION) throw new Error("The app sent an unreadable arrival.");
  if (r.segmentId === null && r.tripId === null) return null;
  if (!isId(r.segmentId) || !isId(r.tripId)) throw new Error("The app sent an unreadable arrival.");
  return r.lounge === true ? { segmentId: r.segmentId, tripId: r.tripId, lounge: true } : { segmentId: r.segmentId, tripId: r.tripId };
}

export const shellPendingArrival = async (): Promise<ShellArrival | null> => readArrival(await ask({ type: "pendingArrival" }));
export const shellArrivalHere = async (): Promise<ShellArrival | null> => readArrival(await ask({ type: "arrivalHere" }));

const SHARED_PARTS = ["id", "text", "url", "name", "file"] as const;

function readShare(reply: unknown): ShareToReviewBody | null {
  const r = reply as { version?: unknown; share?: unknown } | null;
  if (!r || typeof r !== "object" || r.version !== BRIDGE_VERSION) throw new Error("The app sent an unreadable shared email.");
  if (r.share === null) return null;
  const s = r.share as Record<string, unknown> | undefined;
  const kind = s?.kind;
  if (!s || (kind !== "text" && kind !== "url" && kind !== "file")) throw new Error("The app sent an unreadable shared email.");
  const body: ShareToReviewBody = { kind };
  for (const part of SHARED_PARTS) {
    const value = s[part];
    if (value === undefined || value === null) continue;
    if (typeof value !== "string") throw new Error("The app sent an unreadable shared email.");
    body[part] = value;
  }
  return body;
}

export const phonePendingShare = async (): Promise<ShareToReviewBody | null> => readShare(await phoneBridge()?.postMessage({ type: "pendingShare" }));

export async function savePhoneBackup(password: string): Promise<boolean> {
  const bridge = phoneBridge();
  if (!bridge) throw new Error("This page can’t save a backup.");
  const r = (await bridge.postMessage({ type: "saveBackup", password })) as { version?: unknown; saved?: unknown } | null;
  if (!r || typeof r !== "object" || r.version !== BRIDGE_VERSION || typeof r.saved !== "boolean") throw new Error("The app sent an unreadable reply about the backup.");
  return r.saved;
}

const PERMISSIONS = ["allowed", "denied", "unasked"] as const;
export type PhoneReminders = { permission: (typeof PERMISSIONS)[number]; set: boolean };

export async function phoneReminders(ask: "state" | "allow" | "settings"): Promise<PhoneReminders | null> {
  const bridge = phoneBridge();
  if (!bridge) return null;
  const r = (await bridge.postMessage({ type: "reminders", ask })) as { version?: unknown; permission?: unknown; set?: unknown } | null;
  if (r?.version === BRIDGE_VERSION && r.permission === null) return null;
  const permission = PERMISSIONS.find((each) => each === r?.permission);
  if (r?.version !== BRIDGE_VERSION || !permission || typeof r.set !== "boolean") throw new Error("The app sent an unreadable reply about reminders.");
  return { permission, set: r.set };
}

export async function shellBrightness(full: boolean): Promise<boolean> {
  const r = (await ask({ type: "brightness", full })) as { version?: unknown; full?: unknown } | null;
  if (!r || typeof r !== "object" || r.version !== BRIDGE_VERSION || r.full !== full) throw new Error("The app sent an unreadable brightness reply.");
  return true;
}

export const shellStatus = async (): Promise<ShellStatus> => readStatus(await ask({ type: "status" }));
export const shellSetSaving = async (on: boolean): Promise<ShellStatus> => readStatus(await ask({ type: "setSaving", on }));
export const shellSync = async (): Promise<ShellStatus> => readStatus(await ask({ type: "sync" }));
export const shellRemove = async (): Promise<ShellStatus> => readStatus(await ask({ type: "remove" }));

export async function shellLoad(): Promise<unknown[]> {
  const reply = (await ask({ type: "load" })) as Partial<ShellLoad> | null;
  if (!reply || reply.version !== BRIDGE_VERSION || !Array.isArray(reply.trips)) {
    throw new Error("The app sent unreadable saved trips.");
  }
  return reply.trips;
}
