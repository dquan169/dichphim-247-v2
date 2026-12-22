#!/usr/bin/env node
/**
 * Build & minify tài nguyên tĩnh frontend (app.js, styles.css, self-hosted hls.min.js)
 * với tên tệp gắn mã băm nội dung (content hash) để bật Cache-Control: immutable dài hạn.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { execFileSync } from "node:child_process";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const FE = path.join(ROOT, "frontend");
const DIST = path.join(FE, "dist");
fs.mkdirSync(DIST, { recursive: true });

function findEsbuild() {
  const candidates = [
    process.env.ESBUILD_BIN,
    path.join(ROOT, "node_modules", ".bin", "esbuild"),
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/849295f1-172a-491e-bfd6-480c81468c98/scratch/node_tools/node_modules/@esbuild/linux-x64/bin/esbuild",
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/849295f1-172a-491e-bfd6-480c81468c98/scratch/node_tools/node_modules/.bin/esbuild",
    "esbuild",
  ].filter(Boolean);
  for (const bin of candidates) {
    try {
      execFileSync(bin, ["--version"], { stdio: "ignore" });
      return bin;
    } catch { /* try next */ }
  }
  throw new Error("Không tìm thấy esbuild (đặt ESBUILD_BIN hoặc cài esbuild).");
}

const sha8 = (buf) => crypto.createHash("sha256").update(buf).digest("hex").slice(0, 8);
const gzKb = (buf) => (zlib.gzipSync(buf, { level: 9 }).length / 1024).toFixed(1);
const rawKb = (buf) => (buf.length / 1024).toFixed(1);

function cleanPrefix(prefix, keepName) {
  for (const name of fs.readdirSync(DIST)) {
    if (name.startsWith(prefix) && name !== keepName) {
      fs.unlinkSync(path.join(DIST, name));
    }
  }
}

const esbuildBin = findEsbuild();

// 1. Minify app.js -> dist/app.<hash>.min.js
const rawJs = fs.readFileSync(path.join(FE, "app.js"));
const minJs = execFileSync(
  esbuildBin,
  [path.join(FE, "app.js"), "--minify", "--target=es2020", "--charset=utf8"],
  { maxBuffer: 20 * 1024 * 1024 },
);
const jsHash = sha8(minJs);
const jsOutName = `app.${jsHash}.min.js`;
fs.writeFileSync(path.join(DIST, jsOutName), minJs);
cleanPrefix("app.", jsOutName);

// 2. Minify styles.css -> dist/styles.<hash>.min.css
const rawCss = fs.readFileSync(path.join(FE, "styles.css"));
const minCss = execFileSync(
  esbuildBin,
  [path.join(FE, "styles.css"), "--minify", "--charset=utf8"],
  { maxBuffer: 20 * 1024 * 1024 },
);
const cssHash = sha8(minCss);
const cssOutName = `styles.${cssHash}.min.css`;
fs.writeFileSync(path.join(DIST, cssOutName), minCss);
cleanPrefix("styles.", cssOutName);

// 3. Self-hosted hls.min.js -> dist/hls.<hash>.min.js (lazy-loaded on demand)
const vendorHlsPath = path.join(FE, "vendor", "hls.min.js");
if (!fs.existsSync(vendorHlsPath)) {
  throw new Error(`Thiếu tệp self-host hls.min.js tại ${vendorHlsPath}`);
}
const rawHls = fs.readFileSync(vendorHlsPath);
const hlsHash = sha8(rawHls);
const hlsOutName = `hls.${hlsHash}.min.js`;
fs.writeFileSync(path.join(DIST, hlsOutName), rawHls);
cleanPrefix("hls.", hlsOutName);

// 4. Cập nhật tham chiếu hashed trong frontend/index.html
const indexPath = path.join(FE, "index.html");
let html = fs.readFileSync(indexPath, "utf-8");
html = html.replace(/data-hls-src="[^"]*"/, `data-hls-src="./dist/${hlsOutName}"`);
html = html.replace(
  /<link rel="stylesheet" href="(?:\.\/styles\.css(?:\?[^"]*)?|\.\/dist\/styles\.[0-9a-f]+\.min\.css)">/,
  `<link rel="stylesheet" href="./dist/${cssOutName}">`,
);
html = html.replace(
  /<script src="(?:\.\/app\.js(?:\?[^"]*)?|\.\/dist\/app\.[0-9a-f]+\.min\.js)" defer><\/script>/,
  `<script src="./dist/${jsOutName}" defer></script>`,
);
fs.writeFileSync(indexPath, html, "utf-8");

// 5. Cập nhật tham chiếu hashed trong frontend/sw.js
const swPath = path.join(FE, "sw.js");
let sw = fs.readFileSync(swPath, "utf-8");
sw = sw.replace(/["'`]\.\/(?:styles\.css\?v=\$\{VERSION\}|dist\/styles\.[0-9a-f]+\.min\.css)["'`]/, `"./dist/${cssOutName}"`);
sw = sw.replace(/["'`]\.\/(?:app\.js\?v=\$\{VERSION\}|dist\/app\.[0-9a-f]+\.min\.js)["'`]/, `"./dist/${jsOutName}"`);
fs.writeFileSync(swPath, sw, "utf-8");

// 6. Tạo bản HTML gọn (giữ nguyên mọi <script>/<style>/<textarea>) cho tĩnh không nén gzip (HF Space)
function compactHtml(src) {
  const saved = [];
  let s = src.replace(/<(script|style|textarea|pre)\b[\s\S]*?<\/\1>/gi, (m) => {
    const idx = saved.push(m) - 1;
    return `__HOLD_${idx}__`;
  });
  s = s.replace(/<!--[\s\S]*?-->/g, "");
  s = s.replace(/^[ \t]+/gm, "");
  s = s.replace(/\n{2,}/g, "\n");
  s = s.replace(/>\n+</g, "><");
  s = s.replace(/__HOLD_(\d+)__/g, (_, i) => saved[Number(i)]);
  return s.trim() + "\n";
}
const minHtml = Buffer.from(compactHtml(html), "utf-8");
fs.writeFileSync(path.join(DIST, "index.min.html"), minHtml);

// 7. Ghi manifest build (tiện đối chiếu & đồng bộ HF Space)
const manifest = {
  js: `dist/${jsOutName}`,
  css: `dist/${cssOutName}`,
  hls: `dist/${hlsOutName}`,
  htmlMin: "dist/index.min.html",
  builtAt: new Date().toISOString(),
};
fs.writeFileSync(path.join(DIST, "asset-manifest.json"), JSON.stringify(manifest, null, 2) + "\n", "utf-8");

const pct = (a, b) => (((a - b) / a) * 100).toFixed(1);
const rawHtmlBuf = Buffer.from(html, "utf-8");
console.log("=== FRONTEND BUILD COMPLETE ===");
console.log(`index.html : ${rawKb(rawHtmlBuf)} KB -> ${rawKb(minHtml)} KB (-${pct(rawHtmlBuf.length, minHtml.length)}%) | gzip ${gzKb(minHtml)} KB  [dist/index.min.html]`);
console.log(`app.js     : ${rawKb(rawJs)} KB -> ${rawKb(minJs)} KB (-${pct(rawJs.length, minJs.length)}%) | gzip ${gzKb(minJs)} KB  [${jsOutName}]`);
console.log(`styles.css : ${rawKb(rawCss)} KB -> ${rawKb(minCss)} KB (-${pct(rawCss.length, minCss.length)}%) | gzip ${gzKb(minCss)} KB  [${cssOutName}]`);
console.log(`hls.min.js : ${rawKb(rawHls)} KB (self-hosted, lazy-loaded on play) | gzip ${gzKb(rawHls)} KB  [${hlsOutName}]`);
