import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, vi } from "vitest";
import { clockStartingAt } from "./clock";

const dayTheFixturesAreWrittenFor = clockStartingAt("2026-12-15T12:00:00-05:00");
globalThis.Date = dayTheFixturesAreWrittenFor;
beforeEach(() => { if (!vi.isFakeTimers()) globalThis.Date = dayTheFixturesAreWrittenFor; });

if (typeof document !== "undefined") {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.scrollTo ??= () => {};
  Element.prototype.setPointerCapture = () => {};
  Element.prototype.releasePointerCapture = () => {};
  window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false })) as typeof window.matchMedia;
}

if (typeof document !== "undefined") {
  afterEach(() => { document.body.style.pointerEvents = ""; });
}
