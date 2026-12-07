const CACHE = "waypoint-shell-v6";
const SHELL = ["/", "/logo.svg", "/fonts/Inter-latin-Variable.woff2", "/fonts/Inter-latin-ext-Variable.woff2",
  "/fonts/Inter-Variable.woff2", "/fonts/GeistMono-Variable.woff2", "/manifest.webmanifest"];
const isShell = (path) => SHELL.includes(path) || path.startsWith("/assets/");
const WAIT_MS = 4000;
const APP_PAGES = ["/", "/plaid/oauth"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key.startsWith("waypoint-shell-") && key !== CACHE) await caches.delete(key);
    await self.clients.claim();
  })());
});

const assetPath = (value) => {
  if (typeof value !== "string") return null;
  let url;
  try { url = new URL(value, location.origin); } catch { return null; }
  return url.origin === location.origin && url.pathname.startsWith("/assets/") ? url.pathname : null;
};

const keepLoaded = async (paths) => {
  const cache = await caches.open(CACHE);
  for (const path of new Set(paths.map(assetPath).filter(Boolean))) {
    if (await cache.match(path)) continue;
    try {
      const res = await fetch(path);
      if (res.ok && !res.redirected) await cache.put(path, res);
    } catch { continue; }
  }
};

self.addEventListener("message", (event) => {
  if (event.data?.type !== "keep-loaded" || !Array.isArray(event.data.paths)) return;
  event.waitUntil(keepLoaded(event.data.paths.slice(0, 300)));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/auth/")) return;
  const navigate = event.request.mode === "navigate";
  if (navigate ? !APP_PAGES.includes(url.pathname) : !isShell(url.pathname)) return;
  const key = navigate ? "/" : url.pathname;
  event.respondWith((async () => {
    const cached = await caches.match(key);
    const live = fetch(event.request).then(async (res) => {
      const page = event.request.mode !== "navigate" || (res.headers.get("Content-Type") || "").startsWith("text/html");
      if (res.ok && !res.redirected && page) (await caches.open(CACHE)).put(key, res.clone());
      return res;
    });
    event.waitUntil(live.catch(() => {}));
    if (!cached) return live;
    let timer;
    const slow = new Promise((resolve) => { timer = setTimeout(() => resolve(cached), WAIT_MS); });
    try { return await Promise.race([live.catch(() => cached), slow]); } finally { clearTimeout(timer); }
  })());
});

self.addEventListener("push", (event) => {
  let msg;
  try { msg = event.data ? event.data.json() : {}; } catch { msg = { body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(msg.title || "Waypoint", {
    body: msg.body || "",
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    tag: msg.tag || undefined,
    data: { url: msg.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  let target = new URL(event.notification.data?.url || "/", location.origin);
  if (target.origin !== location.origin) target = new URL("/", location.origin);
  target = target.href;
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const w of wins) {
      if (new URL(w.url).origin === location.origin) {
        await w.focus();
        return w.navigate ? w.navigate(target) : undefined;
      }
    }
    return self.clients.openWindow(target);
  })());
});
