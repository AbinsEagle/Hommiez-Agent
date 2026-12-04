/* Hommiez spec viewer: turns a JSON form spec into a three.js model (needs three.min.js, OrbitControls.js, spec-core.js, m3.css).
   Units are mm. Y is up, +Z is the front, +X is the right side.
   SpecView.build(spec)                  -> THREE.Group (bodies + face parts), userData.bounds
   SpecView.renderViews(spec, {size, mask, parts}) -> {front, side, top, iso} PNG data URLs (render.js, evals); parts:false = body only
   SpecView.mount(spec, {title, note, file}) -> the Canvas page: 3D + front/side/top, dimensions, checks, Approve */
(function () {
  "use strict";
  const C = window.SpecCore;
  const DARK = 0x1d1e20;

  function color(o, fallback) {
    if (o && o.color) return new THREE.Color(o.color);
    if (o && o.material && C.MATERIALS[o.material]) return new THREE.Color(C.MATERIALS[o.material]);
    return new THREE.Color(fallback || C.MATERIALS["abs-white"]);
  }
  function material(o, fallback) {
    const metal = o && /aluminium|steel/.test(o.material || "");
    return new THREE.MeshStandardMaterial({ color: color(o, fallback), roughness: metal ? 0.35 : 0.62, metalness: metal ? 0.55 : 0.0, side: THREE.FrontSide });
  }

  /* one body: the plan outline swept through its rings; sharp rings and sharp plan points become creases */
  function bodyGeometry(L) {
    const b = L.body, R = L.rings.filter((r) => isFinite(r.w) && isFinite(r.d));
    if (R.length < 2) return null;
    const P = R.map((r) => C.planPoints(b, Math.max(r.w, 1e-3), Math.max(r.d, 1e-3)).map((p) => [p[0] + r.cx, r.y, p[1] + r.cz]));
    const n = P[0].length, sharpCol = C.planPoints(b, 100, 100).map((p) => !!p[2]);
    const cols = []; for (let j = 0; j < n; j++) { if (sharpCol[j]) cols.push(j, j); else cols.push(j); }
    const pos = [], idx = [];
    // bands of rings between creases: each band has its own vertices so normals do not smooth across a crease
    const cuts = [0]; for (let i = 1; i < R.length - 1; i++) if (R[i].sharp) cuts.push(i); cuts.push(R.length - 1);
    for (let k = 0; k < cuts.length - 1; k++) {
      const i0 = cuts[k], i1 = cuts[k + 1], base = pos.length / 3, m = cols.length;
      for (let i = i0; i <= i1; i++) cols.forEach((j) => pos.push(...P[i][j]));
      for (let i = 0; i < i1 - i0; i++) for (let c = 0; c < m; c++) {
        const c2 = (c + 1) % m; if (cols[c] === cols[c2]) continue;      // the zero-width gap at a sharp plan point
        const v00 = base + i * m + c, v01 = base + i * m + c2, v10 = base + (i + 1) * m + c, v11 = base + (i + 1) * m + c2;
        idx.push(v00, v10, v01, v01, v10, v11);
      }
    }
    // caps: flat bottom and top
    const cap = (ring, up) => {
      const r = up ? R[R.length - 1] : R[0]; if (r.w < 0.05 || r.d < 0.05) return;
      const pts = P[ring], base = pos.length / 3, y = pts[0][1];
      pts.forEach((p) => pos.push(p[0], y, p[2]));
      const tris = THREE.ShapeUtils.triangulateShape(pts.map((p) => new THREE.Vector2(p[0], p[2])), []);
      tris.forEach(([a, b2, c]) => {
        const A = pts[a], B = pts[b2], Cc = pts[c];
        const ny = (B[2] - A[2]) * (Cc[0] - A[0]) - (B[0] - A[0]) * (Cc[2] - A[2]);   // y of (B-A) x (C-A)
        if ((ny > 0) === up) idx.push(base + a, base + b2, base + c); else idx.push(base + a, base + c, base + b2);
      });
    };
    cap(0, false); cap(R.length - 1, true);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
    return g;
  }

  /* a face part placed on the surface: local Z = the surface normal, local X across the face */
  function basis(sp, face) {
    const n = new THREE.Vector3(...sp.n).normalize();
    // across the face: horizontal on the sides; on top, the x axis laid onto the (maybe sloping) surface
    let X = face === "top" ? new THREE.Vector3(1, 0, 0).addScaledVector(n, -n.x).normalize() : new THREE.Vector3(0, 1, 0).cross(n).normalize();
    if (X.lengthSq() < 1e-6) X = new THREE.Vector3(1, 0, 0);
    const Y = n.clone().cross(X).normalize();
    return new THREE.Matrix4().makeBasis(X, Y, n).setPosition(sp.x, sp.y, sp.z);
  }
  function partObject(spec, p) {
    const sp = C.surfacePoint(spec, p); if (!sp) return null;
    const face = p.face || "front", g = new THREE.Group(), dark = new THREE.MeshStandardMaterial({ color: DARK, roughness: 0.9 });
    const put = (mesh, sp2, lift) => { const M = basis(sp2, face); mesh.applyMatrix4(new THREE.Matrix4().makeTranslation(0, 0, lift)); mesh.applyMatrix4(M); g.add(mesh); };
    if (p.type === "button") {
      const d = C.opt2(p, "diameter"), proud = C.opt2(p, "proud");
      if (proud >= 0) { const h = proud + 1; put(new THREE.Mesh(new THREE.CylinderGeometry(d / 2, d / 2, h, 40).rotateX(Math.PI / 2), material(p, C.MATERIALS["abs-grey"])), sp, h / 2 - 1); }
      else { const ring = new THREE.Mesh(new THREE.CircleGeometry(d / 2 + 0.6, 40), dark), top = new THREE.Mesh(new THREE.CircleGeometry(d / 2 - 0.2, 40), material(p, C.MATERIALS["abs-grey"]));
        put(ring, sp, 0.25); put(top, sp, 0.35); }
    } else if (p.type === "slot") {
      put(new THREE.Mesh(new THREE.PlaneGeometry(C.opt2(p, "width"), C.opt2(p, "height")), dark), sp, 0.25);
    } else if (p.type === "grille") {
      const w = C.opt2(p, "width"), h = C.opt2(p, "height"), ns = C.opt2(p, "slots"), sw = C.opt2(p, "slotWidth"), pitch = ns > 1 ? (w - sw) / (ns - 1) : 0;
      for (let k = 0; k < ns; k++) {
        const off = -w / 2 + sw / 2 + k * pitch, q = Object.assign({}, p);
        if (face === "front" || face === "back") q.x = (p.x || 0) + (face === "back" ? -off : off);
        else if (face === "left" || face === "right") q.z = (p.z || 0) + (face === "left" ? off : -off);
        else q.x = (p.x || 0) + off;
        const s2 = C.surfacePoint(spec, q); if (s2) put(new THREE.Mesh(new THREE.PlaneGeometry(sw, h), dark), s2, 0.25);
      }
    }
    return g;
  }

  /* fast = a live edit: no crease lines (the costly part); they come back with the next full build */
  function build(spec, fast, noParts) {
    const root = new THREE.Group();
    C.layout(spec).forEach((L) => {
      const g = bodyGeometry(L); if (!g) return;
      const mesh = new THREE.Mesh(g, material(L.body)); mesh.userData.body = L.body.id || L.index; root.add(mesh);
      if (fast) return;
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(g, 28), new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.28 }));
      e.userData.edges = true; root.add(e);
    });
    if (!noParts) (spec.parts || []).forEach((p) => { try { const o = partObject(spec, p); if (o) root.add(o); } catch (err) { console.warn("part", p, err); } });
    root.userData.bounds = C.bounds(spec);
    return root;
  }
  function dispose(o) { o.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material && x.material.dispose) x.material.dispose(); }); }

  function lights(scene) {
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8580, 0.55));
    const k = new THREE.DirectionalLight(0xffffff, 0.55); k.position.set(600, 1000, 900); scene.add(k);
    const f = new THREE.DirectionalLight(0xffffff, 0.22); f.position.set(-800, 300, -400); scene.add(f);
  }

  /* camera placement for a view, framing the bounds. ortho views share one scale (mm per pixel) so proportions compare. */
  const VIEWS = { front: [0, 0, 1], side: [-1, 0, 0], top: [0, 1, 0], iso: [1, 0.75, 1.35] };
  function place(cam, view, B, aspect) {
    const c = new THREE.Vector3((B.min[0] + B.max[0]) / 2, (B.min[1] + B.max[1]) / 2, (B.min[2] + B.max[2]) / 2);
    const R = Math.max(B.size[0], B.size[1], B.size[2], 10), d = new THREE.Vector3(...VIEWS[view]).normalize();
    cam.up.set(0, 1, 0); if (view === "top") cam.up.set(0, 0, -1);             // top view: front at the bottom of the picture
    if (cam.isOrthographicCamera) { const half = R * 0.62; cam.left = -half * aspect; cam.right = half * aspect; cam.top = half; cam.bottom = -half; cam.near = 1; cam.far = R * 20; }
    else { cam.near = R / 50; cam.far = R * 40; }
    cam.position.copy(c).addScaledVector(d, cam.isOrthographicCamera ? R * 5 : R * 2.6); cam.lookAt(c); cam.updateProjectionMatrix();
    return c;
  }

  /* every view is rendered twice: a black-on-white mask (the silhouette, for scoring and for the outline) and the shaded picture */
  function renderViews(spec, o) {
    o = o || {}; const S = o.size || 640, maskOnly = !!o.mask;
    const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: false });
    r.setPixelRatio(1); r.setSize(S, S, false);
    const scene = new THREE.Scene(), obj = build(spec, false, o.parts === false), B = obj.userData.bounds; lights(scene); scene.add(obj);
    const mats = new Map(); obj.traverse((x) => { if (x.isMesh) mats.set(x, x.material); });
    const black = new THREE.MeshBasicMaterial({ color: 0x000000 });
    const setMask = (on) => obj.traverse((x) => { if (x.isMesh) x.material = on ? black : mats.get(x); if (x.userData.edges) x.visible = !on; });
    const out = {}, label = { front: "FRONT (seen from +z)", side: "SIDE (seen from the left, front to the right)", top: "TOP (front at the bottom)", iso: "3/4 (front right, above)" };
    const dims = { front: [B.size[0], B.size[1], "W", "H"], side: [B.size[2], B.size[1], "D", "H"], top: [B.size[0], B.size[2], "W", "D"] };
    const cv = document.createElement("canvas"); cv.width = S; cv.height = S; const x = cv.getContext("2d", { willReadFrequently: true });
    for (const v of ["front", "side", "top", "iso"]) {
      const cam = v === "iso" ? new THREE.PerspectiveCamera(30, 1, 1, 1e5) : new THREE.OrthographicCamera();
      place(cam, v, B, 1);
      setMask(true); r.setClearColor(0xffffff, 1); r.render(scene, cam);
      if (maskOnly) { out[v] = r.domElement.toDataURL("image/png"); continue; }
      x.drawImage(r.domElement, 0, 0); const m = x.getImageData(0, 0, S, S).data;
      setMask(false); r.setClearColor(0xe3e5e8, 1); r.render(scene, cam);
      x.drawImage(r.domElement, 0, 0); const img = x.getImageData(0, 0, S, S), d = img.data;
      const fg = (i, j) => i >= 0 && j >= 0 && i < S && j < S && m[(j * S + i) * 4] < 128;
      for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) {             // outline: inside pixels that touch the outside
        if (!fg(i, j) || (fg(i - 1, j) && fg(i + 1, j) && fg(i, j - 1) && fg(i, j + 1))) continue;
        const k = (j * S + i) * 4; d[k] = 40; d[k + 1] = 34; d[k + 2] = 30;
      }
      x.putImageData(img, 0, 0);
      x.fillStyle = "#3a332e"; x.font = "500 15px Roboto, sans-serif"; x.fillText(label[v], 12, 22);
      if (dims[v]) {
        const [a, b, na, nb] = dims[v]; x.font = "400 13px Roboto, sans-serif"; x.fillText(`${na} ${Math.round(a)} mm   ${nb} ${Math.round(b)} mm`, 12, 40);
        const mmpx = (Math.max(B.size[0], B.size[1], B.size[2], 10) * 1.24) / S, want = S * mmpx / 4, e = Math.pow(10, Math.floor(Math.log10(want)));
        const bar = [5, 2, 1].map((f) => f * e).find((v2) => v2 <= want) || e;
        x.fillRect(12, S - 20, bar / mmpx, 3); x.fillText(bar + " mm", 12, S - 26);
      }
      out[v] = cv.toDataURL("image/png");
    }
    black.dispose(); dispose(obj); r.dispose();
    return out;
  }

  /* ---------- the Canvas page ---------- */
  const $ = (t, c, h) => { const e = document.createElement(t); if (c) e.className = c; if (h != null) e.innerHTML = h; return e; };
  const CSS = `html,body{height:100%;margin:0;overflow:hidden}#app{height:100%;display:grid;grid-template-columns:minmax(0,1fr) 340px;grid-template-rows:auto minmax(0,1fr);background:var(--bg)}
#top{grid-column:1/-1;padding:4px 16px 0}#top h1{margin:8px 0 0;font:500 20px/28px var(--font)}#top p{margin:0 0 4px;color:var(--onv)}
#stage{position:relative;margin:12px 0 16px 16px;border-radius:24px;background:var(--s0);overflow:hidden}#stage canvas{display:block;width:100%;height:100%}
#bar{position:absolute;left:12px;top:12px;display:flex;gap:8px;flex-wrap:wrap}
#side{margin:12px 16px 16px;overflow:auto;display:grid;gap:12px;align-content:start}
.msg{margin:6px 0 0;font-size:13px;line-height:18px}.msg.e{color:var(--err)}.msg.w{color:var(--onv)}.msg.ok{color:var(--ok)}
@media (max-width:760px){#app{grid-template-columns:1fr;grid-template-rows:auto 56% auto}#stage{margin:8px}#side{margin:0 8px 8px}}`;

  function mount(spec, cfg) {
    cfg = cfg || {};
    const st = $("style", null, CSS); document.head.appendChild(st);
    const title = cfg.title || spec.name || "Form study"; document.title = title;
    const app = $("div"); app.id = "app"; document.body.appendChild(app);
    const top = $("div"); top.id = "top"; top.append($("h1", null, title)); if (cfg.note || spec.note) top.append($("p", null, cfg.note || spec.note)); app.append(top);
    const stage = $("div"); stage.id = "stage"; const bar = $("div"); bar.id = "bar"; stage.append(bar); app.append(stage);
    const side = $("div"); side.id = "side"; app.append(side);
    const r = new THREE.WebGLRenderer({ antialias: true, alpha: true }); r.setPixelRatio(Math.min(2, devicePixelRatio || 1)); stage.insertBefore(r.domElement, bar);
    const sc = new THREE.Scene(); lights(sc);
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    let grid = null;
    const ground = (B) => {                                   // a grid a few times the product's size, 10 mm or 50 mm squares
      if (grid) { sc.remove(grid); dispose(grid); }
      const R = Math.max(B.size[0], B.size[2], 100), step = R > 600 ? 50 : 10, n = Math.ceil(R * 4 / step / 2) * 2;
      grid = new THREE.GridHelper(n * step, n, dark ? 0x4a4a4c : 0xc9bdb3, dark ? 0x262628 : 0xebe3dc);
      grid.position.set((B.min[0] + B.max[0]) / 2, B.min[1] - 0.5, (B.min[2] + B.max[2]) / 2); sc.add(grid);
    };
    const persp = new THREE.PerspectiveCamera(30, 1, 1, 1e5), ortho = new THREE.OrthographicCamera();
    let cam = persp, view = "iso", obj = null, fig = null, showFig = false, showEdges = true;
    const oc = new THREE.OrbitControls(persp, r.domElement); oc.enableDamping = true;
    const human = () => { const g = new THREE.Group(), m = new THREE.MeshStandardMaterial({ color: 0x7a8590, roughness: 0.9, transparent: true, opacity: 0.5 });
      const b = new THREE.Mesh(new THREE.CylinderGeometry(150, 120, 1450, 20), m); b.position.y = 725; g.add(b);
      const h = new THREE.Mesh(new THREE.SphereGeometry(105, 20, 16), m); h.position.y = 1650; g.add(h); return g; };
    const api = { spec, stage, side, bar, scene: sc, rebuild: null, onChange: [], lastMs: 0, validate: () => C.validate(spec), object: () => obj };
    function aspect() { return stage.clientWidth / Math.max(1, stage.clientHeight); }
    function frame(move) {
      const B = obj.userData.bounds;
      if (fig) { fig.position.set(B.max[0] + 450, 0, 0); fig.visible = showFig; }
      if (!move) return;
      cam = view === "iso" ? persp : ortho;
      const c = place(cam, view, B, aspect()); oc.object = cam; oc.target.copy(c); oc.enableRotate = view === "iso"; oc.update();
    }
    // light = a live edit (a drag, a stroke): rebuild the model only; dimensions and checks follow once the edits pause
    let slow = 0;
    function rebuild(next, keepView, light) {
      const t0 = performance.now();
      if (next) api.spec = spec = next;
      if (obj) { sc.remove(obj); dispose(obj); }
      obj = build(spec, light); obj.traverse((x) => { if (x.userData.edges) x.visible = showEdges; }); sc.add(obj);
      ground(obj.userData.bounds);
      clearTimeout(slow);
      if (light) slow = setTimeout(() => rebuild(null, true), 260); else { table(); checks(); }
      frame(!keepView);
      api.lastMs = performance.now() - t0;
      api.onChange.forEach((f) => f(spec, light));
    }
    api.rebuild = rebuild;
    function resize() { const w = stage.clientWidth, h = stage.clientHeight; r.setSize(w, h, false); persp.aspect = w / Math.max(1, h); persp.updateProjectionMatrix(); if (obj && cam === ortho) place(ortho, view, obj.userData.bounds, aspect()); }
    function loop() { requestAnimationFrame(loop); oc.update(); r.render(sc, cam); }
    // side panel: dimensions, checks, approve
    const dimc = $("div", "card"), chk = $("div", "card"), ok = $("button", "btn filled state");
    ok.innerHTML = '<svg viewBox="0 0 24 24"><path d="M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z"/></svg>Approve this form';
    const slot = $("div"); slot.style.display = "contents"; api.slot = slot;
    side.append(slot, dimc, chk, ok);
    function table() {
      const B = obj.userData.bounds, rows = [["Width (x)", B.size[0]], ["Height (y)", B.size[1]], ["Depth (z)", B.size[2]]];
      C.bodies(spec).forEach((b, i) => rows.push([(b.id || "body " + (i + 1)) + "", b.shape + (b.material ? ", " + b.material : "")]));
      dimc.innerHTML = "<h3>Dimensions</h3><table class=kv>" + rows.map(([k, v]) => `<tr><td class=muted>${k}</td><td>${typeof v === "number" ? Math.round(v) + " mm" : v}</td></tr>`).join("") + "</table>";
    }
    function checks() {
      const v = C.validate(spec), esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
      chk.innerHTML = "<h3>Checks</h3>" + (v.ok && !v.warnings.length ? '<p class="msg ok">Fits: parts sit on the surface, no gaps, walls at least 1.5 mm.</p>' : "") +
        v.errors.map((e) => `<p class="msg e">${esc(e)}</p>`).join("") + v.warnings.map((e) => `<p class="msg w">${esc(e)}</p>`).join("");
    }
    const seg = $("div", "seg");
    [["iso", "3D"], ["front", "Front"], ["side", "Side"], ["top", "Top"]].forEach(([k, t]) => { const b = $("button", "state", t); b.setAttribute("aria-pressed", k === view);
      b.onclick = () => { view = k; [...seg.children].forEach((x) => x.setAttribute("aria-pressed", x === b)); frame(true); }; seg.append(b); });
    const chip = $("button", "chip", "Scale figure"); chip.setAttribute("aria-pressed", showFig); chip.onclick = () => { showFig = !showFig; chip.setAttribute("aria-pressed", showFig); if (fig) fig.visible = showFig; };
    const echip = $("button", "chip", "Edges"); echip.setAttribute("aria-pressed", showEdges); echip.onclick = () => { showEdges = !showEdges; echip.setAttribute("aria-pressed", showEdges); obj.traverse((x) => { if (x.userData.edges) x.visible = showEdges; }); };
    bar.append(seg, chip, echip); fig = human(); sc.add(fig);
    ok.onclick = () => { ok.disabled = true; parent.postMessage({ hommie: "approve", title, concept: title, params: {}, dims: [["Size", obj.userData.bounds.size.map(Math.round).join(" x ") + " mm"]], spec, file: cfg.file || "" }, "*"); ok.innerHTML = "Sent to Hommie"; };
    addEventListener("resize", () => { resize(); frame(false); }); new ResizeObserver(resize).observe(stage); resize(); rebuild(); loop();
    (SpecView.plugins || []).forEach((f) => f(api, cfg));
    return api;
  }

  // SpecView.current is the mounted viewer (one per page), for tests and for the sketch panel's helpers
  window.SpecView = { build, renderViews, place, plugins: [], current: null,
    mount: (spec, cfg) => new Promise((res) => { const go = () => res(window.SpecView.current = mount(spec, cfg)); document.body ? go() : addEventListener("DOMContentLoaded", go); }) };
})();
