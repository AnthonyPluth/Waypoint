import type { SharedOnPhone, ShareToReviewBody } from "./api-types";

export const SHARED_PAGE = "shared";

export type Outcome = { state: "reading" } | { state: "failed"; message: string } | { state: "read"; bookings: number; found: SharedOnPhone };

export class SharedEmail {
  outcome = $state.raw<Outcome>({ state: "reading" });
  item: number | null = null;
  decided = false;
  left = false;
  constructor(readonly body: ShareToReviewBody) {}
}

let current = $state.raw<SharedEmail | null>(null);

export const openShare = (): SharedEmail | null => current;

export function holdShare(share: SharedEmail): void {
  current = share;
}

export function forgetShare(share: SharedEmail): void {
  if (current === share) current = null;
}
