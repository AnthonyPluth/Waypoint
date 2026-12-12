export const MARGIN = 0.2;
export const SHARE = 1 / (1 + 2 * MARGIN);
export const WHOLE_ENOUGH = 0.8;

export function squareSide(room: number, natural: number): number {
  const share = room * SHARE;
  if (!natural || share < natural) return room;
  const whole = Math.floor(share / natural) * natural;
  return whole >= share * WHOLE_ENOUGH ? whole / SHARE : room;
}

export const showsCode = (s: { kind: string; status: string; gate_code: { state: string } | null }, endMs: number, now: number): boolean =>
  s.kind === "parking" && s.status !== "cancelled" && s.gate_code?.state === "ready" && endMs > now;

const HOUR = 3_600_000;
export const ENTRY_BEFORE = 3 * HOUR;
export const ENTRY_AFTER = 2 * HOUR;
export const EXIT_BEFORE = 12 * HOUR;

export type CodeMoment = "entry" | "exit";

export function codeMoment(s: { kind: string; status: string; gate_code: { state: string } | null }, startMs: number, endMs: number, now: number): CodeMoment | null {
  if (!showsCode(s, endMs, now) || !Number.isFinite(startMs)) return null;
  if (now >= startMs - ENTRY_BEFORE && now < startMs + ENTRY_AFTER) return "entry";
  if (now >= endMs - EXIT_BEFORE) return "exit";
  return null;
}
