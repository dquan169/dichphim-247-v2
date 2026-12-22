/* Service Worker – Quân Học Giỏi · Dịch Phim AI (PWA cài app iOS & Android)
 * - Lưu sẵn "vỏ ứng dụng" (HTML/CSS/JS/icon) để mở app nhanh & vẫn mở được khi mất mạng.
 * - KHÔNG BAO GIỜ chặn/lưu cache: /api/*, /media/* (HLS, mp3), /auth*, backend.json,
 *   yêu cầu khác domain (backend Render, Google Fonts, CDN hls.js), yêu cầu Range, phương thức ≠ GET.
 */
const VERSION = "2027bd";
const SHELL_CACHE = `dichphim-shell-${VERSION}`;
const SHELL_ASSETS = [
  "./",
  "./index.html",
  `./styles.css?v=${VERSION}`,
  `./app.js?v=${VERSION}`,
  `./manifest.webmanifest?v=${VERSION}`,
  `./logo.png?v=${VERSION}`,
  `./favicon.png?v=${VERSION}`,
  "./apple-touch-icon.png",
  `./icons/icon-192.png?v=${VERSION}`,
  `./icons/icon-512.png?v=${VERSION}`,
  `./icons/maskable-512.png?v=${VERSION}`,
  `./icons/apple-touch-icon.png?v=${VERSION}`,
  `./assets/anxin-walk.webp?v=${VERSION}`,
  `./assets/gautruc-run.webp?v=${VERSION}`,
  `./assets/samples/bili-vangia.webp?v=${VERSION}`,
  `./assets/samples/bili-phim2000.webp?v=${VERSION}`,
  `./assets/samples/yt-agent327.webp?v=${VERSION}`,
  `./assets/samples/yt-sprite.webp?v=${VERSION}`,
  `./assets/samples/dy-dayafter.webp?v=${VERSION}`,
  `./assets/samples/dy-space.webp?v=${VERSION}`,
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    // Thêm từng file một: thiếu 1 file cũng không làm hỏng cả quá trình cài đặt.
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
  if (isBypass(req, url)) return; // để trình duyệt tự xử lý, không qua cache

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

  // File tĩnh cùng domain: trả cache ngay, đồng thời cập nhật nền (stale-while-revalidate).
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
