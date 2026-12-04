#!/usr/bin/env python3
"""show.py <project dir> "<title>" <file.html | spec.json>: put a page in the Canvas window (Hommie's second window, like Claude's artifacts).
A .json form spec (see the hommiez-design skill) is wrapped in the spec viewer: 3D, front/side/top, dimensions, checks.
The file is copied into <project dir>/artifacts/ and listed in index.json; the Canvas window picks it up and opens on it.
The page must be one self-contained HTML file. three.js is available offline:
  <script src="/canvas/vendor/three.min.js"></script><script src="/canvas/vendor/OrbitControls.js"></script>
It runs sandboxed: no network, no access to Hommie. Showing the same title again replaces that page (a new version)."""
import json, os, re, shutil, sys, time

VIEWER = """<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/canvas/vendor/m3.css">
<script src="/canvas/vendor/three.min.js"></script><script src="/canvas/vendor/OrbitControls.js"></script>
<script src="/canvas/vendor/spec-core.js"></script><script src="/canvas/vendor/spec-view.js"></script>
<script>SpecView.mount({spec}, {title: {title}, file: {file}});</script>
"""

def main(argv):
    if len(argv) != 4 or not os.path.isfile(argv[3]):
        sys.exit(__doc__)
    d = os.path.join(argv[1], "artifacts")
    os.makedirs(d, exist_ok=True)
    idx = os.path.join(d, "index.json")
    try:
        with open(idx) as f:
            items = json.load(f)
    except (OSError, ValueError):
        items = []
    title = argv[2].strip() or "Untitled"
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "page"
    old = next((i for i in items if i["title"] == title), None)
    ver = (old["version"] + 1) if old else 1
    name = f"{slug}-v{ver}.html"
    if argv[3].endswith(".json"):
        with open(argv[3], encoding="utf-8") as f:
            spec = json.load(f)                                   # fails loudly on bad JSON: run validate.js first
        rel = os.path.relpath(os.path.abspath(argv[3]), os.path.abspath(argv[1]))
        page = VIEWER.replace("{title}", json.dumps(title)).replace("{file}", json.dumps(rel)) \
                     .replace("{spec}", json.dumps(spec).replace("</", "<\\/"))
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(page)
    else:
        shutil.copy(argv[3], os.path.join(d, name))
    items = [i for i in items if i["title"] != title] + [{"title": title, "file": name, "version": ver, "ts": time.time()}]
    tmp = idx + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=1)
    os.replace(tmp, idx)
    print("ok: shown in the Canvas window as", title, f"(v{ver})")

main(sys.argv)
