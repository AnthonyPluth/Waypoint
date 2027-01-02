// @vitest-environment jsdom
import { render, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./contract", () => ({ apiCall: vi.fn() }));

import type { SharedOnPhone, SharedToReview } from "./api-types";
import { app, route } from "./app.svelte";
import { apiCall } from "./contract";
import { navFor, pageFor } from "./nav";
import { forgetShare, openShare, type SharedEmail } from "./shared-email.svelte";
import Harness from "./components/ui/discard-dialog/DraftHarness.test.svelte";
import { holdOn, leaveShare, listenForShares, readAgain, SHARE_EVENT, showShare, skipsSettled, takePendingShare, WAITING_EVENT, whenLeft } from "./sharing";
import { installPhone, type FakePhone } from "../test/fake-shell";
import { state } from "../test/fixtures";

const BODY = { kind: "text" as const, id: "made-up-share", text: "Your flight" };
const found = (extra: Partial<SharedOnPhone> = {}): SharedOnPhone => ({ item_id: 5, suggestions: [], suggestion_error: null, says: null, left_out: 0, try_again: true, in_parts: false, segments: [], matches: 0, email: { subject: null, sender_domain: null, received: null, text: "Your flight", html: null, truncated: false, images: [] }, ...extra });
const reply = (extra: Partial<SharedToReview> = {}): SharedToReview => ({ ok: true, bookings: 0, review: 1, attached: false, on_phone: found(), ...extra });
let calls: [string, unknown, unknown][];
let shares: (SharedToReview | Error | Promise<SharedToReview>)[];
let phone: FakePhone;
const sent = (method: string) => calls.filter(([, m]) => m === method);
const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };

beforeEach(() => {
  calls = [];
  shares = [reply()];
  vi.mocked(apiCall).mockReset().mockImplementation((async (path: string, opts?: { method?: string; body?: unknown }) => {
    calls.push([path, opts?.method, opts?.body]);
    if (path === "/api/state") return state({ on_phone: true });
    if (path === "/api/review/share") { const next = shares.shift(); if (next instanceof Error) throw next; return await next; }
    return { ok: true };
  }) as never);
  app.state = state({ on_phone: true });
  location.hash = "#upcoming";
  route.page = "upcoming";
  phone = installPhone();
});
afterEach(() => { const share = openShare(); if (share) forgetShare(share); app.state = null; vi.unstubAllGlobals(); });

describe("showing a shared email", () => {
  it("sends it at once and opens its page while it is read, lit as Review", async () => {
    let finish = (_: SharedToReview) => {};
    shares = [new Promise<SharedToReview>((ok) => { finish = ok; })];
    showShare(BODY);
    expect(sent("POST")).toEqual([["/api/review/share", "POST", BODY]]);
    expect(location.hash).toBe("#shared");
    expect([pageFor("shared"), navFor("shared"), openShare()?.outcome.state]).toEqual(["shared", "review", "reading"]);
    finish(reply({ bookings: 1 }));
    await settle();
    expect(openShare()?.outcome).toEqual({ state: "read", bookings: 1, found: found() });
  });

  it("waits for a save that is running, reading the email meanwhile, then opens with what was found or went wrong", async () => {
    for (const [next, state] of [[reply(), "read"], [new Error("Waypoint was closed."), "failed"]] as const) {
      shares = [next];
      location.hash = "#people";
      const page = render(Harness, { saving: true });
      showShare(BODY);
      await settle();
      expect([location.hash, openShare(), sent("POST").length]).toEqual(["#people", null, 1]);
      await page.rerender({ saving: false });
      await waitFor(() => expect(location.hash).toBe("#shared"));
      expect(openShare()?.outcome.state).toBe(state);
      forgetShare(openShare() as SharedEmail);
      page.unmount();
      calls = [];
    }
  });

  it("does nothing for a person with a server: no page, no request, whatever asks", async () => {
    app.state = state();
    showShare(BODY);
    phone.reply = { version: 1, share: BODY };
    await takePendingShare();
    location.hash = "#shared";
    expect(calls).toEqual([]);
    expect(phone.posts).toEqual([]);
    expect([openShare(), pageFor("shared"), navFor("shared")]).toEqual([null, "upcoming", "upcoming"]);
  });

  it("goes to Review instead when the reply has no on_phone", async () => {
    shares = [{ ok: true, bookings: 0, review: 1, attached: false }];
    showShare(BODY);
    await settle();
    expect([openShare(), location.hash]).toEqual([null, "#review"]);
  });

  it("says what went wrong when the email couldn't be sent", async () => {
    shares = [new Error("Waypoint was closed while it read this email.")];
    showShare(BODY);
    await settle();
    expect(openShare()?.outcome).toEqual({ state: "failed", message: "Waypoint was closed while it read this email." });
  });
});

describe("reading it again", () => {
  it("asks anew, then takes the first try off Review", async () => {
    showShare(BODY);
    await settle();
    shares = [reply({ on_phone: found({ item_id: 6 }) })];
    const share = openShare();
    if (share) await readAgain(share);
    expect(calls.filter(([p]) => p !== "/api/state").slice(1)).toEqual([["/api/review/share", "POST", { ...BODY, id: undefined }], ["/api/review/5?only=1", "DELETE", undefined]]);
    expect(share?.item).toBe(6);
  });

  it("keeps the first try in Review when the second couldn't be sent", async () => {
    showShare(BODY);
    await settle();
    shares = [new Error("No")];
    const share = openShare();
    if (share) await readAgain(share);
    expect(sent("DELETE")).toEqual([]);
    expect(share?.outcome.state).toBe("failed");
  });
});

describe("the share the app hands over", () => {
  it("is asked for once at the start and again each time the app says there is one", async () => {
    phone.reply = { version: 1, share: null };
    const stop = listenForShares();
    await settle();
    expect(openShare()).toBeNull();
    phone.reply = { version: 1, share: BODY };
    window.dispatchEvent(new Event(SHARE_EVENT));
    await settle();
    expect(openShare()?.body).toEqual(BODY);
    stop();
    window.dispatchEvent(new Event(SHARE_EVENT));
    expect(phone.posts).toEqual([{ type: "pendingShare" }, { type: "pendingShare" }]);
  });

  it("is ignored when the app can't answer, and never asked for in a browser", async () => {
    phone.reply = { version: 2 };
    await takePendingShare();
    vi.unstubAllGlobals();
    listenForShares()();
    expect([openShare(), calls]).toEqual([null, []]);
  });
});

describe("several shared emails", () => {
  const SECOND = { kind: "text" as const, id: "another-share", text: "Your hotel" };
  const waits = () => { phone.reply = { version: 1, share: SECOND }; };
  const current = () => openShare() as SharedEmail;
  let stop = () => {};
  beforeEach(async () => {
    shares = [reply(), reply()];
    phone.reply = { version: 1, share: BODY };
    stop = listenForShares();
    await settle();
    waits();
  });
  afterEach(() => stop());

  it("keeps the one that isn't decided when the app comes to the front, and shows the next once it is left", async () => {
    window.dispatchEvent(new Event(WAITING_EVENT));
    await settle();
    expect([openShare()?.body, phone.posts.length]).toEqual([BODY, 1]);
    leaveShare(current());
    await settle();
    expect(openShare()?.body).toEqual(SECOND);
    expect(location.hash).toBe("#shared");
    leaveShare(current());
    await settle();
    expect([openShare(), sent("POST").length]).toEqual([null, 2]);
  });

  it.each([["is decided", () => { current().decided = true; }], ["couldn't be read", () => { current().outcome = { state: "failed", message: "No" }; }]])("shows the next when the app comes to the front and the one before %s", async (_, finish) => {
    finish();
    window.dispatchEvent(new Event(WAITING_EVENT));
    await settle();
    expect(openShare()?.body).toEqual(SECOND);
  });

  it("asks again when one that was left while it was read has its answer, and only then if the app had nothing to give before", async () => {
    let finish = (_: SharedToReview) => {};
    shares = [new Promise<SharedToReview>((ok) => { finish = ok; }), reply()];
    phone.reply = { version: 1, share: null };
    const again = readAgain(current());
    leaveShare(current());
    await settle();
    expect(openShare()).toBeNull();
    waits();
    finish(reply());
    await again;
    await settle();
    expect(openShare()?.body).toEqual(SECOND);
  });

  it("doesn't take the place of another that is open when one that was left has its answer", async () => {
    const first = current();
    first.left = true;
    forgetShare(first);
    showShare(SECOND);
    await settle();
    shares = [reply()];
    await readAgain(first);
    expect([openShare()?.body, phone.posts.length]).toEqual([SECOND, 1]);
  });
});

describe("what is taken off Review", () => {
  it("counts from what is left there, so the right reading goes each time, and names each booking made once, one added by hand too", async () => {
    const hold = holdOn(5, 4);
    await hold.drop([1]);
    await hold.drop([1, 3]);
    await hold.drop([1, 3]);
    await hold.drop([4, 2], [7, 8]);
    await hold.drop([], [7, 8]);
    await hold.drop([], [7, 8, 9]);
    expect(sent("DELETE").map(([path]) => path)).toEqual(["/api/review/5?suggestion=1", "/api/review/5?suggestion=2", "/api/review/5?suggestion=1&suggestion=2&segment=7&segment=8", "/api/review/5?segment=9&keep=1"]);
  });

  it("is the whole email at the end, with the bookings made from it, and only once", async () => {
    const hold = holdOn(5, 1);
    await hold.finish([7, 8]);
    await hold.finish([7, 8]);
    expect(hold.id()).toBeNull();
    await holdOn(6, 1).finish([]);
    await holdOn(null, 0).drop([1]);
    expect(sent("DELETE").map(([path]) => path)).toEqual(["/api/review/5?segment=7&segment=8&only=1&keep_matches=1", "/api/review/6?only=1&keep_matches=1"]);
  });

  it("stays counted as it was when Review couldn't be reached", async () => {
    vi.mocked(apiCall).mockRejectedValueOnce(new Error("No"));
    const hold = holdOn(5, 2);
    await expect(hold.drop([1])).rejects.toThrow("No");
    await hold.drop([1]);
    expect(sent("DELETE").map(([path]) => path)).toEqual(["/api/review/5?suggestion=1"]);
  });
});

describe("what is put off until the page is left", () => {
  afterEach(() => { route.page = "upcoming"; });

  it("happens once, whether the page goes first or Review opens first, and Review waits for it", async () => {
    for (const first of ["page", "review"]) {
      let end = () => {};
      const finish = vi.fn(() => new Promise<void>((done) => { end = done; }));
      const gone = whenLeft(finish);
      if (first === "page") gone();
      const waiting = skipsSettled();
      gone();
      expect(finish).toHaveBeenCalledTimes(1);
      let ready = false;
      void waiting?.then(() => { ready = true; });
      await settle();
      expect(ready).toBe(false);
      end();
      await settle();
      expect([ready, skipsSettled()]).toEqual([true, null]);
    }
  });

  it("doesn't happen while the page is still open", () => {
    route.page = "shared";
    const finish = vi.fn(async () => {});
    const gone = whenLeft(finish);
    expect(skipsSettled()).toBeNull();
    expect(finish).not.toHaveBeenCalled();
    gone();
  });
});
