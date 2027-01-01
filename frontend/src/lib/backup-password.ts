export const LOCKED = "loyalty and Known Traveler numbers, gate codes and saved emails";

const SHORTEST = 8;
const LONGEST = 200;

export function lengthProblem(password: string): string {
  const length = [...password.normalize("NFC")].length;
  if (length < SHORTEST) return `Use at least ${SHORTEST} characters.`;
  return length > LONGEST ? `Use at most ${LONGEST} characters.` : "";
}

export const withPassword = (password: string, file: Blob): Blob => new Blob([`waypoint-password ${encodeURIComponent(password)}\n`, file]);

export const isAboutPassword = (err: unknown): boolean => (err as { data?: { about_password?: unknown } } | null)?.data?.about_password === true;
