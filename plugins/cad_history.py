"""CAD version history: every save of a model in ./freecad is kept (freecad/history.py, written from inside FreeCAD by
journal.py). The History window in the web UI lists them with pictures; Ebins opens, compares, pins or restores one with a
click instead of asking Hommie to rebuild. The newest `keep` versions of each model are kept, plus pinned ones.
A restore brings back the model file and its script together, and Hommie is told on her next turn."""
import json, os, subprocess, sys, time
from hommie.core import HERE

PRIORITY = 23
LABEL = "CAD history"
HELP = "Keeps every saved version of your FreeCAD models: open, compare, pin or restore one from the History button."
DEFAULTS = {"keep": 10}
UI_TITLE = "CAD history"
UI = [{"key": "keep", "label": "Versions kept per model (pinned ones are extra)", "type": "number", "min": 3, "max": 50, "step": 1}]

FC = os.path.join(HERE, "freecad")
sys.path.insert(0, FC)
import history                                                    # noqa: E402  (freecad/history.py, shared with FreeCAD)

_ctx = None


def _cfg():
    return _ctx.cfg("cad_history", DEFAULTS)


def _sync_keep():
    try:
        n = int(_cfg()["keep"])
        if n != history.keep():
            history.set_keep(n)
            for m in history.models():
                history.prune(m["name"])
    except (OSError, ValueError, TypeError):
        pass


def _alive():
    try:
        with open(os.path.join(FC, "live", "alive")) as f:
            return time.time() - float(f.read()) < 5
    except (OSError, ValueError):
        return False


def _running():
    try:
        r = subprocess.run(["flatpak", "ps", "--columns=application"], capture_output=True, text=True, timeout=20)
        return "org.freecad.FreeCAD" in r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _job(code, note=""):
    """Run a small script in the FreeCAD window through send.py (which starts FreeCAD if needed). Returns (ok, output)."""
    path = os.path.join(FC, "live", "history_job_%d.py" % (time.time() * 1000))
    with open(path, "w") as f:
        f.write(code)
    try:
        r = subprocess.run([sys.executable, os.path.join(FC, "send.py"), path], capture_output=True, text=True, timeout=150)
        out = (r.stdout + r.stderr).strip()
        return r.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, "FreeCAD did not answer in time."
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _when(t):
    d = time.time() - t
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if time.localtime(t)[:3] == time.localtime()[:3]:
        return "today " + time.strftime("%H:%M", time.localtime(t))
    if d < 6 * 86400:
        return time.strftime("%a %H:%M", time.localtime(t))
    return time.strftime("%d %b %H:%M", time.localtime(t))


def view(model=""):
    """What the History window shows: the models, and the versions of one."""
    _sync_keep()
    ms = history.models()
    model = model if any(m["name"] == model for m in ms) else (ms[0]["name"] if ms else "")
    vs = history.versions(model) if model else []
    for v in vs:
        v["when"] = _when(v["t"])
        v["thumb"] = history.has_picture(model, v["v"])
    return {"models": [{**m, "when": _when(m["last"])} for m in ms], "model": model, "versions": vs,
            "keep": history.keep(), "freecad": _alive()}


def thumb(model, v):
    try:
        with open(os.path.join(history._dir(model, int(v)), "thumb.png"), "rb") as f:
            return f.read()
    except (OSError, ValueError):
        return None


RESTORE = '''import os, sys
sys.path.insert(0, {fc!r})
import history
name, v = {name!r}, {v}
path = os.path.realpath(os.path.join({fc!r}, name + ".FCStd"))
for d in list(FreeCAD.listDocuments().values()):
    if d.FileName and os.path.realpath(d.FileName) == path:
        g = Gui.getDocument(d.Name)
        if g is not None and g.Modified:          # work he has not saved yet is kept, not thrown away
            tmp = os.path.join(history.LIVE, "unsaved_before_restore.FCStd")
            d.saveCopy(tmp)
            history.snapshot(name, tmp, "You", "unsaved work, kept before restoring v%d" % v)
            os.remove(tmp)
        FreeCAD.closeDocument(d.Name)
new = history.restore(name, v)
FreeCAD.openDocument(path)
print("restored as v%d" % new)
'''

PEEK = '''import os, sys
sys.path.insert(0, {fc!r})
import history
p = os.path.realpath(history.peek({name!r}, {v}))
for d in list(FreeCAD.listDocuments().values()):
    if d.FileName and os.path.realpath(d.FileName) == p:
        FreeCAD.closeDocument(d.Name)
FreeCAD.openDocument(p)
print("opened")
'''


def act(body):
    """One click in the History window. Returns {"note"} and, for compare, {"compare"}."""
    model, action = str(body.get("model", "")), str(body.get("action", ""))
    try:
        v = int(body.get("v"))
    except (TypeError, ValueError):
        return {"note": "Which version?"}
    if not history.NAME.match(model) or not os.path.isdir(history._dir(model, v)):
        return {"note": "That version is gone."}
    if action in ("pin", "unpin"):
        history.pin(model, v, action == "pin")
        return {"note": f"v{v} pinned: it will not be deleted." if action == "pin" else f"v{v} unpinned."}
    if action == "compare":
        try:
            other = int(body.get("other"))
        except (TypeError, ValueError):
            return {"note": "Compare with which version?"}
        a, b = sorted((v, other))
        return {"compare": {"a": a, "b": b, **history.compare(model, a, b)}}
    if action == "open":
        ok, out = _job(PEEK.format(fc=FC, name=model, v=v))
        return {"note": f"v{v} of {model} is open in FreeCAD beside the current model, just to look at: saving it changes "
                        "nothing." if ok else f"Could not open v{v}: {out[-300:]}"}
    if action == "restore":
        if _alive():
            ok, out = _job(RESTORE.format(fc=FC, name=model, v=v))
            if not ok:
                return {"note": f"Could not restore v{v}: {out[-300:]}"}
            new = out.rsplit("restored as v", 1)[-1].split()[0] if "restored as v" in out else "?"
        elif _running():
            return {"note": "FreeCAD is open but not answering (busy, or a dialog is open). Try again in a moment."}
        else:
            new = history.restore(model, v)
        return {"note": f"Restored v{v} of {model}, model and script together; it is now v{new}. Nothing was lost: "
                        "the state before is kept as a version too. Hommie will know on her next turn."}
    return {"note": "Unknown action."}


def context(text):
    """After a restore: tell her, once, so she does not rebuild over it from what she remembers."""
    try:
        with open(history.EVENTS, encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip()]
        os.remove(history.EVENTS)
    except OSError:
        return None
    return "CAD HISTORY: " + " ".join(lines[-5:]) if lines else None


def setup(ctx):
    global _ctx
    _ctx = ctx
    _sync_keep()
    ctx.add_context(context, "cad history")
    ctx.persona("CAD VERSIONS: every save of a model in the freecad folder is kept as a version Ebins can open, compare or "
                "restore from the History window, so never make backup copies of models or scripts yourself. Send a "
                "model script with send.py --note \"<what it changes, a few words>\" so its version says what changed.")
