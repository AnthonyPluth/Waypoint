// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/svelte";
import { afterEach, describe, expect, it } from "vitest";
import { arcPoint } from "$lib/flightcard";
import FlightArc from "./FlightArc.svelte";

afterEach(cleanup);

const plane = (container: HTMLElement) => container.querySelector<HTMLElement>("[data-plane]");
const left = (container: HTMLElement) => Number.parseFloat(plane(container)!.style.left);
const top = (container: HTMLElement) => Number.parseFloat(plane(container)!.style.top);
const turn = (container: HTMLElement) => Number(/rotate\((-?\d+)deg\)/.exec(plane(container)!.style.transform)![1]);
const at = (progress: number | null) => render(FlightArc, { progress });

describe("the flight arc", () => {
  it("puts the plane near the start at 0%, over the middle of the arc at 50% and near the end at 100%", () => {
    const start = at(0);
    expect(left(start.container)).toBeCloseTo(arcPoint(0).left, 1);
    expect(left(start.container)).toBeLessThan(6);
    const startTop = top(start.container);
    start.unmount();
    const middle = at(0.5);
    expect(left(middle.container)).toBeCloseTo(50, 1);
    expect(top(middle.container)).toBeLessThan(startTop);
    middle.unmount();
    const end = at(1);
    expect(left(end.container)).toBeGreaterThan(94);
    expect(left(end.container)).toBeLessThanOrEqual(98);
  });

  it("keeps the plane on the arc for a progress below 0 or above 1", () => {
    const below = at(-0.4);
    const belowLeft = left(below.container);
    below.unmount();
    const zero = at(0);
    expect(belowLeft).toBeCloseTo(left(zero.container), 5);
    zero.unmount();
    const above = at(3);
    const aboveLeft = left(above.container);
    above.unmount();
    const one = at(1);
    expect(aboveLeft).toBeCloseTo(left(one.container), 5);
  });

  it("turns the plane along the curve: climbing at the start, level at the top, descending at the end", () => {
    const start = at(0);
    const startTurn = turn(start.container);
    start.unmount();
    const middle = at(0.5);
    const middleTurn = turn(middle.container);
    middle.unmount();
    const end = at(1);
    const endTurn = turn(end.container);
    expect(startTurn).toBeLessThan(middleTurn);
    expect(middleTurn).toBeLessThan(endTurn);
    expect(middleTurn).toBe(90);
  });

  it("draws no plane and no travelled part without progress on a hero, and hides itself from assistive technology", () => {
    const { container } = render(FlightArc, { progress: null, hero: true });
    expect(plane(container)).toBeNull();
    expect(container.querySelector("[data-travelled]")).toBeNull();
    expect(container.querySelector("[data-arc]")).toHaveAttribute("aria-hidden", "true");
  });
});
