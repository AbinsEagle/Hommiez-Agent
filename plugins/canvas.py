"""Canvas: Hommie's second window, like the artifacts window beside Claude's chat. When she has something to SHOW (a concept
model you can orbit, a drawing, a table, a comparison) she writes one self-contained HTML page and puts it in the Canvas; the
window opens by itself, lists every page she has shown in this project as tabs, and swaps to the newest.

Why: a concept costs far less as a page in the browser than as a CAD model, and a page is easier to judge than a paragraph.
Pages live in projects/<name>/artifacts/ (so they stay with the project and are not committed). They run sandboxed: no network,
no access to Hommie. three.js is bundled (hommie/vendor), so 3D works offline. Needs a Chromium-family browser."""
import json, os, subprocess, threading, time
from hommie.core import HERE

PRIORITY = 26
LABEL = "Canvas"
HELP = "A second window where Hommie shows concept models, drawings and tables, like artifacts beside a chat."
SHOW = os.path.join(HERE, "tools", "show.py")
OPENER = os.path.join(HERE, "tools", "canvas_window.py")

GUIDE = (
    "CANVAS: you have a second window, the Canvas, for anything better seen than heard: a concept to orbit, a drawing, a table, a "
    "comparison. Write ONE self-contained HTML file in the project's folder (never elsewhere), then show it with: "
    "python3 {show} <project dir> \"Title\" <file.html>. The window opens by itself, so NEVER launch a browser or open a file for it yourself (you cannot, and it will be blocked); if it did not open, tell Ebins to say \"open the canvas\". Showing the same title again replaces that "
    "page as a new version, so iterate on one page instead of making many. For 3D use the bundled three.js: "
    "<script src=\"/canvas/vendor/three.min.js\"></script><script src=\"/canvas/vendor/OrbitControls.js\"></script> (version r147, "
    "global THREE and THREE.OrbitControls). No other network access exists; embed data and styles inline. "
    "FORMS: the form of one product shell is a JSON form spec (see FORM DESIGN): show the .json file itself with show.py and the "
    "Canvas wraps it in the spec viewer with the sketch panel. "
    "CONCEPT PAGES (comparing assemblies of several parts, such as legs, frames or brackets): do not hand-write a viewer. Use the "
    "built-in Material 3 concept viewer: the page is only a data block. Exactly: "
    "<link rel=\"stylesheet\" href=\"/canvas/vendor/m3.css\"><script src=\"/canvas/vendor/three.min.js\"></script>"
    "<script src=\"/canvas/vendor/OrbitControls.js\"></script><script src=\"/canvas/vendor/concept.js\"></script><script>"
    "Concept.mount({title, note, concepts:[{id, name, idea, params:[{k, label, min, max, step, v}], build:(THREE,P)=>Object3D, "
    "dims:(P)=>[[label, value text]]}]})</script>. Units are millimetres and Z is up. build() makes the massing from boxes and cylinders, "
    "reading every size from P (the slider values) and from named constants, centred on x=0,y=0 and standing on z=0; dims() returns the "
    "table rows. Give 3 or 4 sliders for the dimensions that matter most. The viewer already provides tabs, front/side/top/3D views, live "
    "dimension lines, a scale figure and an Approve button that records the choice and sends you on to the Spec; do not rebuild any of that. "
    "Make the three concepts differ in idea (safe, fewer parts, breaks an assumption), each with a one-line idea. Use plain THREE materials "
    "(MeshStandardMaterial) with realistic colours for the material. Then say in one or two spoken sentences what is on the Canvas and which "
    "concept you recommend; "
    "do not read the page aloud. Ebins approving a concept means its dimensions become the Spec table.")

_ctx = None

def _ui(ctx):
    return next((b for b in ctx.services("background") if hasattr(b, "token") and hasattr(b, "server")), None)

def _url(ctx):
    ui = _ui(ctx)
    return f"http://127.0.0.1:{ui.server.server_port}/canvas?t={ui.token}" if ui and getattr(ui, "server", None) else None

def _open(ctx):
    url = _url(ctx)
    if not url:
        return "The window server is not ready."
    subprocess.Popen(["python3", OPENER, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return "Canvas opened."

def _index():
    try:
        p = _ctx.project()
        with open(os.path.join(p.dir, "artifacts", "index.json")) as f:
            return json.load(f)
    except Exception:
        return None

def setup(ctx):
    global _ctx
    _ctx = ctx
    ctx.persona(GUIDE.replace("{show}", SHOW))
    ctx.allow(f"Bash(python3 {SHOW}:*)")
    ctx.add_dir(os.path.join(HERE, "hommie", "vendor"))
    ctx.command(r"\b(?:open|show|bring up)\b.*\b(?:the )?canvas\b", lambda m, t: _open(ctx), "canvas_open", priority=56)
    state = {"seen": None}

    def watch():
        """A new page appears in the project: open the window if it is not already open (it then swaps to the newest page itself)."""
        while not getattr(ctx, "stopping", False):
            idx = _index()
            sig = [i["file"] for i in idx] if idx else []
            try:
                proj = ctx.project().name
            except Exception:
                proj = ""
            if proj != state.get("proj"):
                state["proj"], state["seen"] = proj, None        # another project: its old pages are not "new"
            if state["seen"] is not None and any(f not in state["seen"] for f in sig):
                _open(ctx)                                   # (a first page in a project with none yet counts too)
            state["seen"] = sig
            time.sleep(1.5)
    threading.Thread(target=watch, daemon=True).start()

QUICK = [{"id": "canvas", "label": "Canvas", "action": lambda ctx: _open(ctx), "status": lambda ctx: "open"}]
