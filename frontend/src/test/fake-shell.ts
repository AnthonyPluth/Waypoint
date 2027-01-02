import { vi } from "vitest";
import type { PhoneRequest, ShellRequest } from "../lib/offline-shell";

export type FakeShell = { posts: ShellRequest[]; saving: boolean; syncing: boolean; lastSaveFailed: boolean; trips: unknown[]; savedAt: number | null; lockScreenFlight: boolean | undefined; replies: Map<string, unknown>; uninstall: () => void };

const names = (trips: unknown[]) => trips.map((c) => { const t = (c as { trip: { id: number; name: string } }).trip; return { id: t.id, name: t.name }; });

export function installShell(initial: { saving?: boolean; syncing?: boolean; lastSaveFailed?: boolean; trips?: unknown[]; savedAt?: number | null; lockScreenFlight?: boolean } = {}): FakeShell {
  const shell: FakeShell = { posts: [], saving: initial.saving ?? true, syncing: initial.syncing ?? false, lastSaveFailed: initial.lastSaveFailed ?? false, trips: initial.trips ?? [], savedAt: initial.savedAt ?? null, lockScreenFlight: initial.lockScreenFlight, replies: new Map(), uninstall: () => {} };
  const status = () => ({ version: 1, saving: shell.saving, syncing: shell.syncing, lastSaveFailed: shell.lastSaveFailed, savedAt: shell.trips.length ? shell.savedAt : null, trips: names(shell.trips), ...(shell.lockScreenFlight === undefined ? {} : { lockScreenFlight: shell.lockScreenFlight }) });
  const postMessage = vi.fn(async (message: ShellRequest) => {
    shell.posts.push(message);
    if (shell.replies.has(message.type)) return shell.replies.get(message.type);
    if (message.type === "load") return { version: 1, trips: shell.trips };
    if (message.type === "pendingArrival" || message.type === "arrivalHere") return { version: 1, segmentId: null, tripId: null };
    if (message.type === "brightness") return { version: 1, full: message.full };
    if (message.type === "setSaving") { shell.saving = message.on; if (!message.on) shell.trips = []; }
    if (message.type === "setLockScreenFlight") shell.lockScreenFlight = message.on;
    if (message.type === "remove") shell.trips = [];
    return status();
  });
  vi.stubGlobal("webkit", { messageHandlers: { waypointOffline: { postMessage } } });
  shell.uninstall = () => vi.unstubAllGlobals();
  return shell;
}

export type FakePhone = { posts: PhoneRequest[]; reply: unknown };

export function installPhone(share: unknown = null): FakePhone {
  const phone: FakePhone = { posts: [], reply: { version: 1, share } };
  const postMessage = vi.fn(async (message: PhoneRequest) => {
    phone.posts.push(message);
    const { reply } = phone;
    phone.reply = { version: 1, share: null };
    return reply;
  });
  vi.stubGlobal("webkit", { messageHandlers: { waypointPhone: { postMessage } } });
  return phone;
}
