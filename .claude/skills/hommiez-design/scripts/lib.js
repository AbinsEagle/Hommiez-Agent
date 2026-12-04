// Shared helpers for the hommiez-design scripts: find the geometry core, read specs, drive a headless browser.
"use strict";
const fs = require("fs"), path = require("path");

function root() {
  let d = __dirname;
  for (let i = 0; i < 8; i++) { if (fs.existsSync(path.join(d, "hommie", "vendor", "spec-core.js"))) return d; d = path.dirname(d); }
  throw new Error("cannot find hommie/vendor/spec-core.js above " + __dirname);
}
const VENDOR = path.join(root(), "hommie", "vendor");
const core = () => require(path.join(VENDOR, "spec-core.js"));

function readSpec(file) {
  const text = fs.readFileSync(file, "utf8");
  try { return JSON.parse(text); }
  catch (e) { const m = /position (\d+)/.exec(e.message); let where = "";
    if (m) { const pos = +m[1], line = text.slice(0, pos).split("\n").length; where = ` (line ${line})`; }
    throw new Error(`${file}: not valid JSON${where}: ${e.message}`); }
}

function chromePath() {
  for (const p of [process.env.CHROMIUM, "/usr/bin/chromium-browser", "/usr/bin/chromium", "/usr/bin/google-chrome"]) if (p && fs.existsSync(p)) return p;
  throw new Error("no Chromium found: set CHROMIUM=/path/to/chromium");
}

/* a headless page with three.js + the spec core + the viewer loaded; WebGL runs on SwiftShader (no GPU needed) */
async function page(opts) {
  let pw; try { pw = require("playwright-core"); }
  catch (e) { throw new Error("playwright-core is missing: run `npm install` in " + path.dirname(__dirname)); }
  const browser = await pw.chromium.launch({ executablePath: chromePath(), headless: true,
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-first-run"] });
  const pg = await browser.newPage({ viewport: (opts && opts.viewport) || { width: 900, height: 900 } });
  const errs = []; pg.on("pageerror", (e) => errs.push(String(e))); pg.on("console", (m) => { if (m.type() === "error") errs.push(m.text()); });
  await pg.setContent("<!doctype html><html><head><meta charset=utf-8></head><body></body></html>");
  const ui = opts && opts.ui;
  if (ui) await pg.addStyleTag({ path: path.join(VENDOR, "m3.css") });
  for (const f of ui ? ["three.min.js", "OrbitControls.js", "spec-core.js", "spec-view.js", "spec-sketch.js"] : ["three.min.js", "spec-core.js", "spec-view.js"])
    await pg.addScriptTag({ path: path.join(VENDOR, f) });
  return { browser, page: pg, errs };
}

async function renderViews(pg, spec, opts) {
  return pg.evaluate(([s, o]) => SpecView.renderViews(s, o), [spec, opts || {}]);
}
/* runs in the page: binarise both images against their own corner colour, crop each to its silhouette, fit into N x N,
   then IoU (overlap of the two silhouettes) and dev (farthest distance between the two outlines, as a share of the side) */
async function iouInPage([a, b, N]) {
  const load = (u) => new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("bad image")); i.src = u; });
  async function grid(u) {
    const im = await load(u), W = im.naturalWidth, H = im.naturalHeight, cv = document.createElement("canvas"); cv.width = W; cv.height = H;
    const x = cv.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, W, H); x.drawImage(im, 0, 0); const d = x.getImageData(0, 0, W, H).data;
    const lum = (k) => 0.299 * d[k] + 0.587 * d[k + 1] + 0.114 * d[k + 2];
    const bg = [0, W - 1, (H - 1) * W, H * W - 1].map((p) => lum(p * 4)).sort((p, q) => p - q)[2];
    const fg = new Uint8Array(W * H); let x0 = W, x1 = -1, y0 = H, y1 = -1;
    for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) if (Math.abs(lum((j * W + i) * 4) - bg) > 60) { fg[j * W + i] = 1; x0 = Math.min(x0, i); x1 = Math.max(x1, i); y0 = Math.min(y0, j); y1 = Math.max(y1, j); }
    const g = new Uint8Array(N * N); if (x1 < 0) return g;
    const bw = x1 - x0 + 1, bh = y1 - y0 + 1, s = Math.max(bw, bh) / N, ox = (N - bw / s) / 2, oy = (N - bh / s) / 2;
    for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) { const sx = Math.floor(x0 + (i + 0.5 - ox) * s), sy = Math.floor(y0 + (j + 0.5 - oy) * s);
      if (sx >= x0 && sx <= x1 && sy >= y0 && sy <= y1) g[j * N + i] = fg[sy * W + sx]; }
    return g;
  }
  // outline deviation: the farthest any point of one outline is from the other outline (Hausdorff distance),
  // as a share of the longer side. Small for an honest size difference, large for a missing chamfer or undercut.
  function outline(g) { const pts = []; for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) { if (!g[j * N + i]) continue;
    if (i === 0 || j === 0 || i === N - 1 || j === N - 1 || !g[j * N + i - 1] || !g[j * N + i + 1] || !g[(j - 1) * N + i] || !g[(j + 1) * N + i]) pts.push(i, j); } return pts; }
  function far(P, Q) { let worst = 0; for (let k = 0; k < P.length; k += 2) { let best = Infinity;
    for (let m = 0; m < Q.length; m += 2) { const dx = P[k] - Q[m], dy = P[k + 1] - Q[m + 1], d = dx * dx + dy * dy; if (d < best) { best = d; if (d === 0) break; } }
    if (best > worst) worst = best; } return Math.sqrt(worst); }
  const A = await grid(a), B = await grid(b); let inter = 0, uni = 0;
  for (let k = 0; k < A.length; k++) { inter += A[k] & B[k]; uni += A[k] | B[k]; }
  const oa = outline(A), ob = outline(B);
  return { iou: uni ? inter / uni : 1, dev: oa.length && ob.length ? Math.max(far(oa, ob), far(ob, oa)) / N : 1 };
}

async function compare(pg, a, b, N) { return pg.evaluate(iouInPage, [a, b, N || 256]); }

/* runs in the page: a closed polygon of [h, v] points (mm, v up unless down) as a black-on-white PNG, for comparing with a view */
function polygonMask([pts, down, S]) {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => down ? p[1] : -p[1]);
  const x0 = Math.min(...xs), y0 = Math.min(...ys), sc = (S * 0.8) / Math.max(Math.max(...xs) - x0, Math.max(...ys) - y0);
  const cv = document.createElement("canvas"); cv.width = S; cv.height = S; const x = cv.getContext("2d");
  x.fillStyle = "#fff"; x.fillRect(0, 0, S, S); x.fillStyle = "#000"; x.beginPath();
  pts.forEach((p, i) => { const X = S * 0.1 + (p[0] - x0) * sc, Y = S * 0.1 + ((down ? p[1] : -p[1]) - y0) * sc; i ? x.lineTo(X, Y) : x.moveTo(X, Y); });
  x.closePath(); x.fill(); return cv.toDataURL("image/png");
}
async function polygon(pg, pts, down, size) { return pg.evaluate(polygonMask, [pts, !!down, size || 512]); }

const png = (dataUrl) => Buffer.from(dataUrl.split(",")[1], "base64");

module.exports = { root, VENDOR, core, readSpec, page, renderViews, png, compare, polygon };
