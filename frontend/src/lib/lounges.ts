import type { AirportLounges, Lounge } from "./api-types";

const OTHER = "other: ";

export const PRIORITY_PASS = "Priority Pass";
export const PRIORITY_PASS_CARD_URL = "prioritypass://";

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

const FAILURES: Record<NonNullable<AirportLounges["failure"]>, string> = {
  unreachable: "Waypoint couldn’t reach ollama.com.",
  key: "ollama.com didn’t accept the key.",
  payment: "ollama.com wants a paid plan or more credit for web search on this key’s account.",
  limit: "The ollama.com key is over its limit.",
  ollama_error: "ollama.com couldn’t answer.",
  no_pages: "The search found no pages to read.",
  ai: "Your AI server couldn’t be reached or didn’t answer in time.",
  unusable: "The AI’s answer wasn’t a usable list of lounges.",
};

export const failureText = (failure: AirportLounges["failure"]): string => (failure ? FAILURES[failure] : "");
