import { untrack } from "svelte";
import { errMsg, ignoreFailure } from "./act";
import type { ShareToReviewBody } from "./api-types";
import { app, refreshState, route } from "./app.svelte";
import { apiCall } from "./contract";
import { leaveOnceSaved } from "./drafts.svelte";
import { phoneBridge, phonePendingShare } from "./offline-shell";
import { forgetShare, holdShare, openShare, SHARED_PAGE, SharedEmail } from "./shared-email.svelte";

export const SHARE_EVENT = "waypointshare";
export const WAITING_EVENT = "waypointwaiting";

async function read(share: SharedEmail, body: ShareToReviewBody): Promise<void> {
  share.outcome = { state: "reading" };
  share.decided = false;
  try {
    const reply = await apiCall<"POST /api/review/share">("/api/review/share", { method: "POST", body });
    if (reply.on_phone) {
      share.item = reply.on_phone.item_id;
      share.outcome = { state: "read", bookings: reply.bookings, found: reply.on_phone };
    } else if (openShare() === share) {
      forgetShare(share);
      location.hash = "#review";
    }
  } catch (err) { share.outcome = { state: "failed", message: errMsg(err) }; }
  await refreshState().catch(ignoreFailure);
  if (share.left && !openShare()) await takePendingShare();
}

export function showShare(body: ShareToReviewBody): void {
  if (app.state?.on_phone !== true) return;
  const share = new SharedEmail(body);
  void read(share, body);
  leaveOnceSaved(() => {
    holdShare(share);
    location.hash = `#${SHARED_PAGE}`;
  });
}

export async function readAgain(share: SharedEmail): Promise<void> {
  const before = share.item;
  if (before === null) return read(share, share.body);
  await read(share, { ...share.body, id: undefined });
  if (share.outcome.state !== "read" || share.item === before) return;
  try {
    await apiCall<"DELETE /api/review/{id}">(`/api/review/${before}?only=1`, { method: "DELETE" });
    await refreshState();
  } catch { return; }
}

export async function takePendingShare(): Promise<void> {
  if (!phoneBridge() || app.state?.on_phone !== true) return;
  let body: ShareToReviewBody | null;
  try { body = await phonePendingShare(); } catch { return; }
  if (body) showShare(body);
}

export function leaveShare(share: SharedEmail): void {
  share.left = true;
  if (openShare() !== share) return;
  forgetShare(share);
  void takePendingShare();
}

const isDone = (share: SharedEmail): boolean => share.decided || share.outcome.state === "failed";

export function listenForShares(): () => void {
  if (!phoneBridge()) return () => {};
  const asked = () => untrack(() => void takePendingShare());
  const waiting = () => untrack(() => {
    const open = openShare();
    if (!open || isDone(open)) void takePendingShare();
  });
  window.addEventListener(SHARE_EVENT, asked);
  window.addEventListener(WAITING_EVENT, waiting);
  asked();
  return () => {
    window.removeEventListener(SHARE_EVENT, asked);
    window.removeEventListener(WAITING_EVENT, waiting);
  };
}

const parting = new Set<() => void>();
const going = new Set<Promise<void>>();

export function whenLeft(finish: () => Promise<void>): () => void {
  const once = () => {
    if (!parting.delete(once)) return;
    const run = finish().finally(() => going.delete(run));
    going.add(run);
  };
  parting.add(once);
  return once;
}

export const skipsSettled = (): Promise<unknown> | null => untrack(() => {
  if (route.page !== SHARED_PAGE) [...parting].forEach((once) => once());
  return going.size ? Promise.all(going) : null;
});

export type Hold = { id: () => number | null; drop: (picks: number[], segments?: number[]) => Promise<void>; finish: (segments: number[]) => Promise<void> };

export function holdOn(item: number | null, suggestions: number): Hold {
  let id = item;
  let left = Array.from({ length: suggestions }, (_, n) => n + 1);
  const tied = new Set<number>();
  const made = (segments: number[]) => segments.map((n) => `segment=${n}`);
  const take = (query: string[]) => apiCall<"DELETE /api/review/{id}">(`/api/review/${id}${query.length ? `?${query.join("&")}` : ""}`, { method: "DELETE" });
  return {
    id: () => id,
    async drop(picks, segments = []) {
      const gone = left.filter((pick) => picks.includes(pick));
      const fresh = segments.filter((n) => !tied.has(n));
      if (id === null || !(gone.length || fresh.length)) return;
      await take([...gone.map((pick) => `suggestion=${left.indexOf(pick) + 1}`), ...made(fresh), ...(gone.length ? [] : ["keep=1"])]);
      fresh.forEach((n) => tied.add(n));
      left = left.filter((pick) => !gone.includes(pick));
    },
    async finish(segments) {
      if (id === null) return;
      await take([...made(segments), "only=1", "keep_matches=1"]);
      id = null;
    },
  };
}
