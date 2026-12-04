#!/usr/bin/env node
// curve.test.js: the agent's curve tool on a spec whose side curve the user drew (evals/fixtures/drawn-console.json).
//   3. "Make the top chamfer 10 mm steeper" changes only the side curve's top point.
//   A drawn (locked) curve is refused unless the user asked; "make the side profile undercut deeper" moves only the undercut;
//   sizes stay in agreement without touching locked curves; parametric bodies are edited by their fields instead.
// Run from .claude/skills/hommiez-design: node evals/curve.test.js
"use strict";
const fs = require("fs"), os = require("os"), path = require("path"), { spawnSync } = require("child_process");
const TOOL = path.join(__dirname, "..", "scripts", "curve.js"), FIX = path.join(__dirname, "fixtures", "drawn-console.json");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "curve-test-"));
let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? ": " + detail : ""}`); if (!ok) failed++; };
const fresh = (src) => { const f = path.join(tmp, "spec.json"); fs.copyFileSync(src || FIX, f); return f; };
const run = (...a) => spawnSync("node", [TOOL, ...a], { encoding: "utf8" });
const read = (f) => JSON.parse(fs.readFileSync(f, "utf8")).body;
const diff = (a, b) => a.map((p, i) => JSON.stringify(p) !== JSON.stringify(b[i]) ? i : -1).filter((i) => i >= 0);
const orig = read(FIX);

try {
  let f = fresh(), r = run(f, "side", "chamfer", "top-front", "--steeper", "10");
  check("a drawn (locked) curve is refused without the user's words", r.status === 3 && JSON.stringify(read(f)) === JSON.stringify(orig), r.stderr.trim().split("\n")[0]);

  r = run(f, "side", "chamfer", "top-front", "--steeper", "10", "--asked", "Make the top chamfer 10 mm steeper");
  let b = read(f), d = diff(b.side, orig.side);
  check("3. 'Make the top chamfer 10 mm steeper' changes only the side curve's top point", r.status === 0 && d.length === 1 && d[0] === 6 &&
    JSON.stringify(b.side[6]) === JSON.stringify([54, 42, 1]), r.stdout.split("\n").slice(0, 2).join(" | "));
  check("3. the plan and front curves are untouched, the side stays locked", JSON.stringify(b.plan) === JSON.stringify(orig.plan) &&
    JSON.stringify(b.front) === JSON.stringify(orig.front) && JSON.stringify(b.locked) === '["side"]');

  f = fresh(); r = run(f, "side", "undercut", "front", "--deeper", "8", "--asked", "make the side profile undercut deeper");
  b = read(f); d = diff(b.side, orig.side);
  check("'make the side profile undercut deeper' moves only the undercut points", r.status === 0 && JSON.stringify(d) === "[1,2,3]" &&
    b.side[1][0] === 27 && JSON.stringify(b.side[4]) === JSON.stringify(orig.side[4]), `${r.stdout.split("\n")[0]} | changed ${JSON.stringify(d)}`);

  f = fresh(); r = run(f, "front", "move", "--points", "1,2", "--by", "0,8");
  b = read(f);
  check("a taller front does not stretch the locked side; the conflict is reported", r.status === 0 && /CONFLICT: the side curve is locked/.test(r.stdout) &&
    JSON.stringify(b.side) === JSON.stringify(orig.side), r.stdout.split("\n").find((l) => l.includes("CONFLICT")));

  f = fresh(); r = run(f, "plan", "move", "--points", "0,1,2,9,10,11", "--by", "10,0");
  b = read(f);
  check("a wider plan stretches the unlocked front to match", r.status === 0 && Math.max(...b.front.map((p) => p[0])) === 100, r.stdout.split("\n").find((l) => l.includes("stretched")));

  f = fresh(); r = run(f, "side", "chamfer", "top-front", "--steeper", "10", "--asked", "steeper", "--dry");
  check("--dry does not save", r.status === 0 && JSON.stringify(read(f)) === JSON.stringify(orig));

  f = fresh(path.join(__dirname, "..", "reference", "recipes", "chamfered-slab.json")); r = run(f, "side", "chamfer", "top-front", "--steeper", "5");
  check("a parametric body is edited by its fields, not by curves", r.status === 4 && /change its fields/.test(r.stderr), r.stderr.trim().slice(0, 110) + "...");

  f = fresh(); r = run(f, "side", "set", "--point", "6", "--to", "30,-10", "--asked", "move the top corner");
  check("an edit that makes the curve cross itself fails and is not saved", r.status === 1 && /crosses itself/.test(r.stdout) &&
    JSON.stringify(read(f)) === JSON.stringify(orig), r.stdout.split("\n").find((l) => l.includes("crosses")));

  r = run(FIX, "show");
  check("show names the features in designer terms", /chamfer top-front: inset 16 mm, height 12 mm, 36\.9 degrees/.test(r.stdout) && /undercut front: 15 mm high, 25 mm deep/.test(r.stdout));
} finally { fs.rmSync(tmp, { recursive: true, force: true }); }
console.log(failed ? `${failed} failed` : "all passed");
process.exitCode = failed ? 1 : 0;
