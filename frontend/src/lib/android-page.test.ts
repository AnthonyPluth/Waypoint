// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installAndroid, type FakeAndroid } from "../test/fake-android";

const SCRIPT = readFileSync(resolve(process.cwd(), "../android/core/src/main/resources/waypoint-page.js"), "utf8");
const reply = (status: number, url: string) => Object.defineProperty(new Response(null, { status }), "url", { value: url });
// eslint-disable-next-line no-restricted-syntax -- the script under test wraps the page's own fetch, so the test has to call it
const pageFetch = (path: string) => window.fetch(path);
const refused = (path: string) => ({ type: "unauthorized", status: 401, path });

describe("the script the Android app adds to the page", () => {
  const nativeSend = XMLHttpRequest.prototype.send;
  let android: FakeAndroid;
  let answer: Response;

  beforeEach(() => {
    android = installAndroid();
    vi.stubGlobal("fetch", vi.fn(async () => answer));
    window.eval(SCRIPT);
  });
  afterEach(() => { vi.unstubAllGlobals(); XMLHttpRequest.prototype.send = nativeSend; });

  it("tells the app of a refused request to the server, and hands the reply on", async () => {
    answer = reply(401, `${location.origin}/api/trips?year=2026`);
    expect(await pageFetch("/api/trips?year=2026")).toBe(answer);
    expect(android.posts).toEqual([refused("/api/trips")]);
  });

  it("says nothing of other replies or other servers", async () => {
    for (const [status, url] of [[200, `${location.origin}/api/trips`], [403, `${location.origin}/api/trips`], [401, "https://other.example/api/trips"], [401, ""]] as const) {
      answer = reply(status, url || "http://[");
      await pageFetch("/api/trips");
    }
    expect(android.posts).toEqual([]);
  });

  it("passes a failed request on as it was", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    window.eval(SCRIPT);
    await expect(pageFetch("/api/trips")).rejects.toThrow("offline");
    expect(android.posts).toEqual([]);
  });

  it("hears an XMLHttpRequest too", () => {
    XMLHttpRequest.prototype.send = vi.fn();
    window.eval(SCRIPT);
    const request = new XMLHttpRequest();
    Object.defineProperties(request, { status: { value: 401 }, responseURL: { value: `${location.origin}/api/account` } });
    request.send();
    request.dispatchEvent(new Event("loadend"));
    expect(android.posts).toEqual([refused("/api/account")]);
  });
});
