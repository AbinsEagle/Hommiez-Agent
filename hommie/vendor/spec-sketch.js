/* Sketch panel for the Hommiez spec viewer (load after spec-view.js). Three small canvases, SIDE, TOP and FRONT, show the
   outline curves of one body. Drag a point; double-tap a point to make it sharp (or smooth again); double-tap the curve to
   add a point; Delete removes the point under the pointer; or switch on Draw and draw a new outline with mouse or finger.
   The 3D model follows live. Every edit turns the body into a sketchBody whose curves are plain numbers in the spec, locks
   the curve you touched (Hommie keeps locked curves as drawn), can be undone, and is saved back to the spec file. */
(function () {
  "use strict";
  const C = window.SpecCore;
  const VIEWS = [
    { key: "side", label: "Side", hint: "front on the right", up: true },
    { key: "plan", label: "Top", hint: "front at the bottom", up: false },
    { key: "front", label: "Front", hint: "as seen from the front", up: true },
  ];
  const AX = { side: [2, 1], plan: [0, 2], front: [0, 1] };   // world axes on screen: [horizontal, vertical], 0 x, 1 y, 2 z
  const r1 = (v) => Math.round(v * 10) / 10;
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const ICON = {
    draw: '<svg viewBox="0 0 24 24"><path d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75zM20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75z"/></svg>',
    undo: '<svg viewBox="0 0 24 24"><path d="M12.5 8c-2.65 0-5.05 1-6.9 2.6L2 7v9h9l-3.62-3.62A7.95 7.95 0 0 1 20.1 16l2.37-.78A10.5 10.5 0 0 0 12.5 8"/></svg>',
    redo: '<svg viewBox="0 0 24 24"><path d="M18.4 10.6A10.46 10.46 0 0 0 1.53 15.22L3.9 16a7.95 7.95 0 0 1 12.72-3.62L13 16h9V7z"/></svg>',
    lock: '<svg viewBox="0 0 24 24"><path d="M18 8h-1V6A5 5 0 0 0 7 6v2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10a2 2 0 0 0-2-2m-6 9a2 2 0 1 1 0-4 2 2 0 0 1 0 4m3.1-9H8.9V6a3.1 3.1 0 0 1 6.2 0z"/></svg>',
    open: '<svg viewBox="0 0 24 24"><path d="M12 17a2 2 0 1 0 0-4 2 2 0 0 0 0 4m6-9h-1V6A5 5 0 0 0 7.1 5l1.9.6A3.1 3.1 0 0 1 15.1 6v2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10a2 2 0 0 0-2-2"/></svg>',
  };

  /* ---------- curve maths ---------- */
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  function dedupe(pts) {
    const out = [];
    pts.forEach((p) => { const q = out[out.length - 1]; if (q && dist(p, q) < 0.01) { if (p[2]) q[2] = 1; } else out.push(p.slice()); });
    if (out.length > 1 && dist(out[0], out[out.length - 1]) < 0.01) { const l = out.pop(); if (l[2]) out[0][2] = 1; }
    return out;
  }
  function rdp(pts, eps) {                                     // Ramer-Douglas-Peucker on an open run, keeps both ends
    if (pts.length < 3) return pts.slice();
    const a = pts[0], b = pts[pts.length - 1], L = dist(a, b); let idx = -1, dmax = -1;
    for (let i = 1; i < pts.length - 1; i++) { const p = pts[i];
      const d = L < 1e-9 ? dist(p, a) : Math.abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / L;
      if (d > dmax) { dmax = d; idx = i; } }
    if (dmax <= eps) return [a, b];
    const l = rdp(pts.slice(0, idx + 1), eps), r = rdp(pts.slice(idx), eps); return l.slice(0, -1).concat(r);
  }
  function simplifyClosed(pts, eps) {                          // sharp points always survive: the curve is cut at them first
    const n = pts.length; if (n <= 4) return pts.map((p) => p.slice());
    let cuts = []; pts.forEach((p, i) => { if (p[2]) cuts.push(i); });
    if (cuts.length < 2) { const a = cuts.length ? cuts[0] : 0; let far = a, fd = -1;
      pts.forEach((p, i) => { const d = dist(p, pts[a]); if (d > fd) { fd = d; far = i; } }); cuts = [a, far].sort((x, y) => x - y); }
    const out = [];
    for (let k = 0; k < cuts.length; k++) {
      const i0 = cuts[k], i1 = cuts[(k + 1) % cuts.length], piece = [];
      for (let i = i0; ; i = (i + 1) % n) { piece.push(pts[i]); if (i === i1 && piece.length > 1) break; }
      rdp(piece, eps).slice(0, -1).forEach((p) => out.push(p.slice()));
    }
    return out;
  }
  const tidy = (c) => c.map((p) => p[2] ? [r1(p[0]), r1(p[1]), 1] : [r1(p[0]), r1(p[1])]);

  /* a parametric body as three curves, in the body's own coordinates (x from its axis, y from its base, z from its axis) */
  function derive(spec, i) {
    const L = C.layout(spec)[i], b = L.body;
    if (b.shape === "sketchBody") return { side: b.side, plan: b.plan, front: b.front };
    const bx = b.x || 0, bz = b.z || 0;
    const R = L.rings.map((r) => ({ y: r.y - L.base, w: Math.max(r.w, 0), d: Math.max(r.d, 0), cx: r.cx - bx, cz: r.cz - bz, s: r.sharp ? 1 : 0 }));
    const side = dedupe(R.map((r) => [r.cz + r.d / 2, r.y, r.s]).concat(R.slice().reverse().map((r) => [r.cz - r.d / 2, r.y, r.s])));
    const front = dedupe(R.map((r) => [r.cx + r.w / 2, r.y, r.s]).concat(R.slice().reverse().map((r) => [r.cx - r.w / 2, r.y, r.s])));
    let big = R[0]; R.forEach((r) => { if (r.w * r.d > big.w * big.d) big = r; });
    const plan = dedupe(C.planPoints(b, big.w, big.d).map((p) => [p[0] + big.cx, p[1] + big.cz, p[2] ? 1 : 0]));
    return { side: tidy(simplifyClosed(side, 0.2)), plan: tidy(simplifyClosed(plan, 0.2)), front: tidy(simplifyClosed(front, 0.2)) };
  }

  /* the three curves must agree: side and front share the height, side and plan the depth, front and plan the width.
     The curve just edited wins; the other two are stretched to match (undo puts them back). */
  const ext = (c, k) => { let a = Infinity, b = -Infinity; c.forEach((p) => { a = Math.min(a, p[k]); b = Math.max(b, p[k]); }); return [a, b]; };
  function remap(c, k, to) { const from = ext(c, k), span = from[1] - from[0];
    return c.map((p) => { const q = p.slice(); q[k] = r1(span < 1e-6 ? (to[0] + to[1]) / 2 : to[0] + (p[k] - from[0]) * (to[1] - to[0]) / span); return q; }); }
  function sync(b, key) {
    if (key === "side") { b.front = remap(b.front, 1, ext(b.side, 1)); b.plan = remap(b.plan, 1, ext(b.side, 0)); }
    if (key === "front") { b.side = remap(b.side, 1, ext(b.front, 1)); b.plan = remap(b.plan, 0, ext(b.front, 0)); }
    if (key === "plan") { b.front = remap(b.front, 0, ext(b.plan, 0)); b.side = remap(b.side, 0, ext(b.plan, 1)); }
  }

  /* a hand-drawn stroke (mm) -> a curve: resample evenly, find corners (turning that happens at one spot), simplify */
  function strokeToCurve(raw) {
    if (raw.length < 4) return null;
    const xs = raw.map((p) => p[0]), ys = raw.map((p) => p[1]);
    const diag = Math.hypot(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)); if (diag < 6) return null;
    const closed = dist(raw[0], raw[raw.length - 1]) < diag * 0.1;
    const step = diag * 0.012, S = [raw[0].slice(0, 2)]; let acc = 0;
    for (let i = 1; i < raw.length; i++) { let a = raw[i - 1], b = raw[i], d = dist(a, b);
      while (acc + d >= step) { const t = (step - acc) / d; const p = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; S.push(p); a = p; d = dist(a, b); acc = 0; }
      acc += d; }
    if (closed) while (S.length > 3 && dist(S[S.length - 1], S[0]) < step * 1.5) S.pop(); else S.push(raw[raw.length - 1].slice(0, 2));
    const n = S.length; if (n < 4) return null;
    const at = (i) => closed ? S[(i + n) % n] : S[Math.max(0, Math.min(n - 1, i))];
    const turn = (i, k) => { const a = at(i - k), b = at(i), c = at(i + k), u = [b[0] - a[0], b[1] - a[1]], v = [c[0] - b[0], c[1] - b[1]];
      const lu = Math.hypot(...u), lv = Math.hypot(...v); if (lu < 1e-9 || lv < 1e-9) return 0;
      return Math.acos(Math.max(-1, Math.min(1, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))) * 180 / Math.PI; };
    const small = S.map((_, i) => turn(i, 2)), large = S.map((_, i) => turn(i, 6));
    S.forEach((p, i) => {
      if (!closed && (i < 3 || i > n - 4)) return;
      const peak = [-2, -1, 1, 2].every((d) => { const j = closed ? (i + d + n) % n : i + d; return j < 0 || j >= n || small[j] <= small[i]; });
      // a corner turns at one spot: the turn over a short window is most of the turn over a long one (an arc spreads it out),
      // and the long window turns too (hand jitter does not)
      if (peak && small[i] > 20 && large[i] > 15 && small[i] >= 0.55 * large[i]) p[2] = 1;
    });
    if (!closed) { S[0][2] = 1; S[n - 1][2] = 1; }              // an open stroke is closed with a straight edge: its ends are corners
    return snap(tidy(simplifyClosed(S, Math.max(0.35, diag * 0.005))), diag);
  }
  /* a straight edge drawn within 3 degrees of flat or plumb is made exactly flat or plumb: that is what a designer means */
  function snap(c, diag) {
    const n = c.length, out = c.map((p) => p.slice());
    for (let i = 0; i < n; i++) {
      const a = out[i], b = out[(i + 1) % n]; if (!a[2] || !b[2]) continue;
      const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy); if (len < diag * 0.04) continue;
      const ang = Math.abs(Math.atan2(dy, dx) * 180 / Math.PI) % 180;
      if (ang < 3 || ang > 177) { const y = r1((a[1] + b[1]) / 2); a[1] = y; b[1] = y; }
      else if (Math.abs(ang - 90) < 3) { const x = r1((a[0] + b[0]) / 2); a[0] = x; b[0] = x; }
    }
    return out;
  }

  /* ---------- the panel ---------- */
  function sketchPanel(api) {
    const $ = (t, c, h) => { const e = document.createElement(t); if (c) e.className = c; if (h != null) e.innerHTML = h; return e; };
    const css = $("style", null, `.sk h3{display:flex;align-items:center;gap:8px}.sk h3 span{flex:1}
.sk .tools{display:flex;gap:6px;align-items:center;margin:0 0 8px;flex-wrap:wrap}.sk .ib{width:36px;height:32px;border-radius:16px;border:0;background:transparent;color:var(--onv);cursor:pointer;display:inline-grid;place-items:center}
.sk .ib svg,.sk .chip svg{width:18px;height:18px;fill:currentColor}.sk .ib:disabled{opacity:.38;cursor:default}
.sk .view{margin:0 0 10px}.sk .vh{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--onv);margin:0 0 4px}.sk .vh b{color:var(--on);font-weight:500;letter-spacing:.4px;text-transform:uppercase;font-size:11px}
.sk .vh .ib{width:28px;height:24px;margin-left:auto}.sk .vh .ib[aria-pressed=true]{color:var(--p)}
.sk canvas{display:block;width:100%;border-radius:12px;background:var(--s1);touch-action:none;cursor:crosshair}
.sk .st{font-size:12px;line-height:16px;color:var(--onv);margin:2px 0 0;min-height:16px}.sk .bodies{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 8px}.sk .bodies[hidden]{display:none}
.sk .yours{color:var(--p);font-weight:500}.sk .yours[hidden]{display:none}`);
    document.head.appendChild(css);
    const card = $("div", "card sk"), head = $("h3", null, "<span>Sketch</span>");
    const tools = $("div", "tools"), drawB = $("button", "chip state", ICON.draw + "Draw"), undoB = $("button", "ib state", ICON.undo), redoB = $("button", "ib state", ICON.redo);
    drawB.setAttribute("aria-pressed", "false"); drawB.title = "Draw a new outline on any of the three views"; undoB.title = "Undo (Ctrl+Z)"; redoB.title = "Redo (Ctrl+Shift+Z)";
    tools.append(drawB, undoB, redoB);
    const chips = $("div", "bodies"), status = $("p", "st"), hint = $("p", "st", "Drag a point. Double-tap a point to make it sharp. Double-tap the line to add a point.");
    card.append(head, chips, tools); api.slot.appendChild(card);

    let spec = api.spec, bi = 0, drawing = false, busy = null, hist = [], at = -1, saveT = 0, lastTap = null, hover = null, fitted = null;
    const cs = getComputedStyle(document.documentElement), tok = (k, d) => cs.getPropertyValue(k).trim() || d;
    const V = VIEWS.map((v) => {
      const box = $("div", "view"), vh = $("div", "vh", `<b>${v.label}</b><span>${v.hint}</span>`), yours = $("span", "yours", "· drawn by you"), lock = $("button", "ib state");
      const cv = $("canvas"); box.append(vh, cv); vh.append(yours, lock); card.append(box);
      return Object.assign({}, v, { box, cv, lock, yours, s: 1, ox: 0, oy: 0, W: 300, H: 140 });
    });
    card.append(status, hint);

    const bodyList = () => C.bodies(spec);
    const body = () => bodyList()[bi];
    const L = () => C.layout(spec)[bi];
    const curves = () => derive(spec, bi);
    const off = (axis) => { const b = body(); return axis === 0 ? (b.x || 0) : axis === 1 ? L().base : (b.z || 0); };
    const toW = (v, p) => [p[0] + off(AX[v.key][0]), p[1] + off(AX[v.key][1])];
    const toL = (v, a, b) => [a - off(AX[v.key][0]), b - off(AX[v.key][1])];
    const px = (v, a, b) => [v.ox + a * v.s, v.up ? v.oy - b * v.s : v.oy + b * v.s];
    const mm = (v, x, y) => [(x - v.ox) / v.s, v.up ? (v.oy - y) / v.s : (y - v.oy) / v.s];
    const isLocked = (key) => body().shape === "sketchBody" && (body().locked || []).includes(key);

    /* pick a body: the biggest one by default */
    function pickDefault() { let best = 0, bv = -1; C.layout(spec).forEach((l, i) => { const b = C.bounds({ bodies: [Object.assign({}, l.body, { y: 0 })] }).size, v2 = b[0] * b[1] * b[2]; if (v2 > bv) { bv = v2; best = i; } }); return best; }
    function drawChips() {
      chips.textContent = ""; const list = bodyList(); chips.hidden = list.length < 2;
      list.forEach((b, i) => { const c = $("button", "chip state"); c.textContent = b.id || "body " + (i + 1); c.setAttribute("aria-pressed", i === bi); c.onclick = () => { bi = i; drawChips(); fit(); paint(); }; chips.append(c); });
    }

    /* every canvas shares one scale, fitted to the whole product plus room to draw bigger */
    function fit() {
      const B = C.bounds(spec), cur = curves(), W = Math.max(200, card.clientWidth - 32), m = 14;
      const exts = V.map((v) => { const [ha, va] = AX[v.key];
        let h0 = B.min[ha], h1 = B.max[ha], v0 = B.min[va], v1 = B.max[va];
        cur[v.key].forEach((p) => { const w = toW(v, p); h0 = Math.min(h0, w[0]); h1 = Math.max(h1, w[0]); v0 = Math.min(v0, w[1]); v1 = Math.max(v1, w[1]); });
        const ph = (h1 - h0) * 0.12 + 4, pv = (v1 - v0) * 0.12 + 4; return [h0 - ph, h1 + ph, v0 - pv, v1 + pv]; });
      const s = Math.min(...exts.map((e) => Math.min((W - 2 * m) / (e[1] - e[0]), (230 - 2 * m) / (e[3] - e[2]))));
      V.forEach((v, i) => { const e = exts[i]; v.s = s; v.W = W; v.H = Math.max(96, Math.min(230, (e[3] - e[2]) * s + 2 * m));
        v.ox = W / 2 - (e[0] + e[1]) / 2 * s; const vc = (e[2] + e[3]) / 2; v.oy = v.up ? v.H / 2 + vc * s : v.H / 2 - vc * s;
        const dpr = Math.min(2, devicePixelRatio || 1); v.cv.width = Math.round(W * dpr); v.cv.height = Math.round(v.H * dpr); v.cv.style.height = v.H + "px"; v.dpr = dpr; });
      fitted = JSON.stringify(B);
    }

    function paint() {
      const cur = curves(), P = tok("--p", "#FFB784"), OL = tok("--ol", "#988F87"), OLV = tok("--olv", "#4B453F"), ON = tok("--on", "#E6E1DC");
      V.forEach((v) => {
        const x = v.cv.getContext("2d"); x.setTransform(v.dpr, 0, 0, v.dpr, 0, 0); x.clearRect(0, 0, v.W, v.H);
        // grid every 10 or 50 or 100 mm, floor line darker
        const g = [10, 50, 100, 500].find((k) => k * v.s >= 9) || 500; x.strokeStyle = OLV; x.globalAlpha = 0.45; x.lineWidth = 1; x.beginPath();
        for (let a = Math.ceil(mm(v, 0, 0)[0] / g) * g; px(v, a, 0)[0] < v.W; a += g) { const X = Math.round(px(v, a, 0)[0]) + 0.5; x.moveTo(X, 0); x.lineTo(X, v.H); }
        const b0 = Math.min(mm(v, 0, 0)[1], mm(v, 0, v.H)[1]), b1 = Math.max(mm(v, 0, 0)[1], mm(v, 0, v.H)[1]);
        for (let b = Math.ceil(b0 / g) * g; b <= b1; b += g) { const Y = Math.round(px(v, 0, b)[1]) + 0.5; x.moveTo(0, Y); x.lineTo(v.W, Y); }
        x.stroke(); x.globalAlpha = 1;
        if (v.up) { const Y = Math.round(px(v, 0, 0)[1]) + 0.5; x.strokeStyle = OL; x.beginPath(); x.moveTo(0, Y); x.lineTo(v.W, Y); x.stroke(); }
        // the other bodies, for context
        bodyList().forEach((b, i) => { if (i === bi) return; const c = derive(spec, i)[v.key], l = C.layout(spec)[i], o = (axis) => axis === 0 ? (b.x || 0) : axis === 1 ? l.base : (b.z || 0);
          const pts = C.smooth(c, true, 6); x.setLineDash([4, 4]); x.strokeStyle = OL; x.lineWidth = 1; x.beginPath();
          pts.forEach((p, k) => { const q = px(v, p[0] + o(AX[v.key][0]), p[1] + o(AX[v.key][1])); k ? x.lineTo(...q) : x.moveTo(...q); }); x.closePath(); x.stroke(); x.setLineDash([]); });
        // this body's curve, smoothed exactly as the 3D model uses it, then its points
        const c = busy && busy.stroke && busy.v === v ? null : cur[v.key];
        if (c) {
          const pts = C.smooth(c, true, 10); x.strokeStyle = P; x.lineWidth = 2; x.lineJoin = "round"; x.beginPath();
          pts.forEach((p, k) => { const q = px(v, ...toW(v, p)); k ? x.lineTo(...q) : x.moveTo(...q); }); x.closePath(); x.stroke();
          if (!drawing) c.forEach((p, k) => { const [X, Y] = px(v, ...toW(v, p)), h = hover && hover.v === v && hover.i === k, r = h ? 5.5 : 3.8;
            x.fillStyle = h ? ON : P; x.strokeStyle = tok("--s1", "#1B1B1D"); x.lineWidth = 1.5; x.beginPath();
            if (p[2]) x.rect(X - r, Y - r, 2 * r, 2 * r); else x.arc(X, Y, r, 0, 2 * Math.PI); x.fill(); x.stroke(); });
        }
        if (busy && busy.stroke && busy.v === v) { x.strokeStyle = P; x.lineWidth = 2.5; x.lineCap = "round"; x.beginPath(); busy.raw.forEach((p, k) => { const q = px(v, ...toW(v, p)); k ? x.lineTo(...q) : x.moveTo(...q); }); x.stroke(); }
        const lk = isLocked(v.key); v.lock.innerHTML = lk ? ICON.lock : ICON.open; v.lock.setAttribute("aria-pressed", lk); v.yours.hidden = !lk;
        v.lock.title = lk ? "Drawn by you: Hommie keeps this curve. Click to let Hommie change it." : "Hommie may change this curve. Click to lock it.";
        v.lock.disabled = body().shape !== "sketchBody";
      });
      undoB.disabled = at <= 0; redoB.disabled = at >= hist.length - 1; drawB.setAttribute("aria-pressed", drawing);
      V.forEach((v) => { v.cv.style.cursor = drawing ? "crosshair" : hover && hover.v === v ? "grab" : "default"; });
    }

    /* ---------- edits ---------- */
    function editable() {                                        // a copy of the spec with this body as a sketchBody
      const next = clone(spec), list = next.bodies || [next.body], b = list[bi];
      if (b.shape !== "sketchBody") {
        const c = derive(spec, bi), nb = { id: b.id, shape: "sketchBody" };
        ["y", "x", "z", "wall", "material", "color", "name"].forEach((k) => { if (b[k] !== undefined) nb[k] = b[k]; });
        Object.assign(nb, { side: c.side, plan: c.plan, front: c.front, locked: [] }); if (nb.id === undefined) delete nb.id;
        if (next.bodies) next.bodies[bi] = nb; else next.body = nb;
      }
      return next;
    }
    const bodyOf = (s) => (s.bodies || [s.body])[bi];
    function apply(next, light) { spec = next; api.rebuild(next, true, light); }
    function setCurve(key, c, light) {
      const next = editable(), b = bodyOf(next); b[key] = c; sync(b, key);
      if (!b.locked.includes(key)) b.locked.push(key);
      apply(next, light);
    }
    function commit(label) {
      const s = JSON.stringify(spec); if (hist[at] === s) return;
      hist.splice(at + 1); hist.push(s); at = hist.length - 1; fit(); paint(); save(label);
    }
    function restore(i) { at = i; spec = JSON.parse(hist[i]); bi = Math.min(bi, bodyList().length - 1); api.rebuild(spec, true); drawChips(); fit(); paint(); save("undo"); }
    function save(label) {
      clearTimeout(saveT); if (parent === window) return;
      status.textContent = "Saving…";
      saveT = setTimeout(() => parent.postMessage({ hommie: "spec-save", spec, label: label || "" }, "*"), 450);
    }
    addEventListener("message", (e) => { if (e.source === parent && e.data && e.data.hommie === "spec-saved") status.textContent = e.data.ok ? "Saved to " + e.data.file : "Not saved: " + (e.data.error || "Hommie is not reachable"); });

    /* ---------- pointer ---------- */
    function hit(v, X, Y, touch) {
      const c = curves()[v.key], R = touch ? 20 : 11; let best = null, bd = R;
      c.forEach((p, i) => { const q = px(v, ...toW(v, p)), d = Math.hypot(q[0] - X, q[1] - Y); if (d < bd) { bd = d; best = i; } });
      return best;
    }
    function hitLine(v, X, Y) {
      const c = curves()[v.key], per = 10, pts = C.smooth(c, true, per); let best = null, bd = 10;
      pts.forEach((p, k) => { const q = px(v, ...toW(v, p)), d = Math.hypot(q[0] - X, q[1] - Y); if (d < bd) { bd = d; best = Math.floor(k / per); } });
      return best;
    }
    let raf = 0, pending = null;
    const live = (fn) => { pending = fn; if (!raf) raf = requestAnimationFrame(() => { raf = 0; const f = pending; pending = null; if (f) f(); paint(); }); };

    V.forEach((v) => {
      const pos = (e) => { const r = v.cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
      v.cv.addEventListener("pointerdown", (e) => {
        if (busy) return;                                         // one finger at a time
        const [X, Y] = pos(e); v.cv.setPointerCapture(e.pointerId);
        if (drawing) { busy = { v, stroke: true, raw: [toL(v, ...mm(v, X, Y))], id: e.pointerId }; paint(); return; }
        const i = hit(v, X, Y, e.pointerType === "touch");
        busy = { v, i, id: e.pointerId, X, Y, moved: false };
      });
      v.cv.addEventListener("pointermove", (e) => {
        const [X, Y] = pos(e);
        if (!busy) { const i = hit(v, X, Y, e.pointerType === "touch"); const h = i === null ? null : { v, i }; if (JSON.stringify([h && h.i, h && h.v.key]) !== JSON.stringify([hover && hover.i, hover && hover.v.key])) { hover = h; paint(); } return; }
        if (busy.v !== v || busy.id !== e.pointerId) return;
        if (busy.stroke) {
          const p = toL(v, ...mm(v, X, Y)), last = busy.raw[busy.raw.length - 1]; if (dist(p, last) * v.s < 2) return;
          busy.raw.push(p); const c = strokeToCurve(busy.raw); live(() => { if (c && c.length >= 3) setCurve(v.key, c, true); });
          return;
        }
        if (busy.i === null) return;
        if (!busy.moved && Math.hypot(X - busy.X, Y - busy.Y) < 3) return;
        busy.moved = true; const p = toL(v, ...mm(v, X, Y)), i = busy.i;
        live(() => { const c = curves()[v.key].map((q) => q.slice()); c[i][0] = r1(p[0]); c[i][1] = r1(p[1]); setCurve(v.key, c, true); });
      });
      const end = (e) => {
        if (!busy || busy.v !== v || busy.id !== e.pointerId) return;
        const b = busy; busy = null;
        if (raf) { cancelAnimationFrame(raf); raf = 0; if (pending) pending(); pending = null; }
        if (b.stroke) { const c = strokeToCurve(b.raw); if (c && c.length >= 3) { setCurve(v.key, c, false); commit("draw " + v.key); } else { api.rebuild(spec, true); paint(); } return; }
        if (b.moved) { api.rebuild(spec, true); commit("move a " + v.key + " point"); return; }
        // a tap: the second tap on the same spot toggles a point sharp, or adds a point on the line
        const [X, Y] = pos(e), now = performance.now(), same = lastTap && lastTap.v === v && now - lastTap.t < 380 && Math.hypot(X - lastTap.X, Y - lastTap.Y) < 14;
        lastTap = same ? null : { v, t: now, X, Y };
        if (!same) return;
        const i = hit(v, X, Y, e.pointerType === "touch");
        if (i !== null) { const c = curves()[v.key].map((q) => q.slice()); c[i] = c[i][2] ? [c[i][0], c[i][1]] : [c[i][0], c[i][1], 1]; setCurve(v.key, c, false); commit("sharp point"); return; }
        const seg = hitLine(v, X, Y);
        if (seg !== null) { const c = curves()[v.key].map((q) => q.slice()), p = toL(v, ...mm(v, X, Y)); c.splice(seg + 1, 0, [r1(p[0]), r1(p[1])]); setCurve(v.key, c, false); commit("add point"); }
      };
      v.cv.addEventListener("pointerup", end); v.cv.addEventListener("pointercancel", end);
      v.cv.addEventListener("pointerleave", () => { if (!busy && hover && hover.v === v) { hover = null; paint(); } });
      v.lock.onclick = () => { if (body().shape !== "sketchBody") return; const next = clone(spec), b = bodyOf(next), k = v.key;
        b.locked = (b.locked || []).includes(k) ? b.locked.filter((x) => x !== k) : (b.locked || []).concat(k); apply(next); commit("lock"); };
    });
    addEventListener("keydown", (e) => {
      const z = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z";
      if (z && !e.shiftKey && at > 0) { e.preventDefault(); restore(at - 1); }
      else if ((z && e.shiftKey) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y")) { e.preventDefault(); if (at < hist.length - 1) restore(at + 1); }
      else if ((e.key === "Delete" || e.key === "Backspace") && hover && !busy) {
        const c = curves()[hover.v.key]; if (c.length <= 3) { status.textContent = "A curve needs at least 3 points."; return; }
        e.preventDefault(); const k = hover.v.key, n = c.filter((_, j) => j !== hover.i).map((q) => q.slice()); hover = null; setCurve(k, n, false); commit("delete point");
      }
    });
    drawB.onclick = () => { drawing = !drawing; hint.textContent = drawing ? "Draw an outline on Side, Top or Front. Lift to finish. Corners you draw stay sharp." : "Drag a point. Double-tap a point to make it sharp. Double-tap the line to add a point."; paint(); };
    undoB.onclick = () => { if (at > 0) restore(at - 1); };
    redoB.onclick = () => { if (at < hist.length - 1) restore(at + 1); };

    // changes from elsewhere (not this panel) reset the view of the curves
    api.onChange.push((s) => { if (s !== spec) { spec = s; bi = Math.min(bi, bodyList().length - 1); drawChips(); fit(); paint(); } });
    new ResizeObserver(() => { fit(); paint(); }).observe(card);
    bi = pickDefault(); hist = [JSON.stringify(spec)]; at = 0; drawChips(); fit(); paint();
    // warm up: build this body once as curves while nothing happens, so the first real stroke is as quick as the rest
    setTimeout(() => { try { const g = SpecView.build(editable(), true); g.traverse((o) => { if (o.geometry) o.geometry.dispose(); }); strokeToCurve([[0, 0], [10, 0], [10, 10], [0, 10], [0, 1]]); } catch (e) { /* only a warm-up */ } }, 200);

    // for tests and for Hommie: where a point in mm lands on screen, and the current curves
    api.sketch = { views: V, curves, body: () => bi, setBody: (i) => { bi = i; drawChips(); fit(); paint(); },
      client: (key, a, b) => { const v = V.find((x) => x.key === key), r = v.cv.getBoundingClientRect(), q = px(v, ...toW(v, [a, b])); return [r.left + q[0], r.top + q[1]]; },
      setDrawing: (on) => { drawing = !!on; paint(); }, undo: () => undoB.onclick(), redo: () => redoB.onclick(), history: () => ({ at, n: hist.length }) };
  }

  window.SpecSketch = { derive, strokeToCurve, simplifyClosed, sync };
  (window.SpecView.plugins = window.SpecView.plugins || []).push(sketchPanel);
})();
