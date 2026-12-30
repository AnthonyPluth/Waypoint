import { vi } from "vitest";
import type { AndroidApp } from "../lib/offline-shell";

type Listener = Parameters<AndroidApp["addEventListener"]>[1];
export type FakeAndroid = { posts: unknown[]; listeners: Set<Listener>; reply: (message: unknown) => void };

export function installAndroid(): FakeAndroid {
  const posts: unknown[] = [];
  const listeners = new Set<Listener>();
  vi.stubGlobal("waypointAndroid", {
    postMessage: (message: string) => { posts.push(JSON.parse(message)); },
    addEventListener: (_type: "message", listener: Listener) => { listeners.add(listener); },
    removeEventListener: (_type: "message", listener: Listener) => { listeners.delete(listener); },
  } satisfies AndroidApp);
  const reply = (message: unknown) => { for (const listener of [...listeners]) listener({ data: typeof message === "string" ? message : JSON.stringify(message) }); };
  return { posts, listeners, reply };
}
