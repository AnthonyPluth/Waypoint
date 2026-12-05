import { lengthOf } from "$lib/flightcard";
import { instant } from "$lib/trips";

const known = (zone: string | null | undefined): zone is string => {
  if (!zone) return false;
  try { new Intl.DateTimeFormat("en-US", { timeZone: zone }); return true; } catch { return false; }
};

export function flightDuration(start: string, startZone: string | null | undefined, end: string, endZone: string | null | undefined): string | null {
  if (!known(startZone) || !known(endZone)) return null;
  return lengthOf(instant(end, endZone) - instant(start, startZone)) || null;
}
