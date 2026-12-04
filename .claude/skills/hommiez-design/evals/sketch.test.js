#!/usr/bin/env node
// sketch.test.js: drives the sketch panel in a headless browser with a mouse, like a person would, and checks the 3D result.
//   1. Draw a side profile with a sharp top chamfer and a curved undercut: the 3D side view matches the drawing.
//   2. Draw a pebble-shaped plan: the 3D top view matches the drawing.
//   Also: live updates under 50 ms, undo/redo, face parts re-seat on the new surface, dragging and double-tapping points,
//   and turning each recipe into curves (what happens on the first touch) keeps its form.
// Run from .claude/skills/hommiez-design: node evals/sketch.test.js
"use strict";
const fs = require("fs"), path = require("path");
const { readSpec, page, renderViews, compare, polygon } = require("../scripts/lib");
const RECIPES = path.join(__dirname, "..", "reference", "recipes");

let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? ": " + detail : ""}`); if (!ok) failed++; };

async function mount(pg, spec) {
  await pg.evaluate(async (s) => {
    document.body.textContent = ""; window.__ms = [];
    window.api = await SpecView.mount(s, { title: "test" });
    api.onChange.push((_, light) => { if (light) __ms.push(api.lastMs); });
  }, spec);
  await pg.waitForTimeout(150);
}
async function stroke(pg, key, pts) {                 // pts in the body's own mm; drawn with the mouse in Draw mode
  await pg.evaluate(() => api.sketch.setDrawing(true));
  const xy = await pg.evaluate(([k, p]) => p.map((q) => api.sketch.client(k, q[0], q[1])), [key, pts]);
  await pg.mouse.move(...xy[0]); await pg.mouse.down();
  for (const q of xy.slice(1)) await pg.mouse.move(q[0], q[1]);
  await pg.mouse.up(); await pg.evaluate(() => api.sketch.setDrawing(false)); await pg.waitForTimeout(80);
}
const bodyOf = (s) => (s.bodies || [s.body])[0];
const near = (c, p, r) => c.some((q) => Math.hypot(q[0] - p[0], q[1] - p[1]) <= r && q[2]);

(async () => {
  const { browser, page: pg, errs } = await page({ ui: true, viewport: { width: 1280, height: 1150 } });
  try {
    const soft = readSpec(path.join(RECIPES, "soft-box.json"));

    // ---- 1. side profile: sharp top chamfer + curved undercut ----
    await mount(pg, soft);
    const side = [[-65, 0]];
    for (let z = -64; z <= 35; z += 1) side.push([z, 0]);                        // floor
    for (let k = 1; k <= 24; k++) { const t = (k / 24) * Math.PI / 2; side.push([60 - 25 * Math.cos(t), 15 * Math.sin(t)]); }   // scooped undercut
    for (let y = 16; y <= 30; y += 1) side.push([60, y]);                         // front face
    for (let k = 1; k <= 16; k++) side.push([60 - k, 30 + k * 0.75]);             // chamfer up and back to (44, 42)
    for (let z = 43; z >= -65; z -= 1) side.push([z, 42]);                        // top, to the back; the stroke stays open
    await stroke(pg, "side", side);
    let spec = await pg.evaluate(() => api.spec), b = bodyOf(spec);
    check("1. drawing turns the body into a sketchBody with the side locked", b.shape === "sketchBody" && b.locked.includes("side"), `${b.shape}, locked ${JSON.stringify(b.locked)}`);
    const sideRef = await polygon(pg, side.concat([[-65, 0]]), false);
    let m = await renderViews(pg, spec, { size: 512, mask: true, parts: false }), r = await compare(pg, sideRef, m.side);
    check("1. 3D side view matches the drawn profile", r.iou >= 0.97 && r.dev <= 0.02, `IoU ${r.iou.toFixed(3)}, outline deviation ${(r.dev * 100).toFixed(2)}%`);
    check("1. the chamfer corners stay sharp", near(b.side, [60, 30], 3) && near(b.side, [44, 42], 3), JSON.stringify(b.side.filter((p) => p[2])));
    const slot = spec.parts.find((p) => p.type === "slot");
    const sp = await pg.evaluate((p) => SpecCore.surfacePoint(api.spec, p), slot);
    check("1. the light slot re-seats on the new front face (z 60, was 65)", Math.abs(sp.z - 60) < 0.6, `slot at z ${sp.z.toFixed(2)} mm`);
    const v1 = await pg.evaluate(() => api.validate());
    check("1. the drawn spec validates", v1.ok, v1.errors.join(" | "));
    // undo / redo
    await pg.evaluate(() => api.sketch.undo()); const undone = bodyOf(await pg.evaluate(() => api.spec));
    await pg.evaluate(() => api.sketch.redo()); const redone = bodyOf(await pg.evaluate(() => api.spec));
    check("undo puts the soft box back, redo brings the drawing back", undone.shape === "softBox" && redone.shape === "sketchBody" && JSON.stringify(redone.side) === JSON.stringify(b.side));
    // drag the chamfer's top corner 10 mm back: only that point moves
    let iTop = 0; b.side.forEach((p, i) => { if (Math.hypot(p[0] - 44, p[1] - 42) < Math.hypot(b.side[iTop][0] - 44, b.side[iTop][1] - 42)) iTop = i; });
    const [fx, fy] = await pg.evaluate(([a, c]) => api.sketch.client("side", a, c), [b.side[iTop][0], b.side[iTop][1]]);
    const [tx, ty] = await pg.evaluate(([a, c]) => api.sketch.client("side", a, c), [b.side[iTop][0] - 10, b.side[iTop][1]]);
    await pg.mouse.move(fx, fy); await pg.mouse.down(); for (let k = 1; k <= 10; k++) await pg.mouse.move(fx + (tx - fx) * k / 10, fy); await pg.mouse.up(); await pg.waitForTimeout(80);
    const dragged = bodyOf(await pg.evaluate(() => api.spec));
    const changed = dragged.side.map((p, i) => JSON.stringify(p) !== JSON.stringify(b.side[i]) ? i : -1).filter((i) => i >= 0);
    check("dragging a point moves that point only", changed.length === 1 && changed[0] === iTop && Math.abs(dragged.side[iTop][0] - (b.side[iTop][0] - 10)) < 1, `changed ${JSON.stringify(changed)}, now ${JSON.stringify(dragged.side[iTop])}`);
    // double-tap toggles sharp
    const iSoft = dragged.side.findIndex((p) => !p[2]);
    const [sx, sy] = await pg.evaluate(([a, c]) => api.sketch.client("side", a, c), dragged.side[iSoft]);
    await pg.mouse.click(sx, sy); await pg.waitForTimeout(60); await pg.mouse.click(sx, sy); await pg.waitForTimeout(80);
    const tapped = bodyOf(await pg.evaluate(() => api.spec));
    check("double-tap makes a point sharp", tapped.side[iSoft][2] === 1 && tapped.side.length === dragged.side.length);
    const ms1 = await pg.evaluate(() => __ms.slice());
    console.log(`     (part 1 live updates: ${ms1.length}; slowest at #${ms1.indexOf(Math.max(...ms1))} of the stroke and drag sequence)`);

    // ---- 2. pebble plan ----
    await mount(pg, soft);
    const plan = [];
    for (let k = 0; k <= 120; k++) { const t = (k / 120) * 2 * Math.PI; plan.push([80 * Math.cos(t), 52 * Math.sin(t) * (1 - 0.16 * Math.cos(t)) + 4 * Math.cos(2 * t)]); }
    await stroke(pg, "plan", plan);
    spec = await pg.evaluate(() => api.spec); b = bodyOf(spec);
    m = await renderViews(pg, spec, { size: 512, mask: true, parts: false }); r = await compare(pg, await polygon(pg, plan, true), m.top);
    check("2. 3D top view matches the drawn pebble plan", r.iou >= 0.97 && r.dev <= 0.02, `IoU ${r.iou.toFixed(3)}, outline deviation ${(r.dev * 100).toFixed(2)}%`);
    const v2 = await pg.evaluate(() => api.validate());
    check("2. the validator flags the top button now hanging off the narrower pebble", v2.errors.some((e) => e.includes('"pair"') && e.includes("top surface")), v2.errors.join(" | "));
    const size = await pg.evaluate(() => SpecCore.bounds(api.spec).size);
    check("2. the body takes the drawn plan's size (160 x 109 mm)", Math.abs(size[0] - 160) < 3 && Math.abs(size[2] - 109) < 4, `${size.map((v) => v.toFixed(1)).join(" x ")} mm (w x h x d)`);
    check("2. a smooth stroke stays smooth (no stray corners)", b.plan.filter((p) => p[2]).length <= 1, `${b.plan.filter((p) => p[2]).length} sharp of ${b.plan.length} points`);
    const ms = ms1.concat(await pg.evaluate(() => __ms.slice())).sort((p, q) => p - q);
    check("3D updates live in under 50 ms", ms.length > 20 && ms[ms.length - 1] < 50, `${ms.length} live updates, median ${ms[ms.length >> 1].toFixed(1)} ms, slowest ${ms.slice(-4).reverse().map((v) => v.toFixed(1)).join(", ")} ms`);

    // ---- the first touch keeps every recipe's form ----
    for (const f of fs.readdirSync(RECIPES).filter((x) => x.endsWith(".json")).sort()) {
      const orig = readSpec(path.join(RECIPES, f));
      const conv = await pg.evaluate((s) => {
        const out = JSON.parse(JSON.stringify(s)), list = out.bodies || [out.body];
        list.forEach((b, i) => { const c = SpecSketch.derive(s, i); const nb = { id: b.id, shape: "sketchBody", side: c.side, plan: c.plan, front: c.front, locked: [] };
          ["y", "x", "z", "wall", "material"].forEach((k) => { if (b[k] !== undefined) nb[k] = b[k]; }); if (out.bodies) out.bodies[i] = nb; else out.body = nb; });
        return out; }, orig);
      const a = await renderViews(pg, orig, { size: 512, mask: true }), c = await renderViews(pg, conv, { size: 512, mask: true });
      let worst = { iou: 1, dev: 0 };
      for (const v of ["front", "side", "top"]) { const x = await compare(pg, a[v], c[v]); worst = { iou: Math.min(worst.iou, x.iou), dev: Math.max(worst.dev, x.dev) }; }
      check(`first touch keeps the form: ${f}`, worst.iou >= 0.97 && worst.dev <= 0.015, `worst IoU ${worst.iou.toFixed(3)}, deviation ${(worst.dev * 100).toFixed(2)}%`);
    }
    if (errs.length) check("no browser errors", false, errs.join(" | "));
  } finally { await browser.close(); }
  console.log(failed ? `${failed} failed` : "all passed");
  process.exitCode = failed ? 1 : 0;
})().catch((e) => { console.error("test crashed: " + e.stack); process.exit(1); });
