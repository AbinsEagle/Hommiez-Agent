#!/usr/bin/env python3
"""show.py <project dir> "<title>" <file.html | spec.json>: put a page in the Canvas window (Hommie's second window, like Claude's artifacts).
A .json form spec (see the hommiez-design skill) is wrapped in the spec viewer: 3D, front/side/top, dimensions, checks,
and the sketch panel. What the user draws there is saved back into that same spec file.
The file is copied into <project dir>/artifacts/ and listed in index.json; the Canvas window picks it up and opens on it.
The page must be one self-contained HTML file. three.js is available offline:
  <script src="/canvas/vendor/three.min.js"></script><script src="/canvas/vendor/OrbitControls.js"></script>
It runs sandboxed: no network, no access to Hommie. Showing the same title again replaces that page (a new version)."""
import json, os, re, shutil, sys, time

VIEWER = """<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/canvas/vendor/m3.css">
<script src="/canvas/vendor/three.min.js"></script><script src="/canvas/vendor/OrbitControls.js"></script>
<script src="/canvas/vendor/spec-core.js"></script><script src="/canvas/vendor/spec-view.js"></script><script src="/canvas/vendor/spec-sketch.js"></script>
<script>
const SPEC = {spec};
const META = {meta};
SpecView.mount(SPEC, META);
</script>
"""
_META = re.compile(r"^const META = (\{.*\});$", re.M)


def _js(obj):
    return json.dumps(obj).replace("</", "<\\/")


def viewer_page(spec, title, rel):
    """The Canvas page for a spec. rel is the spec file, relative to the project folder: the sketch panel saves back to it."""
    return VIEWER.replace("{meta}", _js({"title": title, "file": rel})).replace("{spec}", _js(spec))


def read_meta(html):
    """{title, file} of a spec page, or None when the page is not one."""
    m = _META.search(html)
    try:
        meta = json.loads(m.group(1)) if m else None
    except ValueError:
        return None
    return meta if isinstance(meta, dict) and isinstance(meta.get("file"), str) else None


def dump_spec(spec):
    """Spec JSON as people and agents read it: indented, but every point or short number list on one line."""
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    text = re.sub(r"\[\s*(-?[\d.eE+-]+(?:,\s*-?[\d.eE+-]+)*)\s*\]", lambda m: "[" + ", ".join(x.strip() for x in m.group(1).split(",")) + "]", text)
    return re.sub(r'\[\s*("[^"\n]*"(?:,\s*"[^"\n]*")*)\s*\]', lambda m: "[" + re.sub(r",\s+", ", ", m.group(1)) + "]", text) + "\n"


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
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(viewer_page(spec, title, rel))
    else:
        shutil.copy(argv[3], os.path.join(d, name))
    items = [i for i in items if i["title"] != title] + [{"title": title, "file": name, "version": ver, "ts": time.time()}]
    tmp = idx + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=1)
    os.replace(tmp, idx)
    print("ok: shown in the Canvas window as", title, f"(v{ver})")


if __name__ == "__main__":
    main(sys.argv)
