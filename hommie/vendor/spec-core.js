/* Hommiez design spec: the geometry core, shared by the browser viewer and the Node scripts (validate, render, evals).
   No dependencies. Units are millimetres. Y is up, +Z is the front, +X is the right side.

   Every body is a LOFT: a plan outline (the TOP view shape) swept up the height, scaled at each height to the width
   of the FRONT section and the depth of the SIDE profile. So each shape is really three orthographic curves, which is how
   industrial designers define form. rings(body) returns that sweep as a list of sections:
     {y, w, d, cx, cz, sharp, apex}   width w along X, depth d along Z, centred at (cx, cz), at height y.
   sharp = a crease at this height (chamfer edge, step); apex = a closing ring that may be tiny (dome top, wedge ridge). */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.SpecCore = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const MIN_WALL = 1.5, EPS = 0.05;
  const num = (v) => typeof v === "number" && isFinite(v);

  /* ---------- shapes: fields, defaults and ranges (the DSL reference is generated from this table) ---------- */
  const D = (def, min, max, help) => ({ def, min, max, help });
  const COMMON = {
    width: D(null, 2, 3000, "size along X (left to right)"),
    depth: D(null, 2, 3000, "size along Z (back to front)"),
    height: D(null, 1, 3000, "size along Y (up)"),
    y: D(null, -3000, 3000, "height of the base; leave out to stack on the body below"),
    x: D(0, -3000, 3000, "centre offset along X"),
    z: D(0, -3000, 3000, "centre offset along Z"),
    wall: D(2.0, 0.5, 20, "shell thickness, must be at least 1.5"),
  };
  const SHAPES = {
    box: { plan: "rect", fields: { radius: D(0, 0, 500, "plan corner radius (vertical edges)") },
      help: "Straight box. With radius it has rounded vertical edges." },
    softBox: { plan: "rect", fields: { radius: D(8, 0, 500, "plan corner radius"), edge: D(6, 0, 200, "rounding of the top and bottom edges"),
      edgeBottom: D(null, 0, 200, "bottom edge rounding if different from edge") },
      help: "Box with every edge rounded: the friendly appliance look." },
    chamferedSlab: { plan: "rect", fields: { radius: D(0, 0, 500, "plan corner radius"), chamfer: D(6, 0, 500, "how far the top edge is cut in"),
      chamferHeight: D(null, 0, 500, "how far down the cut goes (default = chamfer, a 45 degree cut)"),
      chamferFaces: D(["front", "back", "left", "right"], null, null, "which top edges are cut: any of front, back, left, right") },
      help: "Slab with a cut top edge. Chamfer only the front for a console that leans toward the user." },
    doubleChamferSlab: { plan: "rect", fields: { radius: D(0, 0, 500, "plan corner radius"),
      chamferTop: D(6, 0, 500, "top edge cut-in"), chamferTopHeight: D(null, 0, 500, "top cut height (default = chamferTop)"),
      chamferBottom: D(4, 0, 500, "bottom edge cut-in"), chamferBottomHeight: D(null, 0, 500, "bottom cut height (default = chamferBottom)"),
      undercut: D(0, 0, 500, "inset of the plinth under the body; 0 = none"), undercutHeight: D(0, 0, 500, "height of that plinth"),
      undercutCurve: D(false, null, null, "true = the undercut curves in (quarter ellipse) instead of a step") },
      help: "Slab cut at the top and bottom edges, optionally floating on a recessed plinth (undercut)." },
    pebble: { plan: "super", fields: { roundness: D(2.6, 2, 12, "plan squareness: 2 = ellipse, 4 = squircle, 10 = nearly a rounded rectangle"),
      crown: D(0.55, 0.1, 1, "how domed the top is: 1 = a full half-ellipse, 0.1 = nearly flat"),
      foot: D(0.8, 0.3, 1, "size of the flat underside as a share of the full plan"),
      belly: D(0.35, 0.05, 0.9, "height of the widest point as a share of the height") },
      help: "River-stone: soft plan, widest low down, domed top, flat underside to sit on." },
    wedge: { plan: "rect", fields: { radius: D(0, 0, 500, "plan corner radius"), heightBack: D(null, 1, 3000, "height at the back (height is the front)"),
      topDepth: D(0, 0, 3000, "depth of a flat strip left at the top back") },
      help: "Front is lower than the back; the top slopes down toward the user. height is the FRONT height." },
    tower: { plan: "rect", fields: { radius: D(0, 0, 500, "plan corner radius"), taper: D(1, 0.2, 1.5, "top size as a share of the bottom size") },
      help: "Tall vertical body, optionally tapering. For speakers, purifiers, lamps." },
    dome: { plan: "super", fields: { roundness: D(2, 2, 12, "plan squareness (2 = round)"), apexFlat: D(0, 0, 0.9, "flat top as a share of the width") },
      help: "Half-ellipsoid on a flat base." },
    sketchBody: { plan: "points", fields: {
      side: D(null, null, null, "side profile, points [z, y] (or [z, y, 1] for a sharp point), outline of the body seen from the right"),
      plan: D(null, null, null, "top plan, points [x, z] (or [x, z, 1]), outline seen from above"),
      front: D(null, null, null, "front section, points [x, y] (or [x, y, 1]), outline seen from the front"),
      locked: D([], null, null, "curves the user drew by hand: side, plan or front; the agent must not change them unless asked") },
      help: "Defined by the three drawn curves. The plan is swept up the height and scaled to the front width and side depth." },
  };
  const PARTS = {
    grille: { help: "Row of slots, e.g. a speaker grille", fields: { width: D(30, 2, 1000, "overall width"), height: D(20, 2, 1000, "overall height"),
      slots: D(6, 1, 200, "number of slots"), slotWidth: D(2, 0.5, 50, "width of each slot"), depth: D(1, 0, 50, "recess depth"), through: D(true, null, null, "slots cut through the wall") } },
    button: { help: "Round push button", fields: { diameter: D(12, 2, 200, "diameter"), proud: D(1.5, -10, 30, "how far it stands out (negative = sunk)") } },
    slot: { help: "Rectangular opening or recess (port, card slot, vent)", fields: { width: D(20, 1, 1000, "width"), height: D(4, 0.5, 1000, "height"),
      depth: D(0.5, 0, 100, "recess depth"), through: D(false, null, null, "cuts through the wall") } },
  };
  const PART_COMMON = { face: D("front", null, null, "front, back, left, right or top"), y: D(null, -3000, 3000, "centre height (not used on top)"),
    x: D(0, -3000, 3000, "offset along X (front/back/top)"), z: D(0, -3000, 3000, "offset along Z (left/right/top)"),
    body: D(null, null, null, "id of the body it sits on (default: the one at its height)"), material: D(null, null, null, "material name") };
  const MATERIALS = { "abs-white": "#EDEBE6", "abs-grey": "#8C8F94", "abs-black": "#2A2B2E", "abs-sand": "#D8CBB4", teak: "#A8693A",
    oak: "#C9A06A", walnut: "#6B4A33", aluminium: "#B9BEC4", steel: "#8E949B", rubber: "#26272A", glass: "#9FC3D1", "accent-orange": "#E8772E",
    "accent-green": "#4FB286" };

  /* ---------- small maths ---------- */
  const lerp = (a, b, t) => a + (b - a) * t;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function opt(body, k) { const f = (SHAPES[body.shape] || {}).fields || {}; const v = body[k]; return v === undefined || v === null ? (f[k] ? f[k].def : COMMON[k] && COMMON[k].def) : v; }

  /* Centripetal Catmull-Rom through points, with sharp corners: [[a,b,(1)]...] -> dense polyline [[a,b,sharp]].
     Centripetal (alpha 0.5) does not overshoot or loop the way the uniform kind does. A sharp point gets a phantom
     neighbour on the straight line through it, so the curve leaves it without bending: two sharp points make a straight edge. */
  function smooth(pts, closed, per) {
    per = per || 8;
    const n = pts.length; if (n < 2) return pts.map((p) => [p[0], p[1], 1]);
    const out = [], P = (i) => pts[closed ? (i + n) % n : clamp(i, 0, n - 1)];
    const segs = closed ? n : n - 1, ext = (a, b) => [2 * a[0] - b[0], 2 * a[1] - b[1]];
    const dist = (a, b) => Math.max(1e-6, Math.pow(Math.hypot(b[0] - a[0], b[1] - a[1]), 0.5));
    for (let i = 0; i < segs; i++) {
      const p1 = P(i), p2 = P(i + 1);
      const s1 = !!p1[2] || (!closed && i === 0), s2 = !!p2[2] || (!closed && i + 1 === n - 1);
      const p0 = s1 ? ext(p1, p2) : P(i - 1), p3 = s2 ? ext(p2, p1) : P(i + 2);
      const t0 = 0, t1 = t0 + dist(p0, p1), t2 = t1 + dist(p1, p2), t3 = t2 + dist(p2, p3);
      out.push([p1[0], p1[1], p1[2] ? 1 : 0]);
      for (let k = 1; k < per; k++) {
        const t = t1 + (t2 - t1) * k / per, L = (a, b, ta, tb) => [a[0] * (tb - t) / (tb - ta) + b[0] * (t - ta) / (tb - ta), a[1] * (tb - t) / (tb - ta) + b[1] * (t - ta) / (tb - ta)];
        const A1 = L(p0, p1, t0, t1), A2 = L(p1, p2, t1, t2), A3 = L(p2, p3, t2, t3), B1 = L(A1, A2, t0, t2), B2 = L(A2, A3, t1, t3), Cc = L(B1, B2, t1, t2);
        out.push([Cc[0], Cc[1], 0]);
      }
    }
    if (!closed) out.push([pts[n - 1][0], pts[n - 1][1], 1]);
    return out;
  }

  /* the first pair of non-neighbouring segments of a closed smoothed outline that cross, as control-point indices [i, j], or null.
     smooth() gives `per` samples per control segment, so sample k belongs to control segment floor(k / per). */
  function crossing(poly, n) {
    const m = poly.length, per = m / n, seg = (k) => Math.floor(k / per);
    const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    for (let i = 0; i < m; i++) {
      const a = poly[i], b = poly[(i + 1) % m];
      for (let j = i + 2; j < m; j++) {
        if (i === 0 && j === m - 1) continue;                          // the closing segment touches the first
        const c = poly[j], d = poly[(j + 1) % m];
        const d1 = side(a, b, c), d2 = side(a, b, d), d3 = side(c, d, a), d4 = side(c, d, b);
        if (((d1 > 1e-9 && d2 < -1e-9) || (d1 < -1e-9 && d2 > 1e-9)) && ((d3 > 1e-9 && d4 < -1e-9) || (d3 < -1e-9 && d4 > 1e-9))) return [seg(i), seg(j)];
      }
    }
    return null;
  }

  /* extent of a closed outline [[u, v]] crossed by the horizontal line v = at: [min u, max u] or null */
  function span(poly, at) {
    let lo = Infinity, hi = -Infinity;
    for (let i = 0; i < poly.length; i++) {
      const a = poly[i], b = poly[(i + 1) % poly.length];
      if ((a[1] - at) * (b[1] - at) > 0 || a[1] === b[1] && a[1] !== at) continue;
      if (a[1] === b[1]) { lo = Math.min(lo, a[0], b[0]); hi = Math.max(hi, a[0], b[0]); continue; }
      const u = a[0] + (b[0] - a[0]) * (at - a[1]) / (b[1] - a[1]);
      lo = Math.min(lo, u); hi = Math.max(hi, u);
    }
    return lo === Infinity ? null : [lo, hi];
  }

  /* ---------- the three curves -> rings ---------- */
  function insetRing(y, W, Dp, ins, sharp, extra) { // ins = {l, r, f, b} cut-ins on each side
    const w = W - ins.l - ins.r, d = Dp - ins.f - ins.b;
    return Object.assign({ y, w, d, cx: (ins.l - ins.r) / 2, cz: (ins.b - ins.f) / 2, sharp: !!sharp }, extra || {});
  }
  const all = (v) => ({ l: v, r: v, f: v, b: v });

  function profileRings(body) {
    const W = body.width, Dp = body.depth, H = body.height, s = body.shape, R = [];
    if (s === "box") { R.push(insetRing(0, W, Dp, all(0), 1), insetRing(H, W, Dp, all(0), 1)); }
    else if (s === "tower") { const t = opt(body, "taper"); R.push(insetRing(0, W, Dp, all(0), 1)); R.push({ y: H, w: W * t, d: Dp * t, cx: 0, cz: 0, sharp: true }); }
    else if (s === "softBox") {
      const e = Math.min(opt(body, "edge"), H / 2, W / 2, Dp / 2), eb = Math.min(body.edgeBottom == null ? e : body.edgeBottom, H / 2, W / 2, Dp / 2), K = 8;
      if (eb > 0) for (let k = 0; k <= K; k++) { const a = (k / K) * Math.PI / 2, ins = eb - eb * Math.sin(a); R.push(insetRing(eb - eb * Math.cos(a), W, Dp, all(ins), k === 0)); }
      else R.push(insetRing(0, W, Dp, all(0), 1));
      if (e > 0) for (let k = 0; k <= K; k++) { const a = (k / K) * Math.PI / 2, ins = e - e * Math.cos(a); R.push(insetRing(H - e + e * Math.sin(a), W, Dp, all(ins), k === K, k === K ? { apex: true } : null)); }
      else R.push(insetRing(H, W, Dp, all(0), 1));
    } else if (s === "chamferedSlab") {
      const c = opt(body, "chamfer"), ch = body.chamferHeight == null ? c : body.chamferHeight, faces = opt(body, "chamferFaces");
      const ins = { l: faces.includes("left") ? c : 0, r: faces.includes("right") ? c : 0, f: faces.includes("front") ? c : 0, b: faces.includes("back") ? c : 0 };
      R.push(insetRing(0, W, Dp, all(0), 1)); if (ch > 0 && c > 0) R.push(insetRing(H - ch, W, Dp, all(0), 1)); R.push(insetRing(H, W, Dp, c > 0 ? ins : all(0), 1));
    } else if (s === "doubleChamferSlab") {
      const ct = opt(body, "chamferTop"), cth = body.chamferTopHeight == null ? ct : body.chamferTopHeight;
      const cb = opt(body, "chamferBottom"), cbh = body.chamferBottomHeight == null ? cb : body.chamferBottomHeight;
      const u = opt(body, "undercut"), uh = u > 0 ? opt(body, "undercutHeight") : 0;
      if (uh > 0 && body.undercutCurve) { const K = 8; for (let k = 0; k <= K; k++) { const a = (k / K) * Math.PI / 2; R.push(insetRing(uh * Math.sin(a), W, Dp, all(Math.max(cb, u * Math.cos(a) + cb * (1 - Math.cos(a)))), k === 0)); } }
      else if (uh > 0) { R.push(insetRing(0, W, Dp, all(u), 1), insetRing(uh, W, Dp, all(u), 1)); if (Math.abs(u - cb) > EPS) R.push(insetRing(uh, W, Dp, all(cb), 1)); }
      else R.push(insetRing(0, W, Dp, all(cb), 1));
      if (cb > 0 && cbh > 0) R.push(insetRing(uh + cbh, W, Dp, all(0), 1));
      R.push(insetRing(H - cth, W, Dp, all(0), 1)); R.push(insetRing(H, W, Dp, all(ct), 1));
    } else if (s === "pebble") {
      const crown = opt(body, "crown"), foot = opt(body, "foot"), belly = opt(body, "belly"), yb = H * belly, K = 14;
      // below the belly: a quarter ellipse from the foot out to full size; above: an ellipse closing to a crown
      for (let k = 0; k <= K; k++) { const a = (k / K) * Math.PI / 2, sc = foot + (1 - foot) * Math.sin(a); R.push({ y: yb * (1 - Math.cos(a)), w: W * sc, d: Dp * sc, cx: 0, cz: 0, sharp: k === 0 }); }
      const top = 1 - crown;            // share of the size left at the very top
      for (let k = 1; k <= K; k++) { const a = (k / K) * Math.PI / 2, sc = top + (1 - top) * Math.cos(a); R.push({ y: yb + (H - yb) * Math.sin(a), w: W * sc, d: Dp * sc, cx: 0, cz: 0, sharp: k === K, apex: k === K }); }
    } else if (s === "dome") {
      // a quarter ellipse; with apexFlat it stops where the section is that share of the width, scaled to still reach the height
      const K = 16, flat = opt(body, "apexFlat"), amax = Math.acos(Math.min(0.9, Math.max(0, flat))) || Math.PI / 2, sm = Math.sin(amax);
      for (let k = 0; k <= K; k++) { const a = (k / K) * amax, sc = Math.cos(a); R.push({ y: H * Math.sin(a) / sm, w: W * sc, d: Dp * sc, cx: 0, cz: 0, sharp: k === 0 || k === K, apex: k === K && flat < 0.05 }); }
    } else if (s === "wedge") {
      const hb = body.heightBack == null ? H : body.heightBack, td = Math.min(opt(body, "topDepth"), Dp);
      R.push(insetRing(0, W, Dp, all(0), 1)); R.push(insetRing(H, W, Dp, all(0), 1));
      if (hb > H + EPS) { const d = Math.max(td, 0.01); R.push({ y: hb, w: W, d, cx: 0, cz: -Dp / 2 + d / 2, sharp: true, apex: td < 1 }); }
    } else if (s === "sketchBody") return sketchRings(body);
    return R;
  }

  /* sketchBody: at each height, width from the front section, depth and centre from the side profile */
  function sketchRings(body) {
    const side = smooth(body.side, true, 10), front = smooth(body.front, true, 10);
    const ys = side.map((p) => p[1]).concat(front.map((p) => p[1]));
    const y0 = Math.max(Math.min(...side.map((p) => p[1])), Math.min(...front.map((p) => p[1])));
    const y1 = Math.min(Math.max(...side.map((p) => p[1])), Math.max(...front.map((p) => p[1])));
    // heights: an even grid plus every sharp point of either curve, so creases stay crisp
    const H = new Set(); const N = 64; for (let k = 0; k <= N; k++) H.add(+(y0 + (y1 - y0) * k / N).toFixed(3));
    const sharpY = new Set(); [body.side, body.front].forEach((c) => c.forEach((p) => { if (p[2] && p[1] > y0 - EPS && p[1] < y1 + EPS) { H.add(+p[1].toFixed(3)); sharpY.add(+p[1].toFixed(3)); } }));
    const R = [];
    [...H].sort((a, b) => a - b).forEach((y, i, arr) => {
      const at = clamp(y, y0 + 1e-6, y1 - 1e-6);
      const sz = span(side, at), fx = span(front, at);
      if (!sz || !fx) return;
      R.push({ y, w: fx[1] - fx[0], d: sz[1] - sz[0], cx: (fx[0] + fx[1]) / 2, cz: (sz[0] + sz[1]) / 2, sharp: sharpY.has(y) || i === 0 || i === arr.length - 1, apex: i === arr.length - 1 });
    });
    return R;
  }

  const unitPlan = new WeakMap();
  /* plan outline for a ring of size w x d, as unit-free points [[x, z, sharp]] around the centre; same point count for every ring */
  function planPoints(body, w, d) {
    const plan = (SHAPES[body.shape] || {}).plan;
    if (plan === "points") {
      let u = unitPlan.get(body.plan);
      if (!u) {                                  // the drawn plan, smoothed once, counter-clockwise, scaled to a 1 x 1 box
        const per = Math.max(3, Math.min(10, Math.round(120 / Math.max(3, body.plan.length))));
        let p = smooth(body.plan, true, per), area = 0;
        for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length]; area += a[0] * b[1] - b[0] * a[1]; }
        if (area < 0) p = p.slice().reverse();
        const xs = p.map((q) => q[0]), zs = p.map((q) => q[1]);
        const x0 = Math.min(...xs), x1 = Math.max(...xs), z0 = Math.min(...zs), z1 = Math.max(...zs);
        u = p.map((q) => [(q[0] - x0) / (x1 - x0 || 1) - 0.5, (q[1] - z0) / (z1 - z0 || 1) - 0.5, q[2]]);
        unitPlan.set(body.plan, u);
      }
      return u.map((q) => [q[0] * w, q[1] * d, q[2]]);
    }
    if (plan === "super") {
      const n = opt(body, "roundness"), N = 96, out = [];
      for (let i = 0; i < N; i++) { const a = (i / N) * 2 * Math.PI, c = Math.cos(a), s = Math.sin(a);
        out.push([Math.sign(c) * Math.pow(Math.abs(c), 2 / n) * w / 2, Math.sign(s) * Math.pow(Math.abs(s), 2 / n) * d / 2, 0]); }
      return out;
    }
    const r0 = opt(body, "radius") || 0, r = Math.max(0, Math.min(r0, w / 2 - 0.01, d / 2 - 0.01)), K = r0 > 0 ? 8 : 0, out = [];
    const corners = [[w / 2, d / 2, 0], [-w / 2, d / 2, Math.PI / 2], [-w / 2, -d / 2, Math.PI], [w / 2, -d / 2, 1.5 * Math.PI]];
    corners.forEach(([x, z, a0]) => {
      if (!K) { out.push([x, z, 1]); return; }
      const cx = x - Math.sign(x) * r, cz = z - Math.sign(z) * r;
      for (let k = 0; k <= K; k++) { const a = a0 + (k / K) * Math.PI / 2; out.push([cx + r * Math.cos(a), cz + r * Math.sin(a), 0]); }
    });
    return out;
  }

  /* ---------- the whole spec ---------- */
  function bodies(spec) { return spec.bodies || (spec.body ? [spec.body] : []); }

  /* resolve stacking: returns [{body, index, base, y0, y1, rings(absolute)}]. base = where the body's own y = 0 sits.
     Cached per spec object: treat a spec as immutable (copy it to change it) or call layout.clear(spec). */
  const cache = new WeakMap();
  function layout(spec) {
    if (spec && typeof spec === "object" && cache.has(spec)) return cache.get(spec);
    const out = computeLayout(spec);
    if (spec && typeof spec === "object") cache.set(spec, out);
    return out;
  }
  layout.clear = (spec) => cache.delete(spec);
  function computeLayout(spec) {
    const out = []; let top = 0;
    bodies(spec).forEach((b, i) => {
      const base = num(b.y) ? b.y : (i === 0 ? 0 : top);
      // drawn curves keep their own heights (y = 0 is this body's base), so part heights match what was drawn
      const rs = profileRings(b).map((r) => Object.assign({}, r, { y: r.y + base, cx: r.cx + (b.x || 0), cz: r.cz + (b.z || 0) }));
      const y0 = rs.length ? rs[0].y : base, y1 = rs.length ? rs[rs.length - 1].y : base;
      out.push({ body: b, index: i, base, y0, y1, rings: rs });
      top = y1;
    });
    return out;
  }

  /* the section of one laid-out body at height y (interpolated), or null outside it */
  function sectionAt(L, y) {
    const R = L.rings; if (!R.length || y < R[0].y - EPS || y > R[R.length - 1].y + EPS) return null;
    for (let i = 0; i < R.length - 1; i++) {
      const a = R[i], b = R[i + 1];
      if (y >= a.y - 1e-9 && y <= b.y + 1e-9) { const t = b.y - a.y < 1e-9 ? 1 : (y - a.y) / (b.y - a.y);
        return { y, w: lerp(a.w, b.w, t), d: lerp(a.d, b.d, t), cx: lerp(a.cx, b.cx, t), cz: lerp(a.cz, b.cz, t) }; }
    }
    return Object.assign({}, R[R.length - 1]);
  }

  /* where a face part sits: the point on the surface and the outward normal. face front/back/left/right at height y, or top. */
  function surfacePoint(spec, part, L) {
    L = L || pickBody(spec, part);
    if (!L) return null;
    const face = part.face || "front";
    if (face === "top") {                        // what you see from above at (x, z): a flat cap, a dome, a wedge's slope
      const ax = (L.body.x || 0) + (part.x || 0), az = (L.body.z || 0) + (part.z || 0), y = topAt(L, ax, az);
      if (y === null) return null;
      const e = 1, h = (dx, dz) => topAt(L, ax + dx, az + dz), hx1 = h(e, 0), hx0 = h(-e, 0), hz1 = h(0, e), hz0 = h(0, -e);
      const gx = hx1 !== null && hx0 !== null ? (hx1 - hx0) / (2 * e) : 0, gz = hz1 !== null && hz0 !== null ? (hz1 - hz0) / (2 * e) : 0;
      const l = Math.hypot(gx, 1, gz);
      return { x: ax, y, z: az, n: [-gx / l, 1 / l, -gz / l], sec: null };
    }
    const y = part.y, S = sectionAt(L, y); if (!S) return null;
    const pts = planPoints(L.body, S.w, S.d), fb = face === "front" || face === "back";
    // lateral offset of the part, measured from the body's axis; the section centre can drift (a one-sided chamfer)
    const u = fb ? (part.x || 0) + (L.body.x || 0) - S.cx : (part.z || 0) + (L.body.z || 0) - S.cz;
    // the outline crossed at that lateral offset: for front/back read z at x = u; for left/right read x at z = u
    const poly = fb ? pts.map((p) => [p[1], p[0]]) : pts.map((p) => [p[0], p[1]]);
    const sp = span(poly, u);
    if (!sp) return null;
    const out = face === "front" || face === "right" ? sp[1] : sp[0];
    // tilt from how fast the section changes with height (a chamfer or a curve leans the face)
    const S2 = sectionAt(L, Math.min(y + 1, L.y1)), S1 = sectionAt(L, Math.max(y - 1, L.y0));
    const half = (s) => face === "front" ? s.cz + s.d / 2 : face === "back" ? -(s.cz - s.d / 2) : face === "right" ? s.cx + s.w / 2 : -(s.cx - s.w / 2);
    const slope = S1 && S2 ? (half(S2) - half(S1)) / Math.max(1e-6, S2.y - S1.y) : 0;
    const len = Math.hypot(1, slope), ny = -slope / len, nh = 1 / len;
    if (face === "front") return { x: S.cx + u, y, z: S.cz + out, n: [0, ny, nh], sec: S };
    if (face === "back") return { x: S.cx + u, y, z: S.cz + out, n: [0, ny, -nh], sec: S };
    if (face === "right") return { x: S.cx + out, y, z: S.cz + u, n: [nh, ny, 0], sec: S };
    return { x: S.cx + out, y, z: S.cz + u, n: [-nh, ny, 0], sec: S };
  }

  /* is (x, z) inside the section r (absolute coordinates)? */
  function inSection(body, r, x, z) {
    if (!(r.w > 1e-6 && r.d > 1e-6)) return false;
    const pts = planPoints(body, r.w, r.d), px = x - r.cx, pz = z - r.cz; let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const a = pts[i], b = pts[j];
      if ((a[1] > pz) !== (b[1] > pz) && px < (b[0] - a[0]) * (pz - a[1]) / (b[1] - a[1]) + a[0]) inside = !inside; }
    return inside;
  }
  /* the height of the body's top seen from above at (x, z), or null when (x, z) is beside the body */
  function topAt(L, x, z) {
    const R = L.rings;
    for (let i = R.length - 1; i >= 0; i--) {
      if (!inSection(L.body, R[i], x, z)) continue;
      if (i === R.length - 1) return R[i].y;
      let lo = R[i].y, hi = R[i + 1].y;
      for (let k = 0; k < 14 && hi - lo > 1e-3; k++) { const mid = (lo + hi) / 2, S = sectionAt(L, mid); if (S && inSection(L.body, S, x, z)) lo = mid; else hi = mid; }
      return lo;
    }
    return null;
  }

  function pickBody(spec, part) {
    const Ls = layout(spec);
    if (part.body != null) return Ls.find((L) => L.body.id === part.body) || null;
    if ((part.face || "front") === "top") return Ls[Ls.length - 1] || null;
    return Ls.find((L) => part.y >= L.y0 - EPS && part.y <= L.y1 + EPS) || null;
  }
  const partSize = (p) => p.type === "button" ? [opt2(p, "diameter"), opt2(p, "diameter")] : [opt2(p, "width"), opt2(p, "height")];
  function opt2(p, k) { const f = (PARTS[p.type] || { fields: {} }).fields; return p[k] == null ? (f[k] ? f[k].def : undefined) : p[k]; }

  /* ---------- validation: clear, fixable messages ---------- */
  function suggest(k, keys) { let best = null, bd = 3; keys.forEach((c) => { const d = lev(k.toLowerCase(), c.toLowerCase()); if (d < bd) { bd = d; best = c; } }); return best; }
  function lev(a, b) { const m = Array.from({ length: a.length + 1 }, (_, i) => [i]); for (let j = 1; j <= b.length; j++) m[0][j] = j;
    for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) m[i][j] = Math.min(m[i - 1][j] + 1, m[i][j - 1] + 1, m[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)); return m[a.length][b.length]; }
  const f1 = (v) => (Math.round(v * 10) / 10).toString();

  function validate(spec) {
    const errors = [], warnings = [], E = (m) => errors.push(m), W = (m) => warnings.push(m);
    if (!spec || typeof spec !== "object") return { ok: false, errors: ["The spec is not a JSON object."], warnings };
    const list = bodies(spec);
    if (!list.length) E('No body: add "body": {...} or "bodies": [...].');
    const ids = new Set();
    list.forEach((b, i) => {
      const where = `bodies[${i}]` + (b.id ? ` "${b.id}"` : "");
      const S = SHAPES[b.shape];
      if (!S) { E(`${where}: unknown shape "${b.shape}". Use one of: ${Object.keys(SHAPES).join(", ")}` + (b.shape && suggest(String(b.shape), Object.keys(SHAPES)) ? ` (did you mean "${suggest(String(b.shape), Object.keys(SHAPES))}"?)` : "") + "."); return; }
      if (b.id) { if (ids.has(b.id)) E(`${where}: id "${b.id}" is used twice.`); ids.add(b.id); }
      const known = Object.keys(COMMON).concat(Object.keys(S.fields), ["shape", "id", "material", "color", "name"]);
      Object.keys(b).forEach((k) => { if (!known.includes(k)) W(`${where}: unknown field "${k}" is ignored` + (suggest(k, known) ? ` (did you mean "${suggest(k, known)}"?)` : "") + "."); });
      const need = b.shape === "sketchBody" ? ["side", "plan", "front"] : ["width", "depth", "height"];
      need.forEach((k) => { if (b[k] == null) E(`${where} ${b.shape}: "${k}" is required.`); });
      const check = (k, f) => { const v = b[k]; if (v == null || f.min == null) return; if (!num(v)) { E(`${where}: "${k}" must be a number in mm, got ${JSON.stringify(v)}.`); return; }
        if (v < f.min || v > f.max) E(`${where}: "${k}" = ${v} is outside ${f.min}..${f.max}.`); };
      Object.entries(COMMON).forEach(([k, f]) => check(k, f)); Object.entries(S.fields).forEach(([k, f]) => check(k, f));
      if (b.shape === "sketchBody") ["side", "plan", "front"].forEach((k) => {
        const c = b[k]; if (c == null) return;
        if (!Array.isArray(c) || c.length < 3 || !c.every((p) => Array.isArray(p) && p.length >= 2 && num(p[0]) && num(p[1]))) { E(`${where}: "${k}" must be a list of at least 3 points [a, b] (add a third value 1 to make a point sharp).`); return; }
        const x = crossing(smooth(c, true, 6), c.length);
        if (x) E(`${where}: the ${k} curve crosses itself between points ${x[0]}-${(x[0] + 1) % c.length} and ${x[1]}-${(x[1] + 1) % c.length}, so it has no inside. Move a point so the outline goes round once.`);
      });
      const wall = opt(b, "wall"); if (num(wall) && wall < MIN_WALL) E(`${where}: wall is ${wall} mm; walls must be at least ${MIN_WALL} mm. Set "wall": ${MIN_WALL} or more.`);
      if (b.shape === "chamferedSlab" && num(b.chamfer)) {
        const ch = b.chamferHeight == null ? b.chamfer : b.chamferHeight;
        if (ch >= b.height) E(`${where}: the chamfer is ${f1(ch)} mm tall but the slab is only ${b.height} mm. Make chamferHeight less than height.`);
        if (2 * b.chamfer >= Math.min(b.width, b.depth)) E(`${where}: chamfer ${b.chamfer} mm cuts in from both sides and closes the top (width ${b.width}, depth ${b.depth}). Keep chamfer under ${f1(Math.min(b.width, b.depth) / 2 - wall)} mm.`);
        const faces = opt(b, "chamferFaces"); if (!Array.isArray(faces) || faces.some((f) => !["front", "back", "left", "right"].includes(f))) E(`${where}: chamferFaces must list front, back, left or right.`);
      }
      if (b.shape === "doubleChamferSlab") {
        const ct = opt(b, "chamferTop"), cth = b.chamferTopHeight == null ? ct : b.chamferTopHeight, cb = opt(b, "chamferBottom"), cbh = b.chamferBottomHeight == null ? cb : b.chamferBottomHeight;
        const uh = opt(b, "undercut") > 0 ? opt(b, "undercutHeight") : 0;
        if (uh + cbh + cth > b.height - EPS) E(`${where}: undercutHeight ${uh} + bottom chamfer ${f1(cbh)} + top chamfer ${f1(cth)} = ${f1(uh + cbh + cth)} mm, more than the height ${b.height} mm. Reduce one of them.`);
        if (opt(b, "undercut") > 0 && !(opt(b, "undercutHeight") > 0)) E(`${where}: undercut is set but undercutHeight is 0. Give the plinth a height, or set undercut to 0.`);
      }
      if (b.shape === "wedge" && b.heightBack != null && b.heightBack < b.height) E(`${where}: heightBack (${b.heightBack}) is lower than height (${b.height}, the front). A wedge rises to the back: swap them, or rotate the design.`);
    });
    if (errors.length) return { ok: false, errors, warnings };

    // sections: never inverted, never too thin to hold two walls (except a ring that closes the shape on purpose)
    const Ls = layout(spec);
    Ls.forEach((L) => {
      const b = L.body, where = `bodies[${L.index}]` + (b.id ? ` "${b.id}"` : ""), wall = opt(b, "wall");
      for (let i = 1; i < L.rings.length; i++) if (L.rings[i].y < L.rings[i - 1].y - EPS) { E(`${where}: the profile goes back down at y=${f1(L.rings[i].y)} (inverted section). Check the order of the points or the chamfer heights.`); break; }
      if (L.rings.length < 2) E(`${where}: the curves do not overlap in height, so there is no body. The side and front curves must cover the same heights.`);
      // a section may shrink to a tip where the shape closes (a dome top, a rounded foot); it must not neck down between bigger sections
      const sz = L.rings.map((r) => Math.min(r.w, r.d)), below = [], above = [];
      sz.forEach((v, i) => { below[i] = Math.max(v, i ? below[i - 1] : -Infinity); });
      for (let i = sz.length - 1; i >= 0; i--) above[i] = Math.max(sz[i], i < sz.length - 1 ? above[i + 1] : -Infinity);
      let reported = false;
      L.rings.forEach((r, i) => {
        if (r.w < -EPS || r.d < -EPS) { E(`${where}: at y=${f1(r.y)} the section is inverted (width ${f1(r.w)}, depth ${f1(r.d)} mm). A cut-in is larger than the body.`); return; }
        const neck = i > 0 && i < sz.length - 1 && below[i - 1] > sz[i] + EPS && above[i + 1] > sz[i] + EPS;
        if (neck && !reported && (r.w < 2 * wall - EPS || r.d < 2 * wall - EPS)) { reported = true;
          E(`${where}: the body necks down to ${f1(r.w)} x ${f1(r.d)} mm at y=${f1(r.y)}, too thin for two ${wall} mm walls. Keep it at least ${f1(2 * wall)} mm there or reduce the cut.`); }
      });
    });
    // stacking: no gaps between bodies placed one on another
    for (let i = 1; i < Ls.length; i++) {
      const a = Ls[i - 1], b = Ls[i], gap = b.y0 - a.y1, nm = (L) => `bodies[${L.index}]` + (L.body.id ? ` "${L.body.id}"` : "");
      if (gap > EPS) E(`${nm(b)} starts at y=${f1(b.y0)} but ${nm(a)} ends at y=${f1(a.y1)}: a ${f1(gap)} mm gap. Remove "y" from ${nm(b)} to stack it, or set "y": ${f1(a.y1)}.`);
      else if (gap < -EPS) W(`${nm(b)} overlaps ${nm(a)} by ${f1(-gap)} mm (y=${f1(b.y0)} vs ${f1(a.y1)}). Fine if intended (a lid sitting in a recess); otherwise remove "y" to stack it.`);
      if (gap <= EPS) { const top = a.rings[a.rings.length - 1], bot = b.rings[0];
        if (bot.w > top.w + EPS || bot.d > top.d + EPS) W(`${nm(b)} is wider at its base (${f1(bot.w)} x ${f1(bot.d)}) than the top of ${nm(a)} (${f1(top.w)} x ${f1(top.d)}): it overhangs. Fine if intended.`); }
    }
    // parts: inside the face at their height, walls left behind them
    (spec.parts || []).forEach((p, i) => {
      const where = `parts[${i}] ${p.type || "?"}` + (p.id ? ` "${p.id}"` : "");
      if (!PARTS[p.type]) { E(`${where}: unknown part type. Use one of: ${Object.keys(PARTS).join(", ")}.`); return; }
      const face = p.face || "front";
      if (!["front", "back", "left", "right", "top"].includes(face)) { E(`${where}: face must be front, back, left, right or top.`); return; }
      if (face !== "top" && !num(p.y)) { E(`${where}: "y" (centre height in mm) is required on the ${face} face.`); return; }
      const L = pickBody(spec, p);
      if (!L) { E(`${where}: no body at y=${p.y}. Bodies span ` + Ls.map((x) => `${f1(x.y0)}..${f1(x.y1)}`).join(", ") + "."); return; }
      const [pw, ph] = partSize(p), wall = opt(L.body, "wall"), m = wall;
      if (face === "top") {
        // the footprint plus a wall-thick margin must all be top surface; it should not bend under the part (a plain slope is fine)
        const ax = (L.body.x || 0) + (p.x || 0), az = (L.body.z || 0) + (p.z || 0), hw = pw / 2, hd = ph / 2;
        const miss = [[1, 1], [-1, 1], [1, -1], [-1, -1], [1, 0], [-1, 0], [0, 1], [0, -1]].find(([i, k]) => topAt(L, ax + i * (hw + m), az + k * (hd + m)) === null);
        if (miss) {
          const R = L.rings[L.rings.length - 1];
          E(`${where}: it needs a ${f1(pw + 2 * m)} x ${f1(ph + 2 * m)} mm patch of top surface (with ${m} mm margin) at x=${f1(p.x || 0)}, z=${f1(p.z || 0)}, but the top ends before ` +
            `x=${f1((p.x || 0) + miss[0] * (hw + m))}, z=${f1((p.z || 0) + miss[1] * (hd + m))}. The very top is ${f1(R.w)} x ${f1(R.d)} mm. Move it toward the centre or make it smaller.`);
        } else {
          const h = (i, k) => topAt(L, ax + i * hw, az + k * hd), c = topAt(L, ax, az), q = [h(1, 1), h(-1, 1), h(1, -1), h(-1, -1)];
          const twist = Math.abs(q[0] + q[3] - q[1] - q[2]) / 2, sag = Math.abs(c - (q[0] + q[1] + q[2] + q[3]) / 4), bend = Math.max(twist, sag);
          if (bend > 1) W(`${where}: the top is not flat under it (it bends ${f1(bend)} mm across the part), so it will not sit flat. Move it to a flatter spot or make it smaller.`);
        }
      } else {
        const lo = p.y - ph / 2, hi = p.y + ph / 2;
        if (lo < L.y0 - EPS || hi > L.y1 + EPS) { E(`${where}: it spans y=${f1(lo)}..${f1(hi)} but the body spans ${f1(L.y0)}..${f1(L.y1)}. Move "y" to between ${f1(L.y0 + ph / 2)} and ${f1(L.y1 - ph / 2)}.`); return; }
        const across = face === "front" || face === "back" ? "w" : "d", u = Math.abs(face === "front" || face === "back" ? (p.x || 0) : (p.z || 0));
        let worst = null;
        for (let k = 0; k <= 8; k++) { const y = lo + (hi - lo) * k / 8, S = sectionAt(L, y); if (!S) continue; const room = S[across] / 2 - m; if (!worst || room < worst.room) worst = { y, room, size: S[across] }; }
        if (worst && u + pw / 2 > worst.room + EPS) {
          E(`${where}: it is ${f1(pw)} mm wide at offset ${f1(u)}, so it needs ${f1(2 * (u + pw / 2) + 2 * m)} mm of face, but at y=${f1(worst.y)} the body is only ${f1(worst.size)} mm across (with ${m} mm margins). ` +
            `Make it at most ${f1(Math.max(0, 2 * (worst.room - u)))} mm wide, move it toward the middle, or move it to a height where the face is wider.`);
        }
        // a part sits flat only if the surface under it does not bend: compare the normal at its bottom and top edge
        const a = surfacePoint(spec, Object.assign({}, p, { y: Math.max(lo, L.y0) }), L), b = surfacePoint(spec, Object.assign({}, p, { y: Math.min(hi, L.y1) }), L);
        if (a && b) { const dot = a.n[0] * b.n[0] + a.n[1] * b.n[1] + a.n[2] * b.n[2], deg = Math.acos(Math.max(-1, Math.min(1, dot))) * 180 / Math.PI;
          if (deg > 15) W(`${where}: the surface bends ${f1(deg)} degrees between its bottom (y=${f1(lo)}) and top (y=${f1(hi)}) edge, so it will not sit flat (it crosses a chamfer edge or a tight curve). Make it shorter or move it to a flat band.`); }
      }
      const depth = opt2(p, "depth"), through = opt2(p, "through");
      if (num(depth) && depth > 0 && !through && wall - depth < MIN_WALL - EPS) E(`${where}: a ${depth} mm recess leaves ${f1(Math.max(0, wall - depth))} mm of wall (wall is ${wall} mm, minimum ${MIN_WALL}). Make it "through": true, reduce depth to ${f1(Math.max(0, wall - MIN_WALL))} mm, or raise the body's wall.`);
      if (p.type === "grille") { const n = opt2(p, "slots"), sw = opt2(p, "slotWidth"), rib = (pw - n * sw) / Math.max(1, n - 1);
        if (rib < MIN_WALL - EPS) E(`${where}: ${n} slots of ${sw} mm in ${pw} mm leave ribs of ${f1(rib)} mm; ribs must be at least ${MIN_WALL} mm. Use at most ${Math.floor((pw + MIN_WALL) / (sw + MIN_WALL))} slots or narrower slots.`); }
    });
    return { ok: errors.length === 0, errors, warnings };
  }

  function bounds(spec) {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, z0 = Infinity, z1 = -Infinity;
    layout(spec).forEach((L) => L.rings.forEach((r) => { x0 = Math.min(x0, r.cx - r.w / 2); x1 = Math.max(x1, r.cx + r.w / 2); y0 = Math.min(y0, r.y); y1 = Math.max(y1, r.y);
      z0 = Math.min(z0, r.cz - r.d / 2); z1 = Math.max(z1, r.cz + r.d / 2); }));
    return { min: [x0, y0, z0], max: [x1, y1, z1], size: [x1 - x0, y1 - y0, z1 - z0] };
  }

  /* ---------- curves: a body as its three drawn curves (used by the sketch panel and by scripts/curve.js) ---------- */
  const r1 = (v) => Math.round(v * 10) / 10;
  const dist2 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  function dedupe(pts) {
    const out = [];
    pts.forEach((p) => { const q = out[out.length - 1]; if (q && dist2(p, q) < 0.01) { if (p[2]) q[2] = 1; } else out.push(p.slice()); });
    if (out.length > 1 && dist2(out[0], out[out.length - 1]) < 0.01) { const l = out.pop(); if (l[2]) out[0][2] = 1; }
    return out;
  }
  function rdp(pts, eps) {                                     // Ramer-Douglas-Peucker on an open run, keeps both ends
    if (pts.length < 3) return pts.slice();
    const a = pts[0], b = pts[pts.length - 1], L = dist2(a, b); let idx = -1, dmax = -1;
    for (let i = 1; i < pts.length - 1; i++) { const p = pts[i];
      const d = L < 1e-9 ? dist2(p, a) : Math.abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / L;
      if (d > dmax) { dmax = d; idx = i; } }
    if (dmax <= eps) return [a, b];
    const l = rdp(pts.slice(0, idx + 1), eps), r = rdp(pts.slice(idx), eps); return l.slice(0, -1).concat(r);
  }
  function simplifyClosed(pts, eps) {                          // sharp points always survive: the curve is cut at them first
    const n = pts.length; if (n <= 4) return pts.map((p) => p.slice());
    let cuts = []; pts.forEach((p, i) => { if (p[2]) cuts.push(i); });
    if (cuts.length < 2) { const a = cuts.length ? cuts[0] : 0; let far = a, fd = -1;
      pts.forEach((p, i) => { const d = dist2(p, pts[a]); if (d > fd) { fd = d; far = i; } }); cuts = [a, far].sort((x, y) => x - y); }
    const out = [];
    for (let k = 0; k < cuts.length; k++) {
      const i0 = cuts[k], i1 = cuts[(k + 1) % cuts.length], piece = [];
      for (let i = i0; ; i = (i + 1) % n) { piece.push(pts[i]); if (i === i1 && piece.length > 1) break; }
      rdp(piece, eps).slice(0, -1).forEach((p) => out.push(p.slice()));
    }
    return out;
  }
  const tidy = (c) => c.map((p) => p[2] ? [r1(p[0]), r1(p[1]), 1] : [r1(p[0]), r1(p[1])]);

  /* body i as three curves in its own coordinates (x from its axis, y from its base, z from its axis) */
  function deriveCurves(spec, i) {
    const L = layout(spec)[i], b = L.body;
    if (b.shape === "sketchBody") return { side: b.side, plan: b.plan, front: b.front };
    const bx = b.x || 0, bz = b.z || 0;
    const R = L.rings.map((r) => ({ y: r.y - L.base, w: Math.max(r.w, 0), d: Math.max(r.d, 0), cx: r.cx - bx, cz: r.cz - bz, s: r.sharp ? 1 : 0 }));
    const side = dedupe(R.map((r) => [r.cz + r.d / 2, r.y, r.s]).concat(R.slice().reverse().map((r) => [r.cz - r.d / 2, r.y, r.s])));
    const front = dedupe(R.map((r) => [r.cx + r.w / 2, r.y, r.s]).concat(R.slice().reverse().map((r) => [r.cx - r.w / 2, r.y, r.s])));
    let big = R[0]; R.forEach((r) => { if (r.w * r.d > big.w * big.d) big = r; });
    const plan = dedupe(planPoints(b, big.w, big.d).map((p) => [p[0] + big.cx, p[1] + big.cz, p[2] ? 1 : 0]));
    return { side: tidy(simplifyClosed(side, 0.2)), plan: tidy(simplifyClosed(plan, 0.2)), front: tidy(simplifyClosed(front, 0.2)) };
  }
  /* a copy of the spec with body i as a sketchBody of the same form */
  function toSketch(spec, i) {
    const next = JSON.parse(JSON.stringify(spec)), list = next.bodies || [next.body], b = list[i];
    if (b.shape === "sketchBody") return next;
    const c = deriveCurves(spec, i), nb = {};
    if (b.id !== undefined) nb.id = b.id; nb.shape = "sketchBody";
    ["y", "x", "z", "wall", "material", "color", "name"].forEach((k) => { if (b[k] !== undefined) nb[k] = b[k]; });
    Object.assign(nb, { side: c.side, plan: c.plan, front: c.front, locked: [] });
    if (next.bodies) next.bodies[i] = nb; else next.body = nb;
    return next;
  }
  /* the three curves share sizes: side+front the height, side+plan the depth, front+plan the width. After curve `key` changed,
     stretch the others to match. keepLocked: leave locked curves alone and report the mismatch instead (what the agent must do). */
  const extent = (c, k) => { let a = Infinity, b = -Infinity; c.forEach((p) => { a = Math.min(a, p[k]); b = Math.max(b, p[k]); }); return [a, b]; };
  function remap(c, k, to) { const from = extent(c, k), sp = from[1] - from[0];
    return c.map((p) => { const q = p.slice(); q[k] = r1(sp < 1e-6 ? (to[0] + to[1]) / 2 : to[0] + (p[k] - from[0]) * (to[1] - to[0]) / sp); return q; }); }
  const SHARED = { side: [["front", 1, 1], ["plan", 1, 0]], front: [["side", 1, 1], ["plan", 0, 0]], plan: [["front", 0, 0], ["side", 0, 1]] };
  const AXIS = { side: ["depth (z)", "height (y)"], front: ["width (x)", "height (y)"], plan: ["width (x)", "depth (z)"] };
  function syncCurves(b, key, keepLocked) {
    const notes = [], locked = b.locked || [];
    SHARED[key].forEach(([other, ko, kk]) => {             // other curve's axis ko must match this curve's axis kk
      const want = extent(b[key], kk), have = extent(b[other], ko);
      if (Math.abs(want[0] - have[0]) < 0.05 && Math.abs(want[1] - have[1]) < 0.05) return;
      if (keepLocked && locked.includes(other)) { notes.push({ curve: other, conflict: true, axis: AXIS[other][ko], want, have }); return; }
      b[other] = remap(b[other], ko, want); notes.push({ curve: other, conflict: false, axis: AXIS[other][ko], want, have });
    });
    return notes;
  }
  const curves = { dedupe, rdp, simplifyClosed, tidy, derive: deriveCurves, toSketch, sync: syncCurves, extent, remap, r1 };

  return { SHAPES, PARTS, PART_COMMON, COMMON, MATERIALS, MIN_WALL, smooth, span, profileRings, planPoints, layout, sectionAt, surfacePoint, pickBody, partSize,
    opt, opt2, validate, bounds, bodies, topAt, curves };
});
