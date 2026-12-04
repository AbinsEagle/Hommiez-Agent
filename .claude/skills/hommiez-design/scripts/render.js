#!/usr/bin/env node
// render.js <spec.json> [out dir] [--size 640]
// Headless render of a spec to 4 PNGs: front, side, top (orthographic, same scale) and 3/4 (perspective).
// Default out dir: renders/<spec name>/ next to the spec. Prints the PNG paths; look at them and compare the silhouettes.
"use strict";
const fs = require("fs"), path = require("path");
const { readSpec, page, renderViews, png } = require("./lib");

(async () => {
  const args = process.argv.slice(2), si = args.indexOf("--size");
  const size = si >= 0 ? +args.splice(si, 2)[1] : 640;
  const [file, outArg] = args;
  if (!file) { console.error("usage: render.js <spec.json> [out dir] [--size 640]"); process.exit(2); }
  const spec = readSpec(file);
  const out = outArg || path.join(path.dirname(file), "renders", path.basename(file, ".json"));
  fs.mkdirSync(out, { recursive: true });
  const { browser, page: pg, errs } = await page();
  try {
    const t0 = Date.now(), views = await renderViews(pg, spec, { size });
    for (const v of ["front", "side", "top", "iso"]) { const f = path.join(out, v + ".png"); fs.writeFileSync(f, png(views[v])); console.log(f); }
    if (errs.length) console.error("browser errors:\n  " + errs.join("\n  "));
    console.error(`rendered in ${Date.now() - t0} ms`);
  } finally { await browser.close(); }
})().catch((e) => { console.error("render failed: " + e.message); process.exit(1); });
