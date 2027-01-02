// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent, { PointerEventsCheckLevel } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

import { toast } from "svelte-sonner";
import { ignoreFailure } from "$lib/act";
import { api } from "$lib/api";
import { app } from "$lib/app.svelte";
import { type FakePhone, installPhone } from "../../../test/fake-shell";
import { state } from "../../../test/fixtures";
import DataSection from "./DataSection.svelte";

const user = userEvent.setup({ pointerEventsCheck: PointerEventsCheckLevel.Never });
const PASSWORD = " Zoë’s 🐶 horse ";
const LINE = `waypoint-password ${encodeURIComponent(PASSWORD)}\n`;
const LOCKED = "loyalty and Known Traveler numbers, gate codes and saved emails";
const WRONG = "That password doesn’t open this backup. Nothing was changed.";
const inspected = { created: "2027-01-02T10:00:00Z", source: "postgres", counts: { users: 2, total: 30 }, current: { users: 1, total: 4 }, database: "postgres" };
const locked = { ...inspected, needs_password: true };
const done = { ok: true, created: inspected.created, source: "postgres", counts: {}, safety_copy: "/data/waypoint-before-restore.json.gz", unreadable_secrets: [] as string[] };

const file = () => new File(["the backup"], "waypoint-backup-2027-01-02.json.gz", { type: "application/gzip" });
const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name);
const bodies = () => vi.mocked(api).mock.calls.filter(([path]) => path === "/api/restore").map(([, options]) => options!.body as Blob);
const text = (blob: Blob) => new Promise<string>((resolve) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result));
  reader.readAsText(blob);
});

let onPhone = false;
const here = (extra: Parameters<typeof state>[0] = {}) => state({ ...(onPhone ? { on_phone: true } : {}), ...extra });
const runsOn = (phone: boolean) => { onPhone = phone; app.state = here(); };

function answers(contents: object, restore: () => unknown = () => done) {
  vi.mocked(api).mockImplementation(async (path: string) => (path === "/api/backup/inspect" ? contents : path === "/api/restore" ? restore() : here()) as never);
}

async function chosen(contents: object, restore?: () => unknown) {
  answers(contents, restore);
  const { container } = render(DataSection);
  await user.upload(container.querySelector<HTMLInputElement>("input[type=file]")!, file());
  await screen.findByTestId("backup-summary");
}

async function confirm() {
  await user.type(await screen.findByLabelText(/to confirm/), "RESTORE");
  await user.click(screen.getByRole("button", { name: "Restore" }));
}

beforeEach(() => { vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); vi.mocked(toast.error).mockReset(); runsOn(false); });
afterEach(async () => {
  const dismiss = screen.queryByRole("button", { name: "Dismiss" });
  if (dismiss) await user.click(dismiss);
  app.state = null;
  vi.unstubAllGlobals();
});

describe("a backup saved on the phone", () => {
  let phone: FakePhone;

  beforeEach(() => {
    runsOn(true);
    vi.mocked(api).mockResolvedValue(here() as never);
    phone = installPhone();
    phone.reply = { version: 1, saved: true };
  });

  async function filled(password: string, again = password) {
    render(DataSection);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    if (password) await user.type(field("Password"), password);
    if (again) await user.type(field("Password again"), again);
  }

  it("offers no download and says who can read the file and that none was saved", () => {
    render(DataSection);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("No backup saved yet. Anyone who has the file can read your trips, so keep it private.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Postgres|secret key|download/i);
  });

  it("asks for a new password twice, says what it is for and starts in the first field", async () => {
    await filled("");
    expect(field("Password")).toHaveFocus();
    for (const name of ["Password", "Password again"]) {
      expect(field(name)).toHaveAttribute("type", "password");
      expect(field(name)).toHaveAttribute("autocomplete", "new-password");
    }
    expect(field("Password")).toHaveAccessibleDescription(`A password locks the ${LOCKED} in the file: if you forget it, your trips come back without them.`);
  });

  it.each([
    ["", "", "Use at least 8 characters.", "Password"],
    ["1234567", "1234567", "Use at least 8 characters.", "Password"],
    ["🐶🐶🐶🐶🐶🐶🐶", "🐶🐶🐶🐶🐶🐶🐶", "Use at least 8 characters.", "Password"],
    ["x".repeat(201), "x".repeat(201), "Use at most 200 characters.", "Password"],
    ["long enough", "long enough ", "The passwords don’t match.", "Password again"],
    ["long enough", "", "The passwords don’t match.", "Password again"],
  ])("refuses %j and %j", async (password, again, says, wrong) => {
    await filled("");
    await user.click(field("Password"));
    await user.paste(password);
    await user.click(field("Password again"));
    await user.paste(again);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect(screen.getByRole("alert")).toHaveTextContent(says);
    expect(field(wrong)).toHaveFocus();
    expect(field(wrong)).toBeInvalid();
    expect(phone.posts).toEqual([]);
  });

  it("hands the password to the app as typed, never to the server, and forgets it once saved", async () => {
    app.state = here({ last_backup: null });
    vi.mocked(api).mockResolvedValue(here({ last_backup: "2020-03-04T10:00:00" }) as never);
    await filled(PASSWORD);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect(await screen.findByText(/Last backup Mar 4, 2020\./)).toBeInTheDocument();
    expect(phone.posts).toEqual([{ type: "saveBackup", password: PASSWORD }]);
    expect(toast.success).toHaveBeenCalledWith("Backup saved");
    expect(JSON.stringify(vi.mocked(api).mock.calls)).not.toContain("horse");
    await waitFor(() => expect(screen.getByRole("button", { name: "Save backup" })).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect([field("Password").value, field("Password again").value]).toEqual(["", ""]);
  });

  it("still says it was saved when the page can’t be refreshed afterwards", async () => {
    vi.mocked(api).mockRejectedValue(new Error("no answer"));
    await filled(PASSWORD);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    await waitFor(() => expect(api).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole("button", { name: "Save backup" })).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect(field("Password")).toHaveFocus();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(vi.mocked(toast.success).mock.calls).toEqual([["Backup saved"]]);
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("closes without a word when the person closes the share sheet", async () => {
    phone.reply = { version: 1, saved: false };
    await filled(PASSWORD);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    await waitFor(() => expect(screen.queryByLabelText("Password")).toBeNull());
    expect(toast.success).not.toHaveBeenCalled();
    expect(api).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says when it couldn’t be saved, in the page and without the app’s own words, and can be tried again", async () => {
    await filled(PASSWORD);
    const refused = Promise.reject(new Error("backup: server/phone.py:12"));
    refused.catch(ignoreFailure);
    for (const reply of [refused, null]) {
      phone.reply = reply;
      await user.click(screen.getByRole("button", { name: "Save backup" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/^The backup couldn’t be saved\. Try again\.$/);
    }
    expect(toast.error).not.toHaveBeenCalled();
    phone.reply = { version: 1, saved: true };
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Backup saved"));
  });

  it("can’t be sent twice or closed while the share sheet is open, and Cancel forgets what was typed", async () => {
    let answer: (reply: unknown) => void = () => {};
    phone.reply = new Promise((resolve) => { answer = resolve; });
    await filled(PASSWORD);
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    answer({ version: 1, saved: false });
    await user.click(await screen.findByRole("button", { name: "Save backup" }));
    await user.type(field("Password"), "typed and left");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "Save backup" }));
    expect(field("Password").value).toBe("");
  });
});

describe.each([["the phone", true], ["a server", false]])("a backup with a password, restored on %s", (_, phone) => {
  beforeEach(() => runsOn(phone));

  it("asks for it once, sends it before the file and keeps it nowhere", async () => {
    await chosen(locked);
    expect(screen.getAllByRole("button", { name: /^Restore/ }).map((b) => b.textContent)).toEqual(["Restore…", "Restore without the password…"]);
    const password = field("The backup’s password");
    expect(password).toHaveAttribute("type", "password");
    expect(password).toHaveAttribute("autocomplete", "current-password");
    expect(password).toHaveAccessibleDescription(`Its ${LOCKED} are locked with a password.`);
    await user.type(password, PASSWORD);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    expect(screen.queryByText(/Without its password/)).toBeNull();
    await confirm();
    expect(await screen.findByText(/^Restored the backup from/)).toBeInTheDocument();
    expect(await Promise.all(bodies().map(text))).toEqual([`${LINE}the backup`]);
    expect(vi.mocked(api).mock.calls.map(([path]) => path).join()).not.toMatch(/horse|password/);
    expect(screen.queryByLabelText("The backup’s password")).toBeNull();
    expect(screen.queryByTestId("backup-summary")).toBeNull();
    expect(screen.getByRole("button", { name: "Restore…" })).toBeDisabled();
    expect(field("Restore from a file").value).toBe("");
    await waitFor(() => expect(field("Restore from a file")).toHaveFocus());
    expect(screen.queryByText(/can’t be read/)).toBeNull();
  });

  it("closes the question once restored even when the page can’t be refreshed afterwards, and says so", async () => {
    await chosen(locked);
    vi.mocked(api).mockImplementation(async (path: string) => { if (path === "/api/restore") return done as never; throw new Error("no answer"); });
    await user.type(field("The backup’s password"), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    await confirm();
    await waitFor(() => expect(screen.queryByLabelText(/to confirm/)).toBeNull());
    expect(screen.getByText(/^Restored the backup from/)).toBeInTheDocument();
    expect(toast.success).toHaveBeenCalledWith("Restored");
    expect(toast.error).toHaveBeenCalledWith("no answer");
    expect(bodies()).toHaveLength(1);
  });

  it("wants a password or a choice to go on without", async () => {
    await chosen(locked);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter the password, or restore without it.");
    expect(field("The backup’s password")).toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says when it is wrong, back in the field in the middle of the screen, and takes another", async () => {
    let tries = 0;
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    await chosen(locked, () => { if (tries++ === 0) throw Object.assign(new Error(WRONG), { status: 400, data: { about_password: true } }); return done; });
    await user.type(field("The backup’s password"), "not this one");
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    await confirm();
    expect(await screen.findByRole("alert")).toHaveTextContent(WRONG);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(field("The backup’s password")).toHaveFocus());
    expect(field("The backup’s password").value).toBe("");
    expect(scroll).toHaveBeenCalledWith({ block: "center" });
    expect(scroll.mock.contexts).toContain(field("The backup’s password"));
    expect(toast.error).not.toHaveBeenCalled();
    expect(screen.queryByText(/^Restored/)).toBeNull();
    await user.type(field("The backup’s password"), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    await confirm();
    expect(await screen.findByText(/^Restored the backup from/)).toBeInTheDocument();
    expect(screen.queryByText(WRONG)).toBeNull();
  });

  it("goes on without it, sends only the file and says what can’t be read", async () => {
    await chosen(locked, () => ({ ...done, unreadable_secrets: ["loyalty_ids"] }));
    await user.type(field("The backup’s password"), "half a pass");
    await user.click(screen.getByRole("button", { name: "Restore without the password…" }));
    expect(await screen.findByText(`Without its password, its ${LOCKED} can’t be read.`)).toBeInTheDocument();
    await confirm();
    expect(await screen.findByText(`Its ${LOCKED} can’t be read without its password. Restore it again with the password, or enter the numbers again on People.`)).toBeInTheDocument();
    expect(await Promise.all(bodies().map(text))).toEqual(["the backup"]);
    expect(screen.queryByText(/WAYPOINT_SECRET_KEY_OLD/)).toBeNull();
  });

  it("keeps any other failure in the question, as for every file", async () => {
    await chosen(locked, () => { throw Object.assign(new Error("Waypoint is busy."), { status: 503, data: {} }); });
    await user.type(field("The backup’s password"), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    await confirm();
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Waypoint is busy."));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("a backup without a password", () => {
  it.each([true, false])("asks for none (on the phone: %s)", async (phone) => {
    runsOn(phone);
    await chosen(inspected);
    expect(screen.queryByLabelText("The backup’s password")).toBeNull();
    expect(screen.getByRole("button", { name: "Restore…" })).toBeEnabled();
  });

  it("speaks of this iPhone on the phone", async () => {
    runsOn(true);
    await chosen(inspected, () => ({ ...done, unreadable_secrets: ["mailboxes", "loyalty_ids"] }));
    expect(screen.getByTestId("backup-summary")).toHaveTextContent(/^Backup from [^(]+: 32 rows\./);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    expect(await screen.findByText(/This replaces everything on this iPhone \(currently 5 rows\)/)).toBeInTheDocument();
    expect(screen.getByText("Waypoint first keeps a copy of what’s here now on this iPhone.")).toBeInTheDocument();
    await confirm();
    expect(await screen.findByText("A copy of what was here before is kept on this iPhone.")).toBeInTheDocument();
    expect(screen.getByText(`Its ${LOCKED} can’t be read here, because only the Waypoint that made the backup has the key to them. Enter the numbers again on People.`)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Postgres|WAYPOINT_SECRET_KEY|\/data\//);
    expect(await Promise.all(bodies().map(text))).toEqual(["the backup"]);
  });

  it("reads on a server exactly as it did", async () => {
    await chosen(inspected, () => ({ ...done, unreadable_secrets: ["loyalty_ids"] }));
    expect(screen.getByRole("link", { name: "Download backup" })).toHaveAttribute("href", "/api/backup");
    expect(screen.getByTestId("backup-summary")).toHaveTextContent("(Postgres): 32 rows.");
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    expect(await screen.findByText(/This replaces everything in this Waypoint \(currently 5 rows\) with the backup\. It can’t be undone\./)).toBeInTheDocument();
    expect(screen.getByText("Waypoint first saves a copy of what’s here now in its data folder.")).toBeInTheDocument();
    await confirm();
    expect(await screen.findByText("/data/waypoint-before-restore.json.gz")).toBeInTheDocument();
    expect(screen.getByText(/1 saved secret can’t be read with this Waypoint’s secret key/)).toBeInTheDocument();
    expect(screen.getByTestId("backup-summary")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restore…" })).toBeEnabled();
  });
});
