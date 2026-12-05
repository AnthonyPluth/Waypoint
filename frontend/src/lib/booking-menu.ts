import type { Segment } from "$lib/api-types";
import type { OptionsMenuItem } from "$lib/components/ui/options-menu";
import { headline, type Card } from "$lib/trips";

export type BookingActions = { onedit: (segment: Segment, field?: string) => void; onmove: (segment: Segment) => void; onremove: (segment: Segment) => void };

export const legName = (card: Card, s: Segment): string =>
  card.segments.length === 1 ? headline(s) : `${headline(s)} booking${s.confirmation ? ` ${s.confirmation}` : ""}`;

export function changeItems(card: Card, s: Segment, actions: BookingActions, tag = ""): OptionsMenuItem[] {
  const who = legName(card, s);
  return [
    { label: `Edit${tag}`, name: `Edit ${who}`, onselect: () => actions.onedit(s) },
    { label: `Move${tag}`, name: `Move ${who}`, onselect: () => actions.onmove(s) },
    { label: `Remove${tag}`, name: `Remove ${who}`, destructive: true, onselect: () => actions.onremove(s) },
  ];
}

export function moreItems(card: Card, actions: BookingActions): OptionsMenuItem[] {
  return card.segments.flatMap((s) => changeItems(card, s, actions, card.segments.length === 1 ? "" : s.confirmation ? ` ${s.confirmation}` : ""));
}
