import type { AirportDelay } from "./api-types";
import { inWords } from "./flightcard";

export const KEPT_FOR = 30 * 60_000;

const span = (minutes: number): string => inWords(minutes * 60_000);

function heldFor({ average, longest }: AirportDelay): string {
  if (average === null) return longest === null ? "being held" : `held up to ${span(longest)}`;
  return longest === null || longest === average ? `held about ${span(average)}` : `held about ${span(average)}, up to ${span(longest)}`;
}

function lateBy({ shortest, longest }: AirportDelay): string {
  if (shortest === null) return longest === null ? "late" : `up to ${span(longest)} late`;
  if (longest === null) return `at least ${span(shortest)} late`;
  return shortest === longest ? `${span(shortest)} late` : `${span(shortest)} to ${span(longest)} late`;
}

function whatHappens(delay: AirportDelay): string {
  const heading = delay.trend === null ? "" : `, and it’s getting ${delay.trend}`;
  switch (delay.kind) {
    case "ground_stop": return `Ground stop for flights to ${delay.airport}${delay.until === null ? "" : ` until ${delay.until}`}`;
    case "ground_delay": return `Flights to ${delay.airport} are ${heldFor(delay)}`;
    case "departures": return `Departures from ${delay.airport} are running ${lateBy(delay)}${heading}`;
    case "arrivals": return `Arrivals at ${delay.airport} are running ${lateBy(delay)}${heading}`;
  }
}

export const delayWords = (delay: AirportDelay): string => `${whatHappens(delay)}${delay.reason === null ? "" : `: ${delay.reason}`}`;

export const clockWords = (iso: string): string =>
  new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(iso)).replace(/\b([AP])M\b/, (_, half: string) => `${half.toLowerCase()}m`);
