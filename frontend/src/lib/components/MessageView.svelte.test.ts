// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("$lib/api", () => ({ apiImage: vi.fn() }));

import { apiImage } from "$lib/api";
import MessageView from "./MessageView.svelte";

const hostOf = () => screen.getByTestId("preview-html");
const pageOf = () => hostOf().shadowRoot?.innerHTML ?? "";

beforeEach(() => { vi.mocked(apiImage).mockReset(); });

describe("MessageView", () => {
  it("shows the subject and the text, and says when it was cut short", () => {
    render(MessageView, { subject: "Your itinerary", text: "Gate B12", truncated: true });
    expect(screen.getByTestId("message-subject")).toHaveTextContent("Your itinerary");
    expect(screen.getByText("Gate B12")).toBeInTheDocument();
    expect(screen.getByText("This email was cut short.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows the email inline in a shadow root, with no frame, no script and nothing but its own pictures", () => {
    render(MessageView, { text: "Gate B12", html: "<table><tr><td style=\"color:#112233\">Gate <b>B12</b></td></tr></table>" });
    expect(document.querySelector("iframe")).toBeNull();
    const root = hostOf().shadowRoot as ShadowRoot;
    expect(root.querySelector("b")?.textContent).toBe("B12");
    expect(root.querySelector("td")?.getAttribute("style")).toBe("color:#112233");
    expect(root.querySelector("script, iframe, form, [onclick]")).toBeNull();
    expect(document.body.textContent).not.toContain("Gate B12");
    expect(screen.queryByTestId("message-old")).toBeNull();
  });

  it("isolates an app's inherited styles: the host is reset and the base is explicit", () => {
    const ancestor = document.body;
    ancestor.style.cssText = "color:rgb(250,250,250);font-size:40px;line-height:3;text-align:right;letter-spacing:9px;white-space:pre";
    render(MessageView, { text: "Hi", html: '<p>Hi</p><p style="color:#112233">Mine</p>' });
    const root = hostOf().shadowRoot as ShadowRoot;
    const sheet = root.querySelector("style")?.textContent ?? "";
    expect(hostOf().style.color).toBe("initial");
    expect(hostOf().style.fontSize).toBe("initial");
    expect(hostOf().style.display).toBe("block");
    expect(sheet).toMatch(/\.email\{[^}]*font:14px\/1\.5[^}]*text-align:left;direction:ltr;letter-spacing:normal;[^}]*white-space:normal/);
    expect(sheet).toContain("color-scheme:light");
    expect(root.querySelectorAll("style")).toHaveLength(1);
    expect(root.querySelectorAll("link")).toHaveLength(0);
    expect(root.querySelectorAll("p")[1].getAttribute("style")).toBe("color:#112233");
    ancestor.removeAttribute("style");
  });

  it("shows a message with no markup as readable themed text, outside the email page", () => {
    render(MessageView, { text: "Plain words" });
    expect(screen.getByText("Plain words").tagName).toBe("PRE");
    expect(screen.queryByTestId("preview-html")).toBeNull();
  });

  it("puts the email on its own light page in one wrapper, so a dark app never shows light on dark or dark on dark", () => {
    render(MessageView, { text: "Gate B12", html: "<p>Gate B12</p>" });
    const root = hostOf().shadowRoot as ShadowRoot;
    const sheet = root.querySelector("style")?.textContent ?? "";
    expect(sheet).toContain("background:#ffffff;color:#1f1f1f");
    expect(sheet).toContain(":host{all:initial;display:block;color-scheme:light}");
    expect(sheet).not.toContain("var(");
    expect(root.querySelectorAll(".email")).toHaveLength(1);
    expect(root.querySelector(".email p")).not.toBeNull();
    expect(hostOf().style.color).toBe("initial");
    expect(hostOf().style.background).toBe("initial");
  });

  it("isolates styles in both directions", () => {
    const appStyle = document.createElement("style");
    appStyle.textContent = "p{color:red;display:none}";
    document.head.append(appStyle);
    const head = document.head.innerHTML;
    render(MessageView, { text: "Hi", html: '<p style="color:#ff0000;background-color:#00ff00">Hi</p><div style="position:fixed;top:0">x</div><style>p{display:none}</style>' });
    const root = hostOf().shadowRoot as ShadowRoot;
    expect(document.head.innerHTML).toBe(head);
    expect(document.querySelectorAll("p")).toHaveLength(0);
    expect(Array.from(document.querySelectorAll("[style]")).some((e) => /ff0000|position:\s*fixed/.test(e.getAttribute("style") ?? ""))).toBe(false);
    expect(root.querySelectorAll("style")).toHaveLength(1);
    expect(root.querySelector("style")?.textContent).not.toContain("display:none");
    expect(root.querySelector("p")?.getAttribute("style")).toBe("color:#ff0000;background-color:#00ff00");
    expect(root.querySelector("div")?.hasAttribute("style")).toBe(false);
    appStyle.remove();
  });

  it("contains the email: the sizer clips it and the host is cut off from the app's layout", () => {
    render(MessageView, { text: "Hi", html: '<div style="margin:-9999px;width:99999px;height:99999px">x</div>' });
    expect(screen.getByTestId("preview-sizer").className).toContain("overflow-hidden");
    expect(hostOf().style.position).toBe("initial");
    expect(hostOf().style.margin).toBe("initial");
    expect(hostOf().style.getPropertyValue("contain")).toBe("paint");
    expect(hostOf().shadowRoot?.querySelector(".email div")?.hasAttribute("style")).toBe(false);
  });

  it("opens a link in a new tab without the opener, and a click never reaches or navigates the app", async () => {
    const reached = vi.fn();
    document.addEventListener("click", reached);
    const before = location.href;
    render(MessageView, { text: "Hi", html: '<p><a href="https://example.com/a?b=1" onclick="alert(1)" target="_self">go</a> <a href="javascript:alert(1)">bad</a> <a href="http://example.com">plain</a></p>' });
    const root = hostOf().shadowRoot as ShadowRoot;
    const links = Array.from(root.querySelectorAll("a"));
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://example.com/a?b=1", null, null]);
    expect(links[0].getAttribute("target")).toBe("_blank");
    expect(links[0].getAttribute("rel")).toBe("noopener noreferrer");
    expect(links[0].hasAttribute("onclick")).toBe(false);
    links[0].addEventListener("click", (e) => e.preventDefault());
    await userEvent.click(links[0]);
    expect(reached).not.toHaveBeenCalled();
    expect(location.href).toBe(before);
    document.removeEventListener("click", reached);
  });

  it("shows markup formatted and offers no switch to plain text", async () => {
    render(MessageView, { text: "Gate B12", html: "<p>Gate <b>B12</b></p>" });
    expect(screen.getByTestId("preview-html")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Show as/ })).toBeNull();
  });

  it("fetches each kept picture through the app’s own route and puts it in the page as data, never as an address", async () => {
    vi.mocked(apiImage).mockImplementation(async (path) => `data:image/png;base64,${path.endsWith("/0") ? "AAAA" : "BBBB"}`);
    render(MessageView, { text: "Hi", html: '<p>Hi</p><img data-i="0" alt="Logo" width="64"><img data-i="1" alt="">', images: 2, imagesAt: "/api/review/7/images/" });
    await waitFor(() => expect(pageOf()).toContain('src="data:image/png;base64,AAAA"'));
    expect(pageOf()).toContain('src="data:image/png;base64,BBBB"');
    expect(vi.mocked(apiImage).mock.calls.map((c) => c[0]).sort()).toEqual(["/api/review/7/images/0", "/api/review/7/images/1"]);
    expect(pageOf()).not.toMatch(/https?:/);
  });

  it("leaves out a picture that can’t be fetched and still shows the email", async () => {
    vi.mocked(apiImage).mockImplementation(async (path) => { if (path.endsWith("/1")) throw new Error("gone"); return "data:image/png;base64,AAAA"; });
    render(MessageView, { text: "Hi", html: '<p>Hi</p><img data-i="0" alt="A"><img data-i="1" alt="B">', images: 2, imagesAt: "/api/segments/3/emails/0/images/" });
    await waitFor(() => expect(pageOf()).toContain('src="data:image/png;base64,AAAA"'));
    expect(pageOf()).toContain('alt="B"');
    expect(hostOf().shadowRoot?.querySelector('img[data-i="1"]')?.hasAttribute("src")).toBe(false);
    expect(pageOf()).toContain("<p>Hi</p>");
  });

  it("stops asking for pictures at the first refusal to sign in, so the sign-out handlers run once", async () => {
    vi.mocked(apiImage).mockRejectedValue(Object.assign(new Error("denied"), { status: 403 }));
    render(MessageView, { text: "Hi", html: '<p>Hi</p><img data-i="0" alt="A"><img data-i="1" alt="B"><img data-i="2" alt="C">', images: 3, imagesAt: "/api/review/7/images/" });
    await waitFor(() => expect(hostOf().getAttribute("aria-busy")).toBe("false"));
    expect(apiImage).toHaveBeenCalledTimes(1);
    expect(pageOf()).toContain("<p>Hi</p>");
  });

  it("asks for no pictures when it has none, or no place to ask", () => {
    render(MessageView, { text: "Hi", html: '<img data-i="0" alt="A">', images: 1 });
    render(MessageView, { text: "Hi", html: "<p>Hi</p>", images: 0, imagesAt: "/api/review/7/images/" });
    expect(apiImage).not.toHaveBeenCalled();
  });

  it("shows older emails without the obsolete original-layout notice", () => {
    render(MessageView, { text: "Gate B12", html: "<p>Gate B12</p>", original: false });
    expect(screen.queryByTestId("message-old")).toBeNull();
    expect(pageOf()).toContain("<p>Gate B12</p>");
  });

  it("is not cut short until the server says it was", () => {
    const long = "word ".repeat(40_000);
    const { unmount } = render(MessageView, { text: long, html: `<p>${long}</p>`, truncated: false });
    expect(screen.queryByText(/cut short/)).toBeNull();
    expect(hostOf().shadowRoot?.textContent?.length).toBeGreaterThan(190_000);
    unmount();
    render(MessageView, { text: "Gate B12", truncated: true });
    expect(screen.getByText("This email was cut short.")).toBeInTheDocument();
  });

  it("shows the pictures it is handed from memory, and asks the server for none", async () => {
    const held = { 0: "data:image/png;base64,iVBORw0KGgo=" };
    render(MessageView, { text: "Gate B12", html: '<p>Gate B12</p><img data-i="0" alt="Map">', held });
    await waitFor(() => expect(hostOf().shadowRoot?.querySelector("img")?.getAttribute("src")).toBe(held[0]));
    expect(apiImage).not.toHaveBeenCalled();
  });

  it("says when a message has no text", () => {
    render(MessageView, { text: "" });
    expect(screen.getByText("(This message has no text.)")).toBeInTheDocument();
  });

  it("is the one way every page shows an email: built only in email-render.ts, mounted only in EmailView", () => {
    const sources = import.meta.glob(["/src/**/*.svelte", "/src/**/*.ts", "!/src/**/*.test.ts", "!/src/test/**"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const using = (pattern: RegExp) => Object.entries(sources).filter(([, text]) => pattern.test(text)).map(([path]) => path).sort();
    expect(using(/\{@html/)).toEqual([]);
    expect(using(/buildEmail|renderEmail|attachEmail/)).toEqual(["/src/lib/components/EmailView.svelte", "/src/lib/email-render.ts"]);
    expect(using(/components\/MessageView\.svelte/)).toEqual(["/src/lib/components/BookingActions.svelte", "/src/lib/components/OfflineTrip.svelte", "/src/lib/components/SharedMail.svelte", "/src/pages/Review.svelte"]);
  });
});
