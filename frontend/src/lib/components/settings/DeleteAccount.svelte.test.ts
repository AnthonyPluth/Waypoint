// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", async (original) => ({ ...(await original<typeof import("$lib/api")>()), api: vi.fn() }));
vi.mock("$lib/driving-routes", () => ({ clearRouteCache: vi.fn() }));
vi.mock("$lib/map-snapshots", () => ({ clearSnapshots: vi.fn() }));
vi.mock("$lib/offline", () => ({ clearSaved: vi.fn() }));

import { api, ApiError, type Options } from "$lib/api";
import type { AccountDeletion } from "$lib/api-types";
import { anySaving } from "$lib/drafts.svelte";
import { clearRouteCache } from "$lib/driving-routes";
import { clearSnapshots } from "$lib/map-snapshots";
import { clearSaved } from "$lib/offline";
import DeleteAccount from "./DeleteAccount.svelte";
import { installAndroid } from "../../../test/fake-android";

const PATH = "/api/account/deletion";
const preview = (over: Partial<AccountDeletion> = {}): AccountDeletion =>
  ({ last_member: false, deleted_trips: [{ id: 3, name: "Lisbon in June" }], kept_trips: 2, deleted_bookings: 1, snapshot: "made-up-snapshot", ...over });
const DONE = { ok: true, revoked: true, redirect: "/auth/signed-out" };
const LOST = new ApiError("Can’t reach Waypoint. Check your connection and try again.", 0);
const refused = (message: string, status: number) => new ApiError(message, status, { error: message });

type Answer = unknown;
let previews: Answer[] = [];
let deletions: Answer[] = [];
const give = async (answer: Answer): Promise<unknown> => {
  if (answer instanceof Error) throw answer;
  return answer;
};
const asked = (method: string) => vi.mocked(api).mock.calls.filter(([, o]) => (o?.method ?? "GET") === method).map(([path, o]) => [path, o] as [string, Options]);

const place = { href: "" };
beforeEach(() => {
  place.href = "";
  vi.stubGlobal("location", place);
  previews = [preview()];
  deletions = [DONE];
  vi.mocked(clearSaved).mockReset().mockResolvedValue(undefined);
  vi.mocked(clearRouteCache).mockReset();
  vi.mocked(clearSnapshots).mockReset();
  vi.mocked(api).mockReset().mockImplementation((_path, o) => {
    const from = o?.method === "POST" ? deletions : previews;
    return give(from.length > 1 ? from.shift() : from[0]) as never;
  });
});
afterEach(() => { vi.unstubAllGlobals(); });

const user = userEvent.setup();
async function open(): Promise<HTMLElement> {
  render(DeleteAccount);
  await user.click(screen.getByRole("button", { name: "Delete account…" }));
  return screen.findByRole("alertdialog", { name: "Delete your account?" });
}
const press = (name: string) => user.click(screen.getByRole("button", { name }));
const said = () => screen.getByTestId("account-deletion").textContent?.replace(/\s+/g, " ").trim() ?? "";

describe("what goes and what stays", () => {
  it("checks first, with nothing to press but Cancel", async () => {
    previews = [new Promise(() => {})];
    await open();
    expect(said()).toBe("Checking what would be deleted…");
    expect(screen.getByRole("button", { name: "Delete my account" })).toBeDisabled();
    await press("Cancel");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(asked("POST")).toEqual([]);
  });

  it("names the trips that go, how to keep one, what stays for others, and what isn’t touched", async () => {
    const dialog = await open();
    await screen.findByText("Lisbon in June");
    expect(within(dialog).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Lisbon in June"]);
    expect(said()).toMatch(/^This can’t be undone\. It deletes your account and everything that’s only yours:/);
    expect(said()).toContain("your saved numbers, connected mailboxes and their emails, photo libraries, reminders and calendar feed. It signs you out on every device and disconnects your assistants.");
    expect(said()).toContain("This trip goes too, because no other member would see it without you:");
    expect(said()).toContain("To keep it, add another member to it first.");
    expect(said()).toContain("2 trips stay for the members who can see them, with you taken off. 1 booking on them was only yours and is deleted.");
    expect(said()).toContain("Backups already made aren’t changed, and neither is the account you sign in with.");
    expect(asked("POST")).toEqual([]);
  });

  it("cuts a long list short and counts the rest", async () => {
    previews = [preview({ deleted_trips: Array.from({ length: 8 }, (_, i) => ({ id: i, name: `Trip ${i + 1}` })), kept_trips: 1, deleted_bookings: 2 })];
    const dialog = await open();
    await screen.findByText("Trip 1");
    expect(within(dialog).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Trip 1", "Trip 2", "Trip 3", "Trip 4", "Trip 5", "and 3 more"]);
    expect(said()).toContain("These 8 trips go too, because no other member would see them without you:");
    expect(said()).toContain("To keep one, add another member to it first.");
    expect(said()).toContain("1 trip stays for the members who can see it, with you taken off. 2 bookings on it were only yours and are deleted.");
  });

  it("says nothing about trips to someone who has none", async () => {
    previews = [preview({ deleted_trips: [], kept_trips: 0, deleted_bookings: 0 })];
    const dialog = await open();
    await screen.findByText(/This can’t be undone/);
    expect(within(dialog).queryAllByRole("listitem")).toEqual([]);
    expect(said()).not.toMatch(/trip/);
  });

  it("tells the last member that everything goes", async () => {
    previews = [preview({ last_member: true, kept_trips: 0, deleted_bookings: 0 })];
    await open();
    await screen.findByText(/You’re the only member/);
    expect(said()).toMatch(/^This can’t be undone\. You’re the only member, so it deletes everything/);
    expect(said()).toContain("everything in this Waypoint: your account, every trip, the guests, all saved numbers");
    expect(said()).toContain("This trip goes:");
    expect(said()).toContain("To keep a trip, someone else has to sign in first and be added to it.");
    expect(said()).not.toContain("no other member would see");
    expect(said()).toContain("Backups already made aren’t changed");
  });

  it("offers no way to delete when it can’t say what goes, only to try again", async () => {
    previews = [LOST, preview()];
    await open();
    await screen.findByText(/couldn’t check what would be deleted, so nothing has been/);
    expect(said()).toContain("Can’t reach Waypoint.");
    expect(screen.queryByRole("button", { name: "Delete my account" })).toBeNull();
    await press("Try again");
    await screen.findByText("Lisbon in June");
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete my account" })).toBeEnabled());
    expect(asked("POST")).toEqual([]);
  });

  it("asks afresh each time it’s opened, and drops an answer to the time before", async () => {
    let late: (p: AccountDeletion) => void = () => {};
    previews = [new Promise<AccountDeletion>((r) => { late = r; }), preview({ deleted_trips: [{ id: 9, name: "Oslo, long weekend" }] })];
    await open();
    await press("Cancel");
    await waitFor(() => expect(document.body.style.pointerEvents).not.toBe("none"));
    await press("Delete account…");
    await screen.findByText("Oslo, long weekend");
    late(preview());
    await new Promise((r) => setTimeout(r));
    expect(screen.queryByText("Lisbon in June")).toBeNull();
  });
});

describe("deleting", () => {
  it("sends the confirmation with what was shown, as the session’s last request, and can’t be closed meanwhile", async () => {
    let finish: (r: typeof DONE) => void = () => {};
    deletions = [new Promise((r) => { finish = r; })];
    await open();
    await screen.findByText("Lisbon in June");
    expect(anySaving()).toBe(false);
    await press("Delete my account");
    expect(screen.getByRole("button", { name: "Deleting…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(anySaving()).toBe(true);
    await user.keyboard("{Escape}");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(asked("POST")).toEqual([[PATH, { method: "POST", body: { confirm: true, snapshot: "made-up-snapshot" }, last: true, timeout: 60_000 }]]);
    expect(clearSaved).not.toHaveBeenCalled();
    finish(DONE);
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
  });

  it("clears this device and says it’s done before leaving", async () => {
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
    expect(said()).toBe("Your account and everything that was only yours are gone from this Waypoint.");
    expect(clearRouteCache).toHaveBeenCalledOnce();
    expect(clearSnapshots).toHaveBeenCalledOnce();
    expect(clearSaved).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Done" })).toHaveFocus());
    expect(place.href).toBe("");
    expect(anySaving()).toBe(true);
    await press("Done");
    await waitFor(() => expect(place.href).toBe("/auth/signed-out"));
    expect(screen.getByRole("alertdialog", { name: "Your account is deleted" })).toBeInTheDocument();
  });

  it("goes where the server says, from Escape too", async () => {
    deletions = [{ ...DONE, redirect: "https://idp.example.com/end" }];
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(place.href).toBe("https://idp.example.com/end"));
  });

  it("ends the iPhone app’s session instead of opening a page", async () => {
    const postMessage = vi.fn();
    vi.stubGlobal("webkit", { messageHandlers: { waypointUnauthorized: { postMessage } } });
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
    expect(postMessage).not.toHaveBeenCalled();
    await press("Done");
    await waitFor(() => expect(postMessage).toHaveBeenCalledExactlyOnceWith({ status: 401, path: "/api/account" }));
    expect(place.href).toBe("");
  });

  it("ends the Android app’s session instead of opening a page", async () => {
    const android = installAndroid();
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
    expect(android.posts).toEqual([]);
    await press("Done");
    await waitFor(() => expect(android.posts).toEqual([{ type: "unauthorized", status: 401, path: "/api/account" }]));
    expect(place.href).toBe("");
  });

  it("says everything is gone after the last member", async () => {
    previews = [preview({ last_member: true })];
    await open();
    await screen.findByText(/You’re the only member/);
    await press("Delete my account");
    await screen.findByText("Everything in this Waypoint is gone.");
  });

  it("says where to end Google’s access when Waypoint couldn’t", async () => {
    deletions = [{ ...DONE, revoked: false }];
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByText(/couldn’t tell Google to end its access to your Gmail/);
    expect(screen.getByRole("link", { name: "myaccount.google.com/permissions" })).toHaveAttribute("href", "https://myaccount.google.com/permissions");
  });

  it("says so when this device keeps its saved trips", async () => {
    vi.mocked(clearSaved).mockRejectedValue(new Error("blocked"));
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByText(/The trips saved on this device couldn’t be removed/);
    await press("Done");
    await waitFor(() => expect(place.href).toBe("/auth/signed-out"));
  });
});

describe("when it fails", () => {
  it("says nothing was deleted, keeps you signed in and lets you try again", async () => {
    deletions = [refused("Waypoint is busy saving something else. Try again in a few seconds.", 503), DONE];
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was deleted. Waypoint is busy saving something else. Try again in a few seconds.");
    expect(screen.getByText("Lisbon in June")).toBeInTheDocument();
    expect(clearSaved).not.toHaveBeenCalled();
    expect(place.href).toBe("");
    expect(anySaving()).toBe(false);
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete my account" })).toHaveFocus());
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
  });

  it("shows what goes now when something changed, and sends the new confirmation", async () => {
    previews = [preview(), preview({ deleted_trips: [{ id: 9, name: "Oslo, long weekend" }], snapshot: "newer-snapshot" })];
    deletions = [refused("Something changed since you opened this, so nothing was deleted. Check what goes and try again.", 409), DONE];
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByText("Oslo, long weekend");
    expect(screen.getByRole("alert")).toHaveTextContent("Something changed since you opened this, so nothing was deleted.");
    expect(screen.queryByText("Lisbon in June")).toBeNull();
    await press("Delete my account");
    await screen.findByRole("alertdialog", { name: "Your account is deleted" });
    expect(asked("POST").map(([, o]) => o.body)).toEqual([{ confirm: true, snapshot: "made-up-snapshot" }, { confirm: true, snapshot: "newer-snapshot" }]);
  });

  for (const [what, err] of [["the connection drops", LOST], ["a proxy answers for it", new ApiError("Waypoint is restarting or unreachable. Try again in a moment.", 502)]] as const) {
    it(`doesn’t claim to know when ${what}, and finds out`, async () => {
      previews = [preview(), LOST, new ApiError("Your session expired. Sign in again to keep going.", 401)];
      deletions = [err];
      await open();
      await screen.findByText("Lisbon in June");
      await press("Delete my account");
      await screen.findByText(/your account may already be deleted/);
      expect(screen.queryByRole("button", { name: "Delete my account" })).toBeNull();
      await press("Check again");
      expect(await screen.findByRole("alert")).toHaveTextContent("Can’t reach Waypoint.");
      await press("Check again");
      await screen.findByRole("alertdialog", { name: "Your account is deleted" });
      expect(said()).toContain("If you had connected Gmail, check that Google ended Waypoint’s access.");
      expect(clearSaved).toHaveBeenCalledOnce();
      expect(asked("GET").at(-1)).toEqual([PATH, { background: true, timeout: 20_000 }]);
      await press("Done");
      await waitFor(() => expect(place.href).toBe("/auth/signed-out"));
    });
  }

  it("says the account is still here when the deletion never arrived", async () => {
    previews = [preview()];
    deletions = [LOST];
    await open();
    await screen.findByText("Lisbon in June");
    await press("Delete my account");
    await screen.findByText(/your account may already be deleted/);
    await press("Check again");
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was deleted: your account is still here.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete my account" })).toBeEnabled());
    expect(clearSaved).not.toHaveBeenCalled();
  });
});
