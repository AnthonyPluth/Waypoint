import type { Lounge } from "./api-types";

const OTHER = "other: ";

export const PRIORITY_PASS = "Priority Pass";
export const PRIORITY_PASS_CARD_URL = "https://www.prioritypass.com/my-account";

export const hasPriorityPass = (lounges: Lounge[]): boolean => lounges.some((l) => l.accessible && l.via.includes(PRIORITY_PASS));

export const networkLabel = (network: string): string => (network.startsWith(OTHER) ? network.slice(OTHER.length) : network);

export const gatesText = (gates: string[]): string => (gates.length === 2 ? `${gates[0]}–${gates[1]}` : gates.join(", "));

export function accessText(lounge: Lounge): string {
  if (lounge.accessible) return `You can get in with ${lounge.via.map(networkLabel).join(" or ")}`;
  return lounge.networks.length ? `Not on your networks: ${lounge.networks.map(networkLabel).join(", ")}` : "How to get in isn’t stated";
}

export function detailsText(lounge: Lounge): string {
  const side = lounge.side === "airside" ? "After security" : lounge.side === "landside" ? "Before security" : "";
  const terminal = lounge.terminal ? (/^\d|^[A-Z]$/i.test(lounge.terminal) ? `Terminal ${lounge.terminal}` : lounge.terminal) : "";
  return [terminal, side, lounge.gates.length ? `Gates ${gatesText(lounge.gates)}` : "", lounge.hours].filter(Boolean).join(" · ");
}

export function asOf(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(iso));
}

export function hostOf(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}
