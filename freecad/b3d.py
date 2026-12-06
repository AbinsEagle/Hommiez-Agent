#!/usr/bin/env python3
"""b3d.py <model.py> [--show <project dir> "<title>"] [--freecad] [--timeout S]
Builds a build123d model in its own background process, so nothing it does can take a window down with it.

The model script is plain build123d (from build123d import *) and ends by setting `result`: one shape, or a dict
{"Base": shape, "Lid": shape} for several parts. Keep every dimension a named variable at the top.

What you get, next to the script: <name>.step (all parts, named) and <name>.stl, plus a printed report: each part's size,
volume and face count, and the build time.
  --show      also put an orbitable 3D preview on Hommie's Canvas (tools/show.py), as the next version of "<title>"
  --freecad   also open the STEP in the one FreeCAD window (through send.py) to look at it, measure or make drawings

When it fails you are told how, and where:
  ERROR      the script raised (for example a fillet too big for its edge): the traceback names the line
  CRASHED    the geometry engine aborted the build process: the Python line it was on is printed; only this build died
  TOO SLOW   it ran past the timeout (default 240 s): the line it was stuck on is printed
Exit codes: 0 built, 1 error or crash, 2 usage, 3 too slow."""
import base64, json, os, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = os.path.join(ROOT, ".venv", "bin", "python")

CHILD = r'''
import faulthandler, json, os, sys, time
faulthandler.enable()                                        # on an engine abort, print the Python line it happened on
faulthandler.dump_traceback_later(float(sys.argv[3]) - 3, exit=False)   # before the timeout, print where it is stuck
from build123d import Compound, Shape, export_step, export_stl
script, base = sys.argv[1], sys.argv[2]
t0 = time.time()
g = {"__name__": "__main__", "__file__": script}
exec(compile(open(script).read(), script, "exec"), g)
res = g.get("result")
if res is None:
    sys.exit("ERROR: the script did not set `result` (a shape, or a dict of named shapes)")
parts = res if isinstance(res, dict) else {os.path.splitext(os.path.basename(script))[0]: res}
named = []
for name, shp in parts.items():
    if hasattr(shp, "part"):                                 # a BuildPart context was passed: take its part
        shp = shp.part
    shp.label = name
    named.append((name, shp))
allp = Compound(children=[s for _, s in named]) if len(named) > 1 else named[0][1]
export_step(allp, base + ".step")
export_stl(allp, base + ".stl", tolerance=0.05, angular_tolerance=0.2)
report = []
for name, s in named:
    bb = s.bounding_box()
    report.append({"part": name, "size": [round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z, 2)],
                   "volume": round(s.volume, 1), "faces": len(s.faces()), "valid": bool(s.is_valid() if callable(s.is_valid) else s.is_valid)})
print("REPORT " + json.dumps({"parts": report, "seconds": round(time.time() - t0, 1)}))
'''

VIEWER = """<!doctype html><meta charset=utf-8><title>{title}</title>
<script src="/canvas/vendor/three.min.js"></script><script src="/canvas/vendor/OrbitControls.js"></script>
<style>html,body{{margin:0;height:100%;background:#f4f2ee;font:13px system-ui;color:#333}}#i{{position:fixed;left:12px;top:10px;line-height:1.5;background:#fffc;padding:6px 10px;border-radius:6px}}</style>
<div id=i></div><script>
const STL="{stl}", INFO={info};
const b=Uint8Array.from(atob(STL),c=>c.charCodeAt(0)).buffer,v=new DataView(b),n=v.getUint32(80,true),pos=new Float32Array(n*9);
for(let i=0;i<n;i++)for(let k=0;k<9;k++)pos[i*9+k]=v.getFloat32(84+i*50+12+k*4,true);
const g=new THREE.BufferGeometry();g.setAttribute("position",new THREE.BufferAttribute(pos,3));g.computeVertexNormals();g.rotateX(-Math.PI/2);
g.computeBoundingBox();const c=new THREE.Vector3();g.boundingBox.getCenter(c);g.translate(-c.x,-g.boundingBox.min.y,-c.z);g.computeBoundingSphere();
const R=g.boundingSphere.radius,sc=new THREE.Scene(),cam=new THREE.PerspectiveCamera(35,innerWidth/innerHeight,R/50,R*50);
const r=new THREE.WebGLRenderer({{antialias:true}});r.setPixelRatio(devicePixelRatio);r.setSize(innerWidth,innerHeight);r.setClearColor(0xf4f2ee);document.body.appendChild(r.domElement);
sc.add(new THREE.Mesh(g,new THREE.MeshStandardMaterial({{color:0x7a8089,roughness:.6,metalness:.05}})));
sc.add(new THREE.HemisphereLight(0xffffff,0x666666,0.55));const d=new THREE.DirectionalLight(0xffffff,0.85);d.position.set(R,R*2,R*1.5);sc.add(d);
const grid=new THREE.GridHelper(R*4,40,0xcccccc,0xe2e2e2);sc.add(grid);
cam.position.set(R*1.6,R*1.2,R*1.9);const o=new THREE.OrbitControls(cam,r.domElement);o.target.set(0,(g.boundingBox.max.y-g.boundingBox.min.y)/2,0);o.update();
document.getElementById("i").innerHTML=INFO.parts.map(p=>`<b>${{p.part}}</b> ${{p.size.join(" × ")}} mm · ${{p.faces}} faces`).join("<br>")+`<br>built in ${{INFO.seconds}} s · drag to orbit`;
addEventListener("resize",()=>{{cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix();r.setSize(innerWidth,innerHeight)}});
(function a(){{requestAnimationFrame(a);r.render(sc,cam)}})();
</script>"""


def main(argv):
    if not argv or not argv[0].endswith(".py") or not os.path.isfile(argv[0]):
        print(__doc__)
        return 2
    script = os.path.abspath(argv[0])
    timeout = float(argv[argv.index("--timeout") + 1]) if "--timeout" in argv else 240.0
    base = os.path.splitext(script)[0]
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(CHILD)
    try:
        p = subprocess.run([PY, f.name, script, base, str(timeout)], capture_output=True, text=True, timeout=timeout,
                           cwd=os.path.dirname(script))
    except subprocess.TimeoutExpired as e:
        stuck = _where((e.stderr or b"").decode() if isinstance(e.stderr, bytes) else (e.stderr or ""), script)
        print(f"TOO SLOW: the build ran past {timeout:.0f} s and was stopped. {stuck}Simplify that step (fewer booleans on a "
              "complex solid, fillets last, cuts that overlap faces by a millimetre or more), or raise --timeout.")
        return 3
    finally:
        os.unlink(f.name)
    out, err = p.stdout, p.stderr
    rep = next((l[7:] for l in out.splitlines() if l.startswith("REPORT ")), None)
    printed = "\n".join(l for l in out.splitlines() if not l.startswith("REPORT ")).strip()
    if printed:
        print(printed)
    if p.returncode < 0 or "Fatal Python error" in err:
        sig = signal.Signals(-p.returncode).name if p.returncode < 0 else "fatal error"
        print(f"CRASHED ({sig}): the geometry engine aborted this build. {_where(err, script)}Only this build process "
              "died; nothing else is affected. Change that step (smaller fillet, simpler boolean, no faces that nearly touch) "
              "and build again.")
        return 1
    if p.returncode != 0 or rep is None:
        lines = err.strip().splitlines()
        keep, skip = [], False
        for l in lines:                                    # drop this tool's own wrapper frame; keep the script's and the library's
            if l.startswith('  File "') and "/tmp/" in l and script not in l:
                skip = True
                continue
            if skip and l.startswith("    "):
                continue
            skip = False
            keep.append(l)
        tail = "\n".join(keep[-14:])
        print("ERROR: the script raised.\n" + tail)
        return 1
    info = json.loads(rep)
    for part in info["parts"]:
        s = part["size"]
        print(f"{part['part']}: {s[0]} x {s[1]} x {s[2]} mm, volume {part['volume']} mm3, {part['faces']} faces"
              + ("" if part["valid"] else "  WARNING: not a valid solid"))
    print(f"built in {info['seconds']} s -> {base}.step, {base}.stl")
    if "--show" in argv:
        i = argv.index("--show")
        pdir, title = argv[i + 1], argv[i + 2]
        page = base + ".preview.html"
        with open(base + ".stl", "rb") as f:
            stl = base64.b64encode(f.read()).decode()
        with open(page, "w") as f:
            f.write(VIEWER.format(title=title, stl=stl, info=json.dumps(info)))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "show.py"), pdir, title, page], capture_output=True, text=True)
        print((r.stdout + r.stderr).strip() or "shown on the Canvas")
    if "--freecad" in argv:
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, dir=HERE, prefix="_open_") as f:
            f.write("# noview\nimport Import\nfor o in list(doc.Objects):\n    doc.removeObject(o.Name)\n"
                    f"Import.insert({base + '.step'!r}, doc.Name)\ndoc.recompute()\nGui.SendMsgToActiveView('ViewFit')\n"
                    "print('opened in FreeCAD:', len(doc.Objects), 'objects')\n")
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "send.py"), f.name], capture_output=True, text=True, timeout=110)
            print((r.stdout + r.stderr).strip())
        finally:
            os.unlink(f.name)
    return 0


def _where(err, script):
    """The script line a faulthandler dump points at, as 'It was at line N: <code>. '."""
    lines = [l for l in err.splitlines() if script in l and "line" in l]
    if not lines:
        return ""
    try:
        n = int(lines[0].split("line")[1].split()[0].strip(","))
        code = open(script).read().splitlines()[n - 1].strip()
        return f"It was at line {n}: {code}  "
    except (ValueError, IndexError, OSError):
        return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
