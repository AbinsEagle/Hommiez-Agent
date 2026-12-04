#!/usr/bin/env node
// curve.js: read and edit the drawn curves of a sketchBody by name, the way a designer talks about them.
//
//   curve.js <spec.json> show [--body <id>]
//   curve.js <spec.json> <side|plan|front> <operation> [options] [--body <id>] [--asked "<the user's words>"] [--dry]
//
// Curves: side = [z, y] seen from the side (front on the right), plan = [x, z] seen from above (front at the bottom),
//         front = [x, y] seen from the front. A third value 1 makes a point sharp.
// Operations:
//   chamfer <corner> --steeper <mm> | --shallower <mm> | --taller <mm> | --shorter <mm> | --inset <mm> --height <mm> | --angle <deg>
//       corners: side top-front top-back bottom-front bottom-back; front top-left top-right bottom-left bottom-right;
//                plan front-left front-right back-left back-right.
//       inset = the cut along the top (or bottom) edge, height = the cut down the face. steeper/shallower move only the point on the
//       top edge (inset smaller/larger); taller/shorter move only the point on the face.
//   undercut <front|back> --deeper <mm> | --shallower <mm> | --depth <mm> --height <mm>      (side curve; on front: left|right)
//   move --points 3,4 --by <da>,<db>     set --point 3 --to <a>,<b>     sharp --points 3,4     smooth --points 3,4
//   to-sketch                            turn a parametric body into a sketchBody with the same form (no curve name needed)
// A curve in the body's "locked" list was drawn by the user. It is only changed with --asked "<the user's words>", which you
// pass only when the user asked for this curve or a feature on it in this request. Locked curves stay locked.
// After an edit the other two curves are stretched to keep sizes in agreement (never a locked one: that is reported), the spec
// is validated and saved only if it passes (exit 1 otherwise). --dry prints the result without saving.
"use strict";
const fs = require("fs");
const { core, readSpec } = require("./lib");
const C = core(), { r1, extent } = C.curves;

const die = (msg, code) => { console.error(msg); process.exit(code || 2); };
function args(argv) {
  const o = { _: [] };
  for (let i = 0; i < argv.length; i++) { const a = argv[i];
    if (a.startsWith("--")) { const k = a.slice(2), v = argv[i + 1]; if (v === undefined || v.startsWith("--") && !/^--?\d/.test(v)) o[k] = true; else { o[k] = v; i++; } }
    else o._.push(a); }
  return o;
}
const num = (v, name) => { const x = Number(v); if (!isFinite(x)) die(`--${name} needs a number in mm, got ${v}`); return x; };
const pair = (v, name) => { const p = String(v).split(",").map(Number); if (p.length !== 2 || !p.every(isFinite)) die(`--${name} needs two numbers like 0,-5`); return p; };
const idxs = (v, n) => { const p = String(v).split(",").map((x) => parseInt(x, 10)); if (!p.length || p.some((i) => !(i >= 0 && i < n))) die(`--points must be indices 0..${n - 1} (see show)`); return p; };
const fmtP = (p) => `[${r1(p[0])}, ${r1(p[1])}]`;
const deg = (h, i) => (Math.atan2(h, i) * 180 / Math.PI).toFixed(1);

/* the same layout as tools/show.py dump_spec: indented, each point on one line */
function dump(spec) {
  let t = JSON.stringify(spec, null, 2);
  t = t.replace(/\[\s*(-?[\d.eE+-]+(?:,\s*-?[\d.eE+-]+)*)\s*\]/g, (m, g) => "[" + g.split(",").map((x) => x.trim()).join(", ") + "]");
  t = t.replace(/\[\s*("[^"\n]*"(?:,\s*"[^"\n]*")*)\s*\]/g, (m, g) => "[" + g.replace(/,\s+/g, ", ") + "]");
  return t + "\n";
}

/* ---------- reading a curve like a designer: edges, corners, chamfers, undercuts ---------- */
const AX = { side: ["z", "y"], plan: ["x", "z"], front: ["x", "y"] };
const CORNERS = {
  side: { "top-front": [1, 1], "top-back": [-1, 1], "bottom-front": [1, -1], "bottom-back": [-1, -1] },
  front: { "top-left": [-1, 1], "top-right": [1, 1], "bottom-left": [-1, -1], "bottom-right": [1, -1] },
  plan: { "front-left": [-1, 1], "front-right": [1, 1], "back-left": [-1, -1], "back-right": [1, -1] },
};
const tolOf = (c) => { const A = extent(c, 0), B = extent(c, 1); return Math.max(0.5, 0.01 * Math.max(A[1] - A[0], B[1] - B[0])); };

function chamferAt(c, sa, sb) {
  const A = extent(c, 0), B = extent(c, 1), tol = tolOf(c), K = [sa > 0 ? A[1] : A[0], sb > 0 ? B[1] : B[0]], n = c.length;
  const onTop = c.map((p, i) => i).filter((i) => Math.abs(c[i][1] - K[1]) <= tol);     // the top (or bottom) edge
  const onFace = c.map((p, i) => i).filter((i) => Math.abs(c[i][0] - K[0]) <= tol);    // the face at that side
  if (!onTop.length || !onFace.length) return { K, kind: "none" };
  const P = onTop.reduce((a, b) => Math.abs(c[b][0] - K[0]) < Math.abs(c[a][0] - K[0]) ? b : a);   // end of the top edge nearest the corner
  const Q = onFace.reduce((a, b) => Math.abs(c[b][1] - K[1]) < Math.abs(c[a][1] - K[1]) ? b : a);  // end of the face nearest the corner
  if (P === Q) return { K, kind: "corner", P, Q, inset: 0, height: 0 };
  const adj = (P + 1) % n === Q || (Q + 1) % n === P;
  const inset = Math.abs(K[0] - c[P][0]), height = Math.abs(K[1] - c[Q][1]);
  return { K, kind: adj ? "chamfer" : "rounded", P, Q, inset, height, between: adj ? 0 : Math.min((Q - P + n) % n, (P - Q + n) % n) - 1 };
}
/* an undercut: the bottom of the face recedes before it meets the floor. side: front = +z; front curve: right = +x */
function undercutAt(c, sa) {
  const A = extent(c, 0), B = extent(c, 1), tol = tolOf(c), n = c.length, faceA = sa > 0 ? A[1] : A[0];
  const face = c.map((p, i) => i).filter((i) => Math.abs(c[i][0] - faceA) <= tol);
  if (!face.length) return null;
  const F = face.reduce((a, b) => c[b][1] < c[a][1] ? b : a);                   // the lowest point of the face
  if (c[F][1] - B[0] <= tol) return { F, kind: "none", height: 0, depth: 0, pts: [] };
  for (const dir of [1, -1]) {                                                   // walk down from F to the floor
    const pts = []; let i = F, ok = false;
    for (let k = 0; k < n; k++) { i = (i + dir + n) % n; pts.push(i); if (Math.abs(c[i][1] - B[0]) <= tol) { ok = true; break; } if (c[i][1] > c[F][1] + tol) break; }
    if (ok) { const depth = Math.max(...pts.map((j) => sa * (faceA - c[j][0]))); return { F, kind: "undercut", pts, height: c[F][1] - B[0], depth, faceA }; }
  }
  return null;
}

function describe(name, c) {
  const out = [], A = AX[name];
  c.forEach((p, i) => out.push(`    ${String(i).padStart(2)}  ${A[0]} ${String(r1(p[0])).padStart(7)}  ${A[1]} ${String(r1(p[1])).padStart(7)}  ${p[2] ? "sharp" : "smooth"}`));
  const ea = extent(c, 0), eb = extent(c, 1);
  out.push(`    size: ${A[0]} ${r1(ea[0])}..${r1(ea[1])} (${r1(ea[1] - ea[0])} mm), ${A[1]} ${r1(eb[0])}..${r1(eb[1])} (${r1(eb[1] - eb[0])} mm)`);
  const under = name === "plan" ? {} : { [name === "side" ? "bottom-front" : "bottom-right"]: undercutAt(c, 1), [name === "side" ? "bottom-back" : "bottom-left"]: undercutAt(c, -1) };
  Object.entries(CORNERS[name]).forEach(([k, [sa, sb]]) => { const ch = chamferAt(c, sa, sb);
    if (under[k] && under[k].kind === "undercut") return;                     // described below as an undercut
    if (ch.kind === "chamfer") out.push(`    chamfer ${k}: inset ${r1(ch.inset)} mm, height ${r1(ch.height)} mm, ${deg(ch.height, ch.inset)} degrees from horizontal (points ${ch.P} on the edge, ${ch.Q} on the face)`);
    else if (ch.kind === "rounded") out.push(`    corner ${k}: rounded over ${ch.between} point${ch.between === 1 ? "" : "s"} (inset ${r1(ch.inset)} mm, height ${r1(ch.height)} mm)`);
    else if (ch.kind === "corner") out.push(`    corner ${k}: sharp (point ${ch.P})`); });
  if (name !== "plan") [[1, name === "side" ? "front" : "right"], [-1, name === "side" ? "back" : "left"]].forEach(([sa, label]) => { const u = undercutAt(c, sa);
    if (u && u.kind === "undercut") out.push(`    undercut ${label}: ${r1(u.height)} mm high, ${r1(u.depth)} mm deep (points ${u.pts.join(", ")}; face starts at point ${u.F})`); });
  return out.join("\n");
}

/* ---------- main ---------- */
const o = args(process.argv.slice(2));
const [file, curveName, op, sub] = o._;
if (!file) die("usage: curve.js <spec.json> show | <side|plan|front> <operation> ... (see the top of this file)");
const spec = readSpec(file), list = C.bodies(spec);
if (!list.length) die("the spec has no body");
let bi = 0;
if (o.body) { bi = list.findIndex((b) => b.id === o.body); if (bi < 0) die(`no body with id "${o.body}". Bodies: ${list.map((b) => b.id || "(no id)").join(", ")}`); }
else if (list.length > 1) { const s = list.findIndex((b) => b.shape === "sketchBody"); bi = s >= 0 ? s : 0; }
const where = list[bi].id ? `"${list[bi].id}"` : `body ${bi + 1}`;

if (curveName === "show") {
  const b = list[bi], cur = C.curves.derive(spec, bi);
  console.log(`${file}: ${where} is a ${b.shape}${b.shape === "sketchBody" ? "" : " (curves below are derived from its fields; edit the fields, or run to-sketch first)"}`);
  console.log(`locked (drawn by the user): ${(b.locked || []).length ? b.locked.join(", ") : "none"}`);
  for (const k of ["side", "plan", "front"]) console.log(`  ${k}${(b.locked || []).includes(k) ? " (locked)" : ""}:\n` + describe(k, cur[k]));
  process.exit(0);
}
if (curveName === "to-sketch") {
  if (list[bi].shape === "sketchBody") die(`${where} is already a sketchBody`, 0);
  const next = C.curves.toSketch(spec, bi), v = C.validate(next);
  if (!o.dry && v.ok) fs.writeFileSync(file, dump(next));
  console.log(`${where}: ${list[bi].shape} turned into a sketchBody with the same form${o.dry ? " (dry run, not saved)" : v.ok ? "" : " (fails validation, not saved)"}. validate: ${v.ok ? "PASS" : "FAIL"}`);
  v.errors.forEach((e) => console.log("  error: " + e));
  process.exit(v.ok ? 0 : 1);
}
if (!["side", "plan", "front"].includes(curveName)) die(`the curve must be side, plan or front, got "${curveName}"`);
if (!op) die("which operation? chamfer, undercut, move, set, sharp, smooth (see the top of this file)");
const b0 = list[bi];
if (b0.shape !== "sketchBody") die(`${where} is a ${b0.shape}: change its fields instead (see reference/dsl.md), which keeps it parametric. ` +
  `Only if the change needs a free curve, run: curve.js ${file} to-sketch`, 4);
if ((b0.locked || []).includes(curveName) && !o.asked)
  die(`The ${curveName} curve of ${where} was drawn by the user (locked). Do not change it unless they asked for this curve or a feature on it. ` +
    `If they did, repeat the command with --asked "<their words>".`, 3);

const next = JSON.parse(JSON.stringify(spec)), body = C.bodies(next)[bi], before = body[curveName].map((p) => p.slice());
let c = body[curveName].map((p) => p.slice()), summary = "";

if (op === "chamfer") {
  const corner = sub, signs = CORNERS[curveName][corner];
  if (!signs) die(`corner for the ${curveName} curve: ${Object.keys(CORNERS[curveName]).join(", ")}`);
  const [sa, sb] = signs, ch = chamferAt(c, sa, sb);
  if (ch.kind === "none") die(`no ${corner} corner found on the ${curveName} curve (see show)`);
  if (ch.kind === "rounded") die(`the ${corner} corner is rounded over ${ch.between} points, not a chamfer. Use --inset and --height to replace it with a straight chamfer, or move points.`, 2);
  let inset = ch.inset, height = ch.height;
  if (o.steeper !== undefined) inset -= num(o.steeper, "steeper");
  if (o.shallower !== undefined) inset += num(o.shallower, "shallower");
  if (o.taller !== undefined) height += num(o.taller, "taller");
  if (o.shorter !== undefined) height -= num(o.shorter, "shorter");
  if (o.inset !== undefined) inset = num(o.inset, "inset");
  if (o.height !== undefined) height = num(o.height, "height");
  if (o.angle !== undefined) { const a = num(o.angle, "angle"); if (!(a > 0 && a < 90)) die("--angle is degrees from horizontal, between 0 and 90"); inset = height / Math.tan(a * Math.PI / 180); }
  if (inset < 0.5 || height < 0.5) die(`that leaves a chamfer of inset ${r1(inset)} mm and height ${r1(height)} mm: nothing left to cut. ` +
    `It is now inset ${r1(ch.inset)}, height ${r1(ch.height)} (${deg(ch.height, ch.inset)} degrees). To make it steeper by more, make it taller instead (--taller).`);
  const K = ch.K, Pn = [r1(K[0] - sa * inset), r1(K[1]), 1], Qn = [r1(K[0]), r1(K[1] - sb * height), 1];
  if (ch.kind === "corner") { c.splice(ch.P, 1, ...(chamferOrder(c, ch.P, sa, sb) ? [Qn, Pn] : [Pn, Qn])); }
  else { c[ch.P] = Pn; c[ch.Q] = Qn; }
  summary = `${curveName} chamfer ${corner}: inset ${r1(ch.inset)} -> ${r1(inset)} mm, height ${r1(ch.height)} -> ${r1(height)} mm, ` +
    `${ch.kind === "corner" ? "new" : deg(ch.height, ch.inset) + " ->"} ${deg(height, inset)} degrees from horizontal.`;
} else if (op === "undercut") {
  if (curveName === "plan") die("an undercut is on the side curve (front or back) or the front curve (left or right)");
  const sideName = sub || (curveName === "side" ? "front" : "right"), sa = { front: 1, back: -1, right: 1, left: -1 }[sideName];
  if (!sa) die("undercut where? side curve: front or back; front curve: left or right");
  const u = undercutAt(c, sa);
  if (!u) die(`cannot find the ${sideName} face on the ${curveName} curve (see show)`);
  if (u.kind === "none") {
    if (o.depth === undefined || o.height === undefined) die(`there is no undercut at the ${sideName}: the face goes down to the floor. Create one with --depth <mm> --height <mm>.`);
    const D = num(o.depth, "depth"), H = num(o.height, "height"), A = u.F, fa = c[A][0], fb = c[A][1];
    const arc = [0, 30, 60, 90].map((t) => { const r = t * Math.PI / 180; return [r1(fa - sa * D * Math.sin(r)), r1(fb + H * Math.cos(r))]; });
    arc[0][2] = 1; arc[3][2] = 1;
    const nextI = (A + 1) % c.length, goingUp = c[nextI][1] > fb + 0.01;      // keep the curve's direction: face side first if we walk up
    c.splice(A, 1, ...(goingUp ? arc.slice().reverse() : arc));
    summary = `${curveName} undercut ${sideName}: new, ${r1(H)} mm high and ${r1(D)} mm deep (a curved scoop under the face).`;
  } else {
    const delta = o.deeper !== undefined ? num(o.deeper, "deeper") : o.shallower !== undefined ? -num(o.shallower, "shallower") :
      o.depth !== undefined ? num(o.depth, "depth") - u.depth : die("say how much: --deeper <mm>, --shallower <mm> or --depth <mm>");
    if (u.depth + delta < 0) die(`the undercut is ${r1(u.depth)} mm deep; it cannot get ${r1(-delta)} mm shallower`);
    const R = u.depth || 1;
    u.pts.forEach((j) => { const rec = sa * (u.faceA - c[j][0]), k = u.depth > 0.01 ? rec / R : 1; c[j] = [r1(c[j][0] - sa * delta * k), c[j][1]].concat(c[j][2] ? [1] : []); });
    summary = `${curveName} undercut ${sideName}: depth ${r1(u.depth)} -> ${r1(u.depth + delta)} mm, height ${r1(u.height)} mm (unchanged); the face above it does not move.`;
  }
} else if (op === "move") {
  const ii = idxs(o.points, c.length), [da, db] = pair(o.by, "by");
  ii.forEach((i) => { c[i] = [r1(c[i][0] + da), r1(c[i][1] + db)].concat(c[i][2] ? [1] : []); });
  summary = `${curveName}: moved point${ii.length > 1 ? "s" : ""} ${ii.join(", ")} by ${da}, ${db} mm.`;
} else if (op === "set") {
  const i = idxs(o.point, c.length)[0], [a, b] = pair(o.to, "to");
  c[i] = [r1(a), r1(b)].concat(c[i][2] ? [1] : []); summary = `${curveName}: point ${i} set to ${fmtP(c[i])}.`;
} else if (op === "sharp" || op === "smooth") {
  const ii = idxs(o.points, c.length); ii.forEach((i) => { c[i] = op === "sharp" ? [c[i][0], c[i][1], 1] : [c[i][0], c[i][1]]; });
  summary = `${curveName}: point${ii.length > 1 ? "s" : ""} ${ii.join(", ")} now ${op}.`;
} else die(`unknown operation "${op}"`);

function chamferOrder(cur, i, sa, sb) {               // inserting two points at a corner: which comes first along the curve
  const n = cur.length, prev = cur[(i - 1 + n) % n];
  return Math.abs(prev[0] - cur[i][0]) < Math.abs(prev[1] - cur[i][1]);   // arriving along the face: the face point first
}

body[curveName] = c;
const moved = c.length === before.length ? c.map((p, i) => JSON.stringify(p) !== JSON.stringify(before[i]) ? i : -1).filter((i) => i >= 0) : null;
// the other curves follow only if this edit changed this curve's size: never "fix" an old mismatch nobody asked about
const sameSize = [0, 1].every((k) => { const a = extent(before, k), z = extent(c, k); return Math.abs(a[0] - z[0]) < 0.05 && Math.abs(a[1] - z[1]) < 0.05; });
const notes = sameSize ? [] : C.curves.sync(body, curveName, true);
const v = C.validate(next);
if (!o.dry && v.ok) fs.writeFileSync(file, dump(next));     // a result that fails validation is never saved over the user's spec
console.log(summary);
if (moved) console.log(`  changed: ${moved.length ? moved.map((i) => `point ${i} ${fmtP(before[i])} -> ${fmtP(c[i])}`).join("; ") : "nothing"}`);
else console.log(`  the curve now has ${c.length} points (was ${before.length})`);
notes.forEach((n) => console.log(n.conflict
  ? `  CONFLICT: the ${n.curve} curve is locked (drawn by the user) at ${n.axis} ${r1(n.have[0])}..${r1(n.have[1])}, but this curve now spans ${r1(n.want[0])}..${r1(n.want[1])}. The body follows the overlap. Ask the user whether to change the ${n.curve} curve too.`
  : `  the ${n.curve} curve was stretched to match: ${n.axis} ${r1(n.have[0])}..${r1(n.have[1])} -> ${r1(n.want[0])}..${r1(n.want[1])}`));
if (!notes.length) console.log("  the other curves are unchanged");
if ((b0.locked || []).includes(curveName)) console.log(`  the ${curveName} curve is the user's (locked); changed because they asked: "${String(o.asked).slice(0, 120)}"`);
console.log(`validate: ${v.ok ? "PASS" : "FAIL"}${o.dry ? " (dry run, not saved)" : v.ok ? ", saved " + file : ", NOT saved: change the edit so the errors below go away"}`);
v.errors.forEach((e) => console.log("  error: " + e)); v.warnings.forEach((w) => console.log("  warning: " + w));
process.exit(v.ok ? 0 : 1);
