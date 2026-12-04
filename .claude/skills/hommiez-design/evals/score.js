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
const { core, readSpec, page, renderViews, compare } = require("../scripts/lib");
const C = core();
const CASES = path.join(__dirname, "cases"), VIEWS = ["front", "side", "top"];

const dataUrl = (f) => "data:image/png;base64," + fs.readFileSync(f).toString("base64");

async function scoreCase(pg, dir, candFile) {
  const meta = fs.existsSync(path.join(dir, "case.json")) ? readSpec(path.join(dir, "case.json")) : {};
  const expFile = path.join(dir, "expected.json");
  candFile = candFile || (fs.existsSync(path.join(dir, "candidate.json")) ? path.join(dir, "candidate.json") : expFile);
  const cand = readSpec(candFile), v = C.validate(cand);
  const masks = await renderViews(pg, cand, { size: 512, mask: true }), res = {};
  for (const view of VIEWS) {
    const ref = path.join(dir, `ref-${view}.png`);
    if (fs.existsSync(ref)) res[view] = await compare(pg, dataUrl(ref), masks[view]);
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
