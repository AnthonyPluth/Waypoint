import { clearRouteCache } from "./driving-routes";
import { clearSnapshots } from "./map-snapshots";
import { onDenied } from "./api";
import { clearSaved, dropExpired, resumeSaving, saveCurrentTrip, savedInfos, stopSaving, watchExpiry, whenExpired } from "./offline";
import { inOldShell, inShell, shellRemove, shellSetLockScreenFlight, shellSetSaving, shellStatus, shellSync, type ShellStatus } from "./offline-shell";
import { isSavingOff, isSetUp, remove, setUp, support, VaultError } from "./offline-vault";

export type KnownTrip = { id: number | null; name: string };

export const offline = $state({
  checked: false,
  setUp: false,
  hasCopy: false,
  savedAt: null as number | null,
  off: false,
  damaged: false,
  supported: true,
  reason: "",
  declined: false,
  failed: false,
  syncing: false,
  oldApp: false,
  trips: [] as KnownTrip[],
  lockScreenFlight: null as boolean | null,
});

export const offlineWorking = (): boolean =>
  offline.checked && offline.supported && !offline.damaged && offline.setUp && !offline.off && !offline.failed && offline.hasCopy && offline.savedAt !== null;

function forgetTrips(): void {
  offline.trips = [];
}

function showShell(status: ShellStatus): void {
  offline.supported = true;
  offline.reason = "";
  offline.setUp = true;
  offline.off = !status.saving;
  offline.hasCopy = status.trips.length > 0;
  offline.savedAt = status.trips.length ? status.savedAt : null;
  offline.trips = status.trips;
  offline.damaged = false;
  offline.failed = status.lastSaveFailed;
  offline.syncing = status.syncing;
  offline.lockScreenFlight = status.lockScreenFlight ?? null;
}

async function refreshFromShell(): Promise<void> {
  try { showShell(await shellStatus()); }
  catch {
    offline.setUp = false;
    offline.off = false;
    offline.syncing = false;
    offline.lockScreenFlight = null;
    forgetCopy();
    offline.damaged = true;
  }
  offline.supported = true;
  offline.reason = "";
  offline.checked = true;
}

export async function refreshOffline(): Promise<void> {
  if (inShell()) return refreshFromShell();
  if (inOldShell()) {
    offline.oldApp = true;
    offline.supported = false;
    offline.checked = true;
    return;
  }
  const found = await support();
  offline.supported = found.ok;
  offline.reason = found.ok ? "" : found.reason;
  try {
    offline.setUp = await isSetUp();
    offline.off = offline.setUp && (await isSavingOff());
    let infos = offline.setUp ? await savedInfos() : [];
    infos = await dropExpired(infos);
    watchExpiry(infos);
    offline.hasCopy = infos.length > 0;
    offline.savedAt = infos.length ? Math.max(...infos.map((i) => i.savedAt)) : null;
    if (infos.length === 0) forgetTrips();
    else offline.trips = infos.map((i) => ({ id: i.tripId ?? null, name: offline.trips.find((t) => t.id === (i.tripId ?? null))?.name ?? "" }));
    offline.damaged = false;
  } catch {
    offline.setUp = false;
    offline.off = false;
    offline.hasCopy = false;
    offline.savedAt = null;
    forgetTrips();
    offline.damaged = true;
  }
  offline.checked = true;
}

function forgetCopy(): void {
  offline.hasCopy = false;
  offline.savedAt = null;
  forgetTrips();
}

whenExpired(() => { void refreshOffline(); });

export function clearOnDenied(): void {
  onDenied(async () => { clearRouteCache(); clearSnapshots(); await clearSaved(); forgetCopy(); });
}

export async function turnOnOffline(): Promise<VaultError | null> {
  if (inShell()) {
    try { showShell(await shellSetSaving(true)); }
    catch { return new VaultError("failed", "The app couldn’t turn saving on."); }
    return null;
  }
  try {
    await setUp();
  } catch (err) {
    const failure = err instanceof VaultError ? err : new VaultError("failed", "The device check didn’t work.");
    if (failure.code === "unsupported") { offline.supported = false; offline.reason = failure.message; }
    return failure;
  }
  await refreshOffline();
  void syncSavedTrip();
  return null;
}

export async function syncSavedTrip(): Promise<void> {
  if (inShell()) { await refreshFromShell(); return; }
  try {
    const info = await saveCurrentTrip();
    if (info) { offline.hasCopy = true; offline.savedAt = info.savedAt; offline.trips = info.trips; offline.failed = false; }
    else { offline.failed = false; await refreshOffline(); }
  } catch {
    offline.failed = true;
    console.error("Couldn’t save the offline copy");
  }
}

export async function syncNativeCopy(): Promise<void> {
  if (!inShell()) return;
  try { showShell(await shellSync()); } catch { console.error("Couldn’t refresh the app’s saved copy"); }
}

export const saveTripCopy = (_loaded?: unknown): Promise<void> => syncSavedTrip();

export async function switchSaving(on: boolean): Promise<void> {
  if (inShell()) { showShell(await shellSetSaving(on)); return; }
  if (on) { await resumeSaving(); offline.off = false; await syncSavedTrip(); return; }
  await stopSaving();
  offline.off = true;
  offline.failed = false;
  forgetCopy();
}

export async function switchLockScreenFlight(on: boolean): Promise<void> {
  const status = await shellSetLockScreenFlight(on);
  showShell(status);
  if (status.lockScreenFlight !== on) throw new Error("The app didn’t change the flight on the Lock Screen.");
}

export async function removeOffline(): Promise<void> {
  if (inShell()) { showShell(await shellRemove()); return; }
  await remove();
  offline.failed = false;
  await refreshOffline();
}

export const askAboutOffline = (): boolean => offline.checked && offline.supported && !offline.setUp && !offline.damaged && !offline.declined;
