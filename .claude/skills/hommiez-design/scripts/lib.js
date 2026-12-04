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
async function page() {
  let pw; try { pw = require("playwright-core"); }
  catch (e) { throw new Error("playwright-core is missing: run `npm install` in " + path.dirname(__dirname)); }
  const browser = await pw.chromium.launch({ executablePath: chromePath(), headless: true,
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-first-run"] });
  const pg = await browser.newPage({ viewport: { width: 900, height: 900 } });
  const errs = []; pg.on("pageerror", (e) => errs.push(String(e))); pg.on("console", (m) => { if (m.type() === "error") errs.push(m.text()); });
  await pg.setContent("<!doctype html><html><body></body></html>");
  for (const f of ["three.min.js", "spec-core.js", "spec-view.js"]) await pg.addScriptTag({ path: path.join(VENDOR, f) });
  return { browser, page: pg, errs };
}

async function renderViews(pg, spec, opts) {
  return pg.evaluate(([s, o]) => SpecView.renderViews(s, o), [spec, opts || {}]);
}
const png = (dataUrl) => Buffer.from(dataUrl.split(",")[1], "base64");

module.exports = { root, VENDOR, core, readSpec, page, renderViews, png };
