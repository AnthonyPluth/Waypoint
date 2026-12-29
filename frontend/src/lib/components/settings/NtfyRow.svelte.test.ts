// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ api: vi.fn(), newPage: vi.fn(), signInUrl: () => "/auth/login" }));
vi.mock("svelte-sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), warning: vi.fn() }) }));

import { api } from "$lib/api";
import type { NtfyDestination, Reminders } from "$lib/api-types";
import { toast } from "svelte-sonner";
import { problemText, randomTopic } from "./NtfyRow.svelte";
import RemindersSection from "./RemindersSection.svelte";

const reminders = (ntfy: NtfyDestination | null): Reminders => ({ public_key: "BAUQ", check_in: true, day_of: true, review: true, lounge: true, devices: [], ntfy, feed: true });
const destination = (extra: Partial<NtfyDestination> = {}): NtfyDestination => ({ server: "https://ntfy.sh", topic: "waypoint-madeuptopic", has_token: false, details: false, problem: null, ...extra });

let answer: (method: string, body: unknown) => unknown;
const show = (ntfy: NtfyDestination | null) => {
  vi.mocked(api).mockImplementation(async (path: string, opts?: { method?: string; body?: unknown }) =>
    (path === "/api/reminders" ? reminders(ntfy) : answer(opts?.method ?? "GET", opts?.body)) as never);
  render(RemindersSection);
};
const posted = () => vi.mocked(api).mock.calls.filter(([path, opts]) => path === "/api/reminders/ntfy" && opts?.method === "POST").map(([, opts]) => opts?.body);
const row = () => screen.findByTestId("ntfy");

beforeEach(() => {
  vi.mocked(api).mockReset(); vi.mocked(toast.success).mockReset(); vi.mocked(toast.error).mockReset();
  answer = (_method, body) => destination(body as Partial<NtfyDestination>);
});

describe("a new topic", () => {
  it("is hard to guess, easy to type and one ntfy takes", () => {
    const made = Array.from({ length: 200 }, randomTopic);
    made.forEach((topic) => expect(topic).toMatch(/^waypoint-[a-km-np-z2-9]{20}$/));
    expect(new Set(made).size).toBe(200);
  });
});

describe("Settings → Alerts through ntfy", () => {
  it("sits after this device’s notifications and before the calendar feed", async () => {
    show(null);
    const mine = await row();
    expect(mine).toHaveTextContent("Get the same alerts in the ntfy app, from ntfy.sh or a server you run.");
    expect(screen.getByText("Notifications on this device").compareDocumentPosition(mine)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(mine.compareDocumentPosition(screen.getByTestId("calendar-feed"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("starts from ntfy.sh, a random topic and no trip details, and saves what was entered", async () => {
    show(null);
    await userEvent.click(await screen.findByRole("button", { name: "Set up ntfy alerts" }));
    expect(screen.getByLabelText("Server address")).toHaveValue("https://ntfy.sh");
    expect(screen.getByLabelText("Server address")).toHaveFocus();
    const topic = (screen.getByLabelText(/^Topic/) as HTMLInputElement).value;
    expect(topic).toMatch(/^waypoint-.{20}$/);
    expect(screen.getByLabelText(/^Access token/)).toHaveValue("");
    expect(screen.getByRole("checkbox", { name: /Include trip details/ })).not.toBeChecked();
    expect(screen.queryByRole("checkbox", { name: "Remove the saved token" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    expect(posted()).toEqual([{ server: "https://ntfy.sh", topic, details: false }]);
    expect(await row()).toHaveTextContent(`ntfy.sh · ${topic}`);
    expect(toast.success).toHaveBeenCalledWith("Saved. Look for the test alert in the ntfy app.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit ntfy alerts" })).toHaveFocus());
  });

  it("sends a server of one’s own, a token and trip details when they are entered", async () => {
    show(null);
    await userEvent.click(await screen.findByRole("button", { name: "Set up ntfy alerts" }));
    const fill = async (label: string | RegExp, text: string) => { await userEvent.clear(screen.getByLabelText(label)); await userEvent.type(screen.getByLabelText(label), text); };
    await fill("Server address", " http://ntfy.lan:8080 ");
    await fill(/^Topic/, "made-up-topic");
    await fill(/^Access token/, "tk_madeup");
    await userEvent.click(screen.getByRole("checkbox", { name: /Include trip details/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    expect(posted()).toEqual([{ server: "http://ntfy.lan:8080", topic: "made-up-topic", details: true, token: "tk_madeup" }]);
    expect(await row()).toHaveTextContent("ntfy.lan:8080 · made-up-topic");
  });

  it("keeps the form and what was typed when the test doesn’t get through, and says why", async () => {
    answer = () => { throw new Error("Waypoint couldn’t reach that ntfy server, so nothing was saved. Check the address."); };
    show(null);
    await userEvent.click(await screen.findByRole("button", { name: "Set up ntfy alerts" }));
    const topic = (screen.getByLabelText(/^Topic/) as HTMLInputElement).value;
    await userEvent.type(screen.getByLabelText(/^Access token/), "tk_madeup");
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Waypoint couldn’t reach that ntfy server, so nothing was saved. Check the address.");
    expect(screen.getByLabelText(/^Topic/)).toHaveValue(topic);
    expect(screen.getByLabelText(/^Access token/)).toHaveValue("tk_madeup");
    expect(screen.getByRole("button", { name: "Save and send a test" })).toBeEnabled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("can’t be sent twice while the test is on its way", async () => {
    let finish: (made: NtfyDestination) => void = () => {};
    answer = () => new Promise<NtfyDestination>((resolve) => (finish = resolve));
    show(null);
    await userEvent.click(await screen.findByRole("button", { name: "Set up ntfy alerts" }));
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    expect(screen.getByRole("button", { name: "Sending a test…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    finish(destination());
    expect(await row()).toHaveTextContent("ntfy.sh · waypoint-madeuptopic");
  });

  it("drops what was typed on Cancel, and changes nothing", async () => {
    show(destination({ has_token: true }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit ntfy alerts" }));
    await userEvent.type(screen.getByLabelText(/^Topic/), "-changed");
    await userEvent.type(screen.getByLabelText(/^Access token/), "tk_madeup");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await row()).toHaveTextContent("ntfy.sh · waypoint-madeuptopic");
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit ntfy alerts" })).toHaveFocus());
    await userEvent.click(screen.getByRole("button", { name: "Edit ntfy alerts" }));
    expect(screen.getByLabelText(/^Topic/)).toHaveValue("waypoint-madeuptopic");
    expect(screen.getByLabelText(/^Access token/)).toHaveValue("");
    expect(posted()).toEqual([]);
  });

  it("keeps a saved token by not sending one, and can remove it", async () => {
    show(destination({ has_token: true, details: true }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit ntfy alerts" }));
    expect(screen.getByText("A token is saved. Leave this empty to keep it.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Include trip details/ })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit ntfy alerts" }));
    expect(posted()).toEqual([{ server: "https://ntfy.sh", topic: "waypoint-madeuptopic", details: true }]);
  });

  it("removes a saved token only when asked, and a typed one wins", async () => {
    answer = (_method, body) => destination({ ...(body as Partial<NtfyDestination>), has_token: true });
    show(destination({ has_token: true }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit ntfy alerts" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Remove the saved token" }));
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit ntfy alerts" }));
    expect(screen.getByRole("checkbox", { name: "Remove the saved token" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "Remove the saved token" }));
    await userEvent.type(screen.getByLabelText(/^Access token/), "tk_new");
    await userEvent.click(screen.getByRole("button", { name: "Save and send a test" }));
    await row();
    expect(posted().map((body) => (body as { token?: string }).token)).toEqual(["", "tk_new"]);
  });

  it("says why the last alert didn’t get through, for each kind", async () => {
    show(destination({ problem: "refused" }));
    expect(await row()).toHaveTextContent("The last alert didn’t get through: ntfy refused the access token or the topic.");
    for (const kind of ["unreachable", "refused", "limited", "failed"] as const) expect(problemText(kind)).toMatch(/^The last alert didn’t get through: .+\.$/);
  });

  it("says when the topic or token can’t be unlocked, and asks for the topic again", async () => {
    show(destination({ topic: null, has_token: true, problem: "locked" }));
    expect(await row()).toHaveTextContent("Waypoint can’t unlock the topic or the access token any more, so nothing is sent. Edit to enter them again.");
    await userEvent.click(screen.getByRole("button", { name: "Edit ntfy alerts" }));
    expect(screen.getByLabelText(/^Topic/)).toHaveValue("");
  });

  it("is turned off after a question, and offers to set it up again", async () => {
    show(destination());
    await userEvent.click(await screen.findByRole("button", { name: "Turn off ntfy alerts" }));
    const asked = await screen.findByRole("dialog", { name: "Turn ntfy alerts off?" });
    expect(asked).toHaveTextContent("Waypoint forgets the topic and the access token");
    expect(api).toHaveBeenCalledTimes(1);
    await userEvent.click(within(asked).getByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("button", { name: "Set up ntfy alerts" })).toBeInTheDocument();
    expect(api).toHaveBeenLastCalledWith("/api/reminders/ntfy", expect.objectContaining({ method: "DELETE" }));
  });

  it("stays on when it couldn’t be turned off", async () => {
    answer = () => { throw new Error("Couldn’t turn ntfy alerts off"); };
    show(destination());
    await userEvent.click(await screen.findByRole("button", { name: "Turn off ntfy alerts" }));
    await userEvent.click(within(await screen.findByRole("dialog", { name: "Turn ntfy alerts off?" })).getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn’t turn ntfy alerts off"));
    expect(screen.getByTestId("ntfy")).toHaveTextContent("ntfy.sh · waypoint-madeuptopic");
  });
});
