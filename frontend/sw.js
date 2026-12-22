/* Service Worker – Quân Học Giỏi · Dịch Phim AI (PWA cài app iOS & Android)
 * - Chỉ lưu sẵn "vỏ ứng dụng" tối giản (HTML/CSS/JS/logo.webp) để tải cực nhẹ trên 4G.
 * - Tài nguyên có mã băm nội dung (/dist/*.min.js|css): Cache-First tức thì (0ms).
 * - KHÔNG BAO GIỜ chặn/lưu cache: /api/*, /media/* (HLS, mp3), /auth*, backend.json,
 *   yêu cầu khác domain (backend Render, Google Fonts), yêu cầu Range, phương thức ≠ GET.
 */
const VERSION = "2027bh";
const SHELL_CACHE = `dichphim-shell-${VERSION}`;
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./dist/styles.98cf1c4a.min.css",
  "./dist/app.13d9a36e.min.js",
  `./manifest.webmanifest?v=${VERSION}`,
  `./logo.webp?v=${VERSION}`,
];

const IMMUTABLE_DIST_RE = /\/dist\/[a-z0-9._-]+\.[0-9a-f]{8}\.min\.(?:js|css)$/i;

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    await Promise.all(SHELL_ASSETS.map(async (u) => {
      try {
        const res = await fetch(u, { cache: "reload" });
        if (res.ok) await cache.put(u, res);
      } catch { /* bỏ qua */ }
    }));
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k.startsWith("dichphim-shell-") && k !== SHELL_CACHE).map((k) => caches.delete(k)));
    if (self.registration.navigationPreload) {
      try { await self.registration.navigationPreload.enable(); } catch { /* bỏ qua */ }
    }
    await self.clients.claim();
  })());
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

function isBypass(req, url) {
  if (req.method !== "GET") return true;
  if (url.origin !== self.location.origin) return true;
  if (req.headers.has("range")) return true;
  const scopePath = new URL(self.registration.scope).pathname;
  const rel = url.pathname.startsWith(scopePath) ? url.pathname.slice(scopePath.length) : url.pathname.replace(/^\//, "");
  return /^(api|media|auth|oauth)(\/|$)/i.test(rel) || rel === "backend.json" || rel === "sw.js";
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  let url;
  try { url = new URL(req.url); } catch { return; }
  if (isBypass(req, url)) return;

  // Điều hướng trang: ưu tiên mạng (luôn bản mới nhất), mất mạng → vỏ app đã lưu.
  if (req.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const preload = await event.preloadResponse;
        if (preload) return preload;
        const res = await fetch(req);
        if (res && res.ok && res.type === "basic") {
          const copy = res.clone();
          event.waitUntil(caches.open(SHELL_CACHE).then((c) => c.put("./index.html", copy)).catch(() => {}));
        }
        return res;
      } catch {
        const cache = await caches.open(SHELL_CACHE);
        return (await cache.match("./index.html")) || (await cache.match("./")) ||
          new Response("<h1>Đang ngoại tuyến</h1><p>Hãy kết nối mạng để dịch phim.</p>", {
            status: 503, headers: { "Content-Type": "text/html; charset=utf-8" },
          });
      }
    })());
    return;
  }

  // Tài nguyên đã gắn mã băm nội dung (/dist/*.<hash>.min.js|css): Cache-First tức thì, không tốn thêm request mạng!
  if (IMMUTABLE_DIST_RE.test(url.pathname)) {
    event.respondWith((async () => {
      const cache = await caches.open(SHELL_CACHE);
      const cached = await cache.match(req);
      if (cached) return cached;
      const res = await fetch(req);
      if (res && res.ok && res.type === "basic") {
        event.waitUntil(cache.put(req, res.clone()).catch(() => {}));
      }
      return res;
    })());
    return;
  }

  // Ảnh & tệp tĩnh khác cùng domain: stale-while-revalidate (tải lười theo nhu cầu, không nặng băng thông màn đầu).
  event.respondWith((async () => {
    const cache = await caches.open(SHELL_CACHE);
    const cached = await cache.match(req);
    const network = fetch(req).then((res) => {
      if (res && res.ok && res.type === "basic") cache.put(req, res.clone());
      return res;
    }).catch(() => null);
    if (cached) {
      event.waitUntil(network);
      return cached;
    }
    const res = await network;
    return res || new Response("", { status: 504 });
  })());
});
