#!/usr/bin/env node
// score.js                          score every case in evals/cases with its candidate.json (or expected.json when there is none)
// score.js <case> [candidate.json]  score one case
// score.js --make-refs <case>       write ref-front/side/top.png for a case from its expected.json
//
// Score = silhouette overlap (IoU) between the candidate's render and the reference image, per view (front, side, top),
// plus outline deviation: the farthest the two outlines get from each other (Hausdorff), as a share of the longer side.
// IoU judges the mass; deviation notices a missing chamfer or undercut, which hardly moves IoU.
// A case passes when the WORST view has IoU >= pass (0.9) and deviation <= maxDeviation (0.03), the overall size is within
// sizeTolerance (10%) of expected.json, and the spec validates. Worst view, because a chamfer may show in one view only.
// Each silhouette is cropped to its own bounding box and fitted into the same square, so a photo or a sketch at any
// scale can be the reference: the score measures form and proportion. Size is checked separately against expected.json.
"use strict";
const fs = require("fs"), path = require("path");
const { core, readSpec, page, renderViews } = require("../scripts/lib");
const C = core();
const CASES = path.join(__dirname, "cases"), VIEWS = ["front", "side", "top"];

// runs in the page: binarise both images against their own corner colour, crop, fit into N x N, count overlap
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

const dataUrl = (f) => "data:image/png;base64," + fs.readFileSync(f).toString("base64");

async function scoreCase(pg, dir, candFile) {
  const meta = fs.existsSync(path.join(dir, "case.json")) ? readSpec(path.join(dir, "case.json")) : {};
  const expFile = path.join(dir, "expected.json");
  candFile = candFile || (fs.existsSync(path.join(dir, "candidate.json")) ? path.join(dir, "candidate.json") : expFile);
  const cand = readSpec(candFile), v = C.validate(cand);
  const masks = await renderViews(pg, cand, { size: 512, mask: true }), res = {};
  for (const view of VIEWS) {
    const ref = path.join(dir, `ref-${view}.png`);
    if (fs.existsSync(ref)) res[view] = await pg.evaluate(iouInPage, [dataUrl(ref), masks[view], 256]);
  }
  const avg = (k) => { const v2 = Object.values(res).map((x) => x[k]); return v2.length ? v2.reduce((p, q) => p + q, 0) / v2.length : 0; };
  const worst = (k) => Math.min(...Object.values(res).map((x) => x[k]));
  const mean = avg("iou"), wmin = worst("iou"), dmax = Math.max(...Object.values(res).map((x) => x.dev));
  let size = null;
  if (fs.existsSync(expFile)) { const a = C.bounds(cand).size, b = C.bounds(readSpec(expFile)).size; size = Math.max(...a.map((x, i) => Math.abs(x - b[i]) / b[i])); }
  const pass = wmin >= (meta.pass || 0.9) && dmax <= (meta.maxDeviation || 0.03) && (size === null || size <= (meta.sizeTolerance || 0.1)) && v.ok;
  return { name: path.basename(dir), cand: path.relative(process.cwd(), candFile), res, mean, wmin, dmax, size, valid: v.ok, pass };
}

function report(r) {
  const views = Object.entries(r.res).map(([k, x]) => `${k} ${x.iou.toFixed(3)} / ${(x.dev * 100).toFixed(1)}%`).join(", ");
  console.log(`${r.pass ? "PASS" : "FAIL"} ${r.name}: worst IoU ${r.wmin.toFixed(3)}, worst outline deviation ${(r.dmax * 100).toFixed(1)}%  (IoU / deviation: ${views})` +
    (r.size === null ? "" : `  size off ${(r.size * 100).toFixed(1)}%`) + (r.valid ? "" : "  SPEC FAILS validate.js") + `  [${r.cand}]`);
}

(async () => {
  const args = process.argv.slice(2);
  const { browser, page: pg } = await page();
  try {
    if (args[0] === "--make-refs") {
      const dir = path.resolve(CASES, args[1] || ""), masks = await renderViews(pg, readSpec(path.join(dir, "expected.json")), { size: 512, mask: true });
      for (const v of VIEWS) { const f = path.join(dir, `ref-${v}.png`); fs.writeFileSync(f, Buffer.from(masks[v].split(",")[1], "base64")); console.log(f); }
      return;
    }
    const dirs = args[0] ? [fs.existsSync(args[0]) && fs.statSync(args[0]).isDirectory() ? args[0] : path.join(CASES, args[0])]
      : fs.readdirSync(CASES).map((d) => path.join(CASES, d)).filter((d) => fs.statSync(d).isDirectory()).sort();
    let ok = 0;
    for (const d of dirs) { const r = await scoreCase(pg, d, args[1]); report(r); if (r.pass) ok++; }
    if (dirs.length > 1) console.log(`${ok}/${dirs.length} cases pass`);
    process.exitCode = ok === dirs.length ? 0 : 1;
  } finally { await browser.close(); }
})().catch((e) => { console.error("score failed: " + e.message); process.exit(1); });
