"""Mark up the screen: say "annotate", "mark this up" or "draw on my screen" (or press the Annotate button in the window).
Hommie freezes your screen, you draw on it with basic shapes (numbered pins with notes, arrows, boxes, circles, lines, splines, free
drawing, text), type what should change and press Submit. She then reads the FreeCAD model (every object, its size, where it
sits on screen, what you have selected) and changes the model script to match, in the one open FreeCAD window.

Why both the picture and the model: a mark on a 3D view is only 2D. The picture says what you mean; the model dump says which
object is under the mark and which number to change.

Privacy: the screenshot goes to the brain only after you press Submit; nothing is captured in the background.
Needs: spectacle (KDE), the system python3 with GTK3 (tools/sketch.py), Pillow in the venv. Delete this file and it is gone."""
import json, os, re, shutil, subprocess, threading, time
from hommie import vision
from hommie.core import HERE

PRIORITY = 76
REQUIRES = ["PIL"]
LAZY = True                                                  # off until you click the Annotate chip or say "annotate"
LABEL = "Annotate"
HELP = "Freezes the screen so you can draw marks and notes; she then changes the FreeCAD model or the Canvas page to match."
WORDS = (r"annotate|mark (?:this|it|that|the (?:screen|model)) up|mark up|draw on (?:my |the )?(?:screen|model|cad|stool)|"
         r"sketch on (?:my |the )?screen|let me (?:draw|mark|sketch|annotate)|open the (?:sketch|drawing|annotation) (?:layer|tool)")
TRIGGERS = [rf"\b(?:{WORDS})\b"]
DEFAULTS = {"keep": 5}
TOOL = os.path.join(HERE, "tools", "sketch.py")
FREECAD = os.path.join(HERE, "freecad")
SAVED = os.path.join(FREECAD, "live", "annotations")        # inside the folder the brain may read

CANVAS_PROMPT = """The user marked up the page on Hommie's Canvas window and wants that page changed. This is about the Canvas
page only: not FreeCAD.

Page on screen: '{title}', version {version}, file {page}. That file is exactly what they marked.
Annotated screenshot of the whole screen (their marks are rose-coloured): {annotated}
The same screenshot without marks: {clean}
Each mark enlarged with what is around it: {crops}
Their marks, in pixels of the {w}x{h} screenshot: {shapes}
Their message: "{message}"

How to work:
1. Read the enlarged mark pictures and the annotated screenshot first. Read every note word for word.
2. Read the page file. For each mark, find the part of the model it is on (the pin's tip, what a line crosses, what a box or circle
   holds) and the named value or values in the file that set that part. A pin's note is the instruction for that spot; a line
   drawn across a part next to a note like "reduce the thickness" marks which dimension is meant (the one measured along that line).
3. Settle, for every mark: part, value name, old value, new value. If a note gives no amount, make a clear but modest change
   (about a quarter) and say the numbers. Ask ONE short question and change nothing only if you truly cannot tell which part a
   mark is on.
4. Change only what the marks ask. Every other part, size, colour and setting stays exactly as in that version: do not bring back
   or undo anything from older versions.
5. Write the whole changed page as one complete HTML file to {out} with the Write tool, then run exactly
   python3 {show} {pdir} "{title}" {out}
   as one plain command (no cd, no variables, no && or | chains). It becomes the next version. Use Read/Edit/Write for files,
   never sed or shell edits.
6. Reply in one to three sentences: for each mark, which part you changed and the old and new size in millimetres."""

PROMPT = """The user marked up a screenshot of their screen and wants the FreeCAD model changed to match.

Annotated screenshot (their marks are rose-coloured): {annotated}
The same screenshot without marks: {clean}
Both are {w}x{h} pixels. Their marks, in pixels of those pictures: {shapes}
Their message: "{message}"

FreeCAD, read just now: {state}
(view_px is each object's box in pixels of the 3D view; the view sits somewhere inside the screenshot, so use it to confirm which
object a mark is on, and trust the picture over the numbers if they disagree. selected = what they had selected, a strong hint.)
{script}
How to work:
1. Open the annotated screenshot with the Read tool and look at it first.
2. Work out what each mark means: a pin points at an object or spot and its note says what to do, a box or circle is a region, an
   arrow is a direction or a move, a line is a length or an edge, a spline is a curved edge or profile that passes through
   its listed points in order, text is a label or instruction. The message ties them together.
3. If it is truly ambiguous which part or how much, ask ONE short question and change nothing. Otherwise do not ask.
4. Change the model by editing the existing script for this model (never a new copy) and running it with send.py, as usual. Keep
   every dimension a named variable. Check the printed size after the run.
5. Say in one or two spoken sentences what you changed, in millimetres."""

def _alive():
    try:
        with open(os.path.join(FREECAD, "live", "alive")) as f:
            return time.time() - float(f.read()) < 5
    except (OSError, ValueError):
        return False

def _state(ctx):
    """The open model as JSON text (read-only script in the FreeCAD window), or a note saying why there is none."""
    if not _alive():
        return "FreeCAD is not open, so only the picture is available."
    probe = os.path.join(FREECAD, "inspect_state.py")
    try:
        r = subprocess.run(["python3", os.path.join(FREECAD, "send.py"), probe], capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.TimeoutExpired):
        return "FreeCAD did not answer, so only the picture is available."
    m = re.search(r"HOMMIE_STATE (\{.*\})", r.stdout)
    return m.group(1) if m else "FreeCAD gave no model data (" + (r.stdout.strip()[-200:] or "no output") + ")."

class Sketch:
    def __init__(self, ctx, cfg):
        self.ctx, self.cfg, self.busy, self.closing, self.from_canvas = ctx, cfg, False, False, False

    def start_from_canvas(self):
        self.from_canvas = True
        return self.start()

    def start(self):
        if self.busy:
            return "The drawing layer is already open."
        self.busy = True
        threading.Thread(target=self._run, daemon=True).start()
        return "Okay, mark it up."

    def _run(self):
        ctx = self.ctx
        stamp = time.strftime("%Y%m%d-%H%M%S")
        folder = os.path.join(SAVED, stamp)
        try:
            os.makedirs(folder, exist_ok=True)
            time.sleep(1.5)                                         # let her finish the short acknowledgement before the screen freezes
            shot = os.path.join(folder, "desktop.png")
            vision.capture().save(shot)
            r = subprocess.run(["/usr/bin/python3", TOOL, shot, folder], env={**os.environ, "GDK_BACKEND": "x11"},
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            os.unlink(shot)
            if r.returncode != 0:
                if r.returncode != 2 and not self.closing:
                    ctx.log("sketch layer failed: " + r.stderr.strip()[-300:])
                    ctx.say("The drawing layer didn't start. The log has the reason.")
                return
            with open(os.path.join(folder, "annotated.json")) as f:
                data = json.load(f)
            self._send(folder, data)
        except Exception as e:
            ctx.log(f"sketch failed: {e}")
        finally:
            self.busy = False
            self._tidy()

    @staticmethod
    def _crops(folder, data):
        """Each mark cut out of the annotated picture with room around it and enlarged 2x: small text and thin lines stay legible."""
        try:
            from PIL import Image
            img = Image.open(os.path.join(folder, "annotated.png"))
        except Exception:
            return []
        out = []
        for i, sh in enumerate(data.get("shapes") or []):
            pts = [sh[k] for k in ("at", "from", "to") if isinstance(sh.get(k), list)] + [p for p in sh.get("points") or [] if isinstance(p, list)]
            if isinstance(sh.get("box"), list) and len(sh["box"]) == 4:
                pts += [sh["box"][:2], sh["box"][2:]]
            if not pts:
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            pad = 140 + (260 if sh.get("note") else 0)             # a pin's note is drawn to the right of it
            x0, y0 = max(0, min(xs) - 140), max(0, min(ys) - 140)
            x1, y1 = min(img.width, max(xs) + pad), min(img.height, max(ys) + 140)
            if x1 - x0 < 20 or y1 - y0 < 20:
                continue
            f = os.path.join(folder, f"mark{i + 1}.png")
            img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * 2, (y1 - y0) * 2), Image.LANCZOS).save(f)
            what = sh.get("shape") or sh.get("type") or "mark"
            out.append(f"{f} ({what}{' ' + str(sh['n']) if sh.get('n') else ''}{': ' + repr(sh['note']) if sh.get('note') else ''})")
        return out

    def _page(self):
        """(title, version, file, project dir) of the page the Canvas window showed in the last few seconds, or None."""
        try:
            pr = self.ctx.project()
            ui = next(b for b in self.ctx.services("background") if hasattr(b, "canvas_cur"))
            cur, seen = ui.canvas_cur
            if not cur or time.time() - seen > 6:
                return None
            d = os.path.join(pr.dir, "artifacts")
            with open(os.path.join(d, "index.json")) as f:
                it = next(i for i in json.load(f) if i["file"] == cur)
            return it["title"], it["version"], os.path.join(d, cur), pr.dir
        except Exception:
            return None

    def _canvas(self):
        """Text about the Canvas window if it was showing a page (it reports its page every 2 s), else ''."""
        try:
            pr = self.ctx.project()
            ui = next(b for b in self.ctx.services("background") if hasattr(b, "canvas_cur"))
            cur, seen = ui.canvas_cur
            if not cur or time.time() - seen > 6:
                return ""
            d = os.path.join(pr.dir, "artifacts")
            with open(os.path.join(d, "index.json")) as f:
                it = next(i for i in json.load(f) if i["file"] == cur)
        except Exception:
            return ""
        return (f"CANVAS: Hommie's Canvas window was open on the page '{it['title']}' (v{it['version']}, file {os.path.join(d, cur)})"
                + (", and the user pressed Annotate inside the Canvas. " if self.from_canvas else ". ")
                + "If the marks are on that page, they are about it: read that file, write the improved page as a new complete HTML file in the "
                f"project folder {pr.dir}, and show it with python3 {os.path.join(HERE, 'tools', 'show.py')} {pr.dir} "
                f"\"{it['title']}\" <file> (same title, so it becomes the next version). Keep every dimension a named variable. "
                "Marks on the FreeCAD window or elsewhere are about that instead. Say in one or two spoken sentences what changed.\n")

    def _send(self, folder, data):
        ctx = self.ctx
        ctx.emit("state", state="thinking")
        page = self._page()
        if page and (self.from_canvas or not _alive()):
            self.from_canvas = False
            return self._ask(self._canvas_prompt(folder, data, page), len(data["shapes"]), data["message"])
        canvas = self._canvas()
        self.from_canvas = False
        state = "(the user was marking the Canvas page, not FreeCAD; ignore this)" if self.from_canvas_flag(canvas) else _state(ctx)
        script = ""
        try:
            path = os.path.splitext(json.loads(state)["file"])[0] + ".py"
            if os.path.exists(path):
                script = f"The script for this model is {path}.\n"
        except (ValueError, KeyError):
            pass
        brain = ctx.service("brain")
        if brain is None:
            ctx.say("I have no brain loaded to read your marks.")
            return
        prompt = PROMPT.format(annotated=os.path.join(folder, "annotated.png"), clean=os.path.join(folder, "clean.png"),
                               w=data["image"][0], h=data["image"][1], shapes=json.dumps(data["shapes"]),
                               message=data["message"] or "(none, the marks speak for themselves)", state=state, script=script) + ("\n" + canvas if canvas else "")
        self._ask(prompt, len(data["shapes"]), data["message"])

    def _canvas_prompt(self, folder, data, page):
        title, version, path, pdir = page
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "page"
        crops = self._crops(folder, data)
        return CANVAS_PROMPT.format(title=title, version=version, page=path, annotated=os.path.join(folder, "annotated.png"),
                                    clean=os.path.join(folder, "clean.png"), crops="; ".join(crops) or "(none)",
                                    w=data["image"][0], h=data["image"][1], shapes=json.dumps(data["shapes"]),
                                    message=data["message"] or "(none, the notes on the marks say it)",
                                    out=os.path.join(pdir, slug + ".html"), show=os.path.join(HERE, "tools", "show.py"), pdir=pdir)

    def _ask(self, prompt, n, message):
        ctx = self.ctx
        brain = ctx.service("brain")
        if brain is None:
            ctx.say("I have no brain loaded to read your marks.")
            return
        ctx.log(f"sketch: {n} marks, message: {message or '-'}")
        ui = next((b for b in ctx.services("background") if hasattr(b, "confirm") and hasattr(b, "pending")), None)
        with ctx.lock:
            ctx._tl.confirm = ui.confirm if ui else None          # a blocked step asks with the on-screen Allow / Deny buttons
            try:
                reply = brain.ask(prompt)
            finally:
                ctx._tl.confirm = None
        ctx.emit("reply", text=reply, source="sketch")
        if reply:
            ctx.say(reply)
        else:
            ctx.emit("state", state="idle")

    @staticmethod
    def from_canvas_flag(canvas):
        return "pressed Annotate inside the Canvas" in canvas

    def _tidy(self):
        try:
            old = sorted(os.listdir(SAVED))[:-int(self.cfg["keep"])]
            for d in old:
                shutil.rmtree(os.path.join(SAVED, d), ignore_errors=True)
        except OSError:
            pass

_sketch = None

def _quick(ctx):
    return _sketch.start() if _sketch else "The drawing layer isn't loaded."

QUICK = [{"id": "annotate", "label": "Annotate", "action": _quick, "status": lambda ctx: "on" if _sketch and _sketch.busy else "draw"}]

def setup(ctx):
    global _sketch
    if not os.path.exists("/usr/bin/spectacle") or not os.path.exists("/usr/bin/python3") or not os.path.exists(TOOL):
        raise FileNotFoundError("needs spectacle (KDE), the system python3 with GTK3 and tools/sketch.py")
    _sketch = Sketch(ctx, ctx.cfg("sketch", DEFAULTS))
    ctx.add_dir(SAVED)
    ctx.command(TRIGGERS[0], lambda m, text: _sketch.start(), "sketch_start", priority=77)

def teardown(ctx):
    if _sketch and _sketch.busy:                              # switched off while the drawing layer is open: close it quietly
        _sketch.closing = True
        subprocess.run(["pkill", "-f", TOOL], capture_output=True)
