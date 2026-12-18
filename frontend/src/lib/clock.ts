export const TICK_MS = 30_000;

export function tickNow(set: (now: number) => void): () => void {
  const timer = setInterval(() => set(Date.now()), TICK_MS);
  return () => clearInterval(timer);
}
