import type { AirportLounges, Lounge } from "./api-types";

const OTHER = "other: ";

export const PRIORITY_PASS = "Priority Pass";
export const PRIORITY_PASS_CARD_URL = "prioritypass://";

export const networkLabel = (network: string): string => (network.startsWith(OTHER) ? network.slice(OTHER.length) : network);

export const CORRECTED_LABEL = "Access corrected by your household";

export const fixedNetworks = (networks: string[]): string[] => networks.filter((n) => !n.startsWith(OTHER));

export const otherNetworks = (networks: string[]): string[] => networks.filter((n) => n.startsWith(OTHER)).map(networkLabel);

export const gatesText = (gates: string[]): string => (gates.length === 2 ? `${gates[0]}–${gates[1]}` : gates.join(", "));

export function accessText(lounge: Lounge): string {
  if (lounge.accessible) return `You can get in with ${lounge.via.map(networkLabel).join(" or ")}`;
  if (lounge.corrected && !fixedNetworks(lounge.networks).length) return "No network gets you in";
  return lounge.networks.length ? `Not on your networks: ${lounge.networks.map(networkLabel).join(", ")}` : "How to get in isn’t stated";
}

const terminalText = (lounge: Lounge): string => (lounge.terminal ? (/^\d|^[A-Z]$/i.test(lounge.terminal) ? `Terminal ${lounge.terminal}` : lounge.terminal) : "");

export const otherTerminalLabel = (lounge: Lounge): string => `In ${terminalText(lounge) || "another terminal"} — not your terminal`;

export const SECURITY_AGAIN_LABEL = "Needs security again";

export function detailsText(lounge: Lounge): string {
  const side = lounge.side === "airside" ? "After security" : lounge.side === "landside" ? "Before security" : "";
  const terminal = terminalText(lounge);
  return [terminal, side, lounge.gates.length ? `Gates ${gatesText(lounge.gates)}` : "", lounge.hours].filter(Boolean).join(" · ");
}

const FAILURES: Record<NonNullable<AirportLounges["failure"]>, string> = {
  unreachable: "Waypoint couldn’t reach your SearXNG.",
  searxng_json: "Your SearXNG refused the search. Enable json under search.formats in its settings.yml.",
  searxng_error: "Your SearXNG couldn’t answer.",
  no_pages: "The search found no pages Waypoint could read.",
  ai: "Your AI server couldn’t be reached or didn’t answer in time.",
  unusable: "The AI’s answer wasn’t a usable list of lounges.",
};

export const failureText = (failure: AirportLounges["failure"]): string => (failure ? FAILURES[failure] : "");
