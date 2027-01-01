export function clockStartingAt(start: string): DateConstructor {
  const real = globalThis.Date;
  const ahead = real.parse(start) - real.now();
  const now = () => real.now() + ahead;
  return new Proxy(real, {
    construct: (target, given: [number]) => Reflect.construct(target, given.length ? given : [now()]),
    apply: () => new real(now()).toString(),
    get: (target, name) => (name === "now" ? now : Reflect.get(target, name)),
  });
}
