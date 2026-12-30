
let pageLoads = new AbortController();

export function newPage(): void {
  pageLoads.abort();
  pageLoads = new AbortController();
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly data: Record<string, unknown> = {}) { super(message); }
}

export type Options = { method?: "GET" | "POST" | "PUT" | "DELETE"; body?: unknown; keep?: boolean; background?: boolean; failed?: string; timeout?: number; last?: boolean };

declare global {
  interface WindowEventMap { "waypoint:signed-out": CustomEvent<{ background: boolean }> }
}

export function signInUrl(): string {
  return "/auth/login?next=" + encodeURIComponent(location.pathname + location.hash);
}

const whenDenied: (() => Promise<void>)[] = [];

export function onDenied(fn: () => Promise<void>): void {
  whenDenied.push(fn);
}

const denied = (): Promise<unknown> => Promise.allSettled(whenDenied.map((fn) => fn()));

const OFFLINE = "Can’t reach Waypoint. Check your connection and try again.";
const UNREACHABLE = "Waypoint is restarting or unreachable. Try again in a moment.";

let ending: Promise<boolean> | null = null;

async function waitForLast(): Promise<void> {
  if (ending && await ending) throw new ApiError("You’re signed out.", 401);
}

export function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  if (!opts.last) return send<T>(path, opts);
  const reply = send<T>(path, opts);
  ending = reply.then(() => true, () => { ending = null; return false; });
  return reply;
}

async function send<T>(path: string, opts: Options): Promise<T> {
  if (ending) await waitForLast();
  const init: RequestInit = { method: opts.method ?? "GET", headers: {} };
  const headers = init.headers as Record<string, string>;
  if (init.method !== "GET") headers["X-Waypoint"] = "1";
  if (opts.body instanceof Blob) { headers["Content-Type"] = "application/octet-stream"; init.body = opts.body; }
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
  const page = init.method === "GET" && !opts.keep ? pageLoads : null;
  if (page) init.signal = page.signal;
  let timedOut = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  if (opts.timeout) {
    const stop = new AbortController();
    page?.signal.addEventListener("abort", () => stop.abort());
    timer = setTimeout(() => { timedOut = true; stop.abort(); }, opts.timeout);
    init.signal = stop.signal;
  }
  try { return await finish<T>(path, init, opts, page, () => timedOut); }
  finally { clearTimeout(timer); }
}

async function finish<T>(path: string, init: RequestInit, opts: Options, page: AbortController | null, timedOut: () => boolean): Promise<T> {
  let res: Response;
  try { res = await fetch(path, init); }
  catch (err) {
    if (page?.signal.aborted) return new Promise(() => {});
    throw err instanceof TypeError || timedOut() ? new ApiError(OFFLINE, 0) : err;
  }
  if (res.status === 401 || res.status === 403) await denied();
  if (res.status === 401) {
    const leave = window.dispatchEvent(new CustomEvent("waypoint:signed-out", { cancelable: true, detail: { background: !!opts.background } }));
    if (!leave || opts.background) throw new ApiError("Your session expired. Sign in again to keep going.", 401);
    location.href = signInUrl();
    throw new ApiError("Signing you in again…", 401);
  }
  const data = await res.json().catch(() => ({}));
  if (timedOut()) throw new ApiError(OFFLINE, 0);
  if (page?.signal.aborted) return new Promise(() => {});
  if (!res.ok) {
    const said = opts.failed ? `${opts.failed} (${res.status})` : [502, 503, 504].includes(res.status) ? UNREACHABLE : `Request failed (${res.status})`;
    throw new ApiError(data.error || said, res.status, data);
  }
  return data as T;
}

const APP_STILL_SIGNED_IN = "The app couldn’t finish signing out. Check your connection, then tap Sign out again.";

export async function endAppSession(): Promise<void> {
  const res = await fetch("/api/state").catch(() => null);
  if (res?.status !== 401) throw new ApiError(APP_STILL_SIGNED_IN, res?.status ?? 0);
}

const NO_PICTURE = "That picture can’t be shown.";

export async function apiImage(path: string): Promise<string> {
  if (ending) await waitForLast();
  const res = await fetch(path);
  if (res.status === 401 || res.status === 403) await denied();
  if (!res.ok) throw new ApiError(NO_PICTURE, res.status);
  const blob = await res.blob();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new ApiError(NO_PICTURE, 0));
    reader.readAsDataURL(blob);
  });
}
