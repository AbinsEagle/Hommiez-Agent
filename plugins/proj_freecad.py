"""FreeCAD know-how: Hommie writes a FreeCAD Python script for what you describe and runs it in ONE open FreeCAD window,
so a model can be changed again and again without a new window each time (freecad/send.py + freecad/hommie_bridge.py).
Models land in ./freecad. FreeCAD is the Flatpak org.freecad.FreeCAD."""
import json, os, subprocess, time
from hommie.core import HERE

PRIORITY = 22
LAZY = True                                                  # off: Claude is not told about FreeCAD; on: it is, from its next turn
LABEL = "FreeCAD"
HELP = "Edits the FreeCAD model with you in one window: she builds from her script, and your own edits there are carried into it."
TRIGGERS = [r"\b(?:open|start|launch|run|use|fire up)\b.*\bfree ?cad\b|\bfree ?cad\b.*\b(?:model|part|script|sketch|design)\b|\b(?:make|build|create|design|model)\b.*\b(?:in|with|using) free ?cad\b"]
DEFAULTS = {"dir": os.path.join(HERE, "freecad")}

def _alive():
    try:
        with open(os.path.join(DEFAULTS["dir"], "live", "alive")) as f:
            return time.time() - float(f.read()) < 5
    except (OSError, ValueError):
        return False

def _flatpak_run():
    """A user install of FreeCAD (no admin rights needed to keep it up to date) wins over the system one."""
    try:
        user = subprocess.run(["flatpak", "info", "--user", "org.freecad.FreeCAD"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        user = False
    return ["flatpak", "run", "--user"] if user else ["flatpak", "run"]

def _open(ctx=None):
    """Quick action: open FreeCAD once, with the bridge that lets Hommie edit the model in this same window."""
    if _alive():
        return "FreeCAD is already open."
    subprocess.Popen(_flatpak_run() + ["org.freecad.FreeCAD", os.path.join(DEFAULTS["dir"], "hommie_bridge.py")],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return "Opening FreeCAD. Ask Hommie for a part once it's up."

JOURNAL = os.path.join(DEFAULTS["dir"], "live", "edits.jsonl")
SEEN = JOURNAL + ".seen"                                     # byte offset of the journal already told to her


def _hand_edits():
    """Ebins's edits in the FreeCAD window since the last turn (freecad/journal.py), merged: one line per value, first old to
    last new; things added and deleted again, or edited and then deleted, drop out."""
    try:
        with open(SEEN) as f:
            seen = int(f.read() or 0)
    except (OSError, ValueError):
        seen = 0
    try:
        size = os.path.getsize(JOURNAL)
        if size < seen:                                      # the journal was cleared: start from the top
            seen = 0
        if size == seen:
            return []
        with open(JOURNAL, encoding="utf-8") as f:
            f.seek(seen)
            recs = [json.loads(l) for l in f.read().splitlines() if l.strip()]
        with open(SEEN, "w") as f:
            f.write(str(size))
    except (OSError, ValueError):
        return []
    changed, added, deleted, order = {}, {}, {}, []
    for r in recs:
        o = (r["doc"], r["obj"])
        if r["what"] == "added":
            added[o] = r; deleted.pop(o, None)
        elif r["what"] == "deleted":
            if added.pop(o, None):
                changed = {k: v for k, v in changed.items() if k[:2] != o}
                continue
            deleted[o] = r
        else:
            k = (r["doc"], r["obj"], r["prop"])
            if k in changed:
                changed[k]["new"] = r["new"]
            else:
                changed[k] = dict(r); order.append(k)
    out = []
    for k in order:
        r = changed.get(k)
        if r and r["old"] != r["new"] and (r["doc"], r["obj"]) not in added and (r["doc"], r["obj"]) not in deleted:
            name = r["obj"] + (f" ({r['label']})" if r["label"] != r["obj"] else "")
            out.append(f"- {name}: {r['prop']} {r['old']} -> {r['new']}")
    out += [f"- added {r['obj']} ({r['type']})" for r in added.values()]
    out += [f"- deleted {r['obj']} ({r['type']})" for r in deleted.values()]
    return out


def context(text):
    edits = _hand_edits()
    if not edits:
        return None
    return ("FREECAD HAND EDITS: Ebins changed the model himself in the FreeCAD window since your last look:\n" + "\n".join(edits[:40])
            + ("\n(and more)" if len(edits) > 40 else "") +
            "\nThese are his design decisions. Before any other change to that model, put each of them into its model script "
            "(the variable, the feature, or remove what he deleted), so the next rebuild reproduces them; for objects he added, read "
            "their sizes and placement from the open document with a read-only script whose first line is '# noview'. Then tell "
            "him in one sentence which of his edits you carried into the script. If one cannot be expressed in the script, ask him; "
            "never rebuild over his edits.")


QUICK = [{"id": "open", "label": "FreeCAD", "action": _open, "status": lambda ctx: "on" if _alive() else "open"}]

def setup(ctx):
    cfg = ctx.cfg("freecad", DEFAULTS)
    d = cfg["dir"]
    os.makedirs(d, exist_ok=True)
    ctx.add_dir(d)
    ctx.allow(f"Bash(python3 {d}/send.py:*)")
    ctx.allow(f"Bash(python3 {d}/b3d.py:*)")
    ctx.add_context(context, "freecad hand edits")
    ctx.persona(
        "CAD WORK is shared with Ebins: the model lives in the one FreeCAD window, where he also edits it by hand. Keep one script "
        f"per model at {d}/<name>.py and change that same file for every edit (never a copy per change); every dimension a named "
        "variable at the top, units millimetres, every object given a clear Name so his edits can be traced to your code. Run it "
        f"with python3 {d}/send.py --note \"<what this changes, a few words>\" {d}/<name>.py (the note labels the version kept "
        "when the script saves). It starts FreeCAD only if it is not open and runs the script in that one window; "
        "never launch, kill or restart FreeCAD any other way. In the script `doc` is the open document and FreeCAD, App, Gui are "
        "ready; the script rebuilds the whole model (remove every object first), saves with doc.saveAs and shape.exportStep, and "
        "prints volume and bounding box. Because a rebuild replaces everything, his hand edits must be in the script first: when "
        "a turn starts with FREECAD HAND EDITS, carry them into the script before anything else. "
        "send.py answers within about 100 s: STILL RUNNING or BUSY (exit 4) means FreeCAD is frozen while it works, not dead: run "
        f"python3 {d}/send.py --wait <job> and never send the script again meanwhile. CRASHED means FreeCAD itself died on that "
        "script; the job is set aside and will not rerun: say so in one sentence, then simplify the step it was building. If the "
        "error says FreeCAD's Flatpak is broken, or that the link is not answering, tell the user once in one sentence and stop.\n"
        f"A side tool, not the shared model: python3 {d}/b3d.py <file>_b3d.py builds a build123d script in its own background "
        "process (result = shape or a dict of named shapes; --show <project dir> \"<title>\" puts it on the Canvas, --freecad opens "
        "it in the window). Use it for a quick concept, or to try a risky fillet or boolean in isolation before putting it in the "
        "FreeCAD script; ERROR, CRASHED and TOO SLOW name the line. Its output is a plain solid that Ebins cannot edit by feature, "
        "so the real model stays in FreeCAD.\n"
        "MODELLING RULES (they keep the geometry engine fast and stop crashes): build a casing as one solid and split it into base "
        "and lid with ONE cut near the end, not two parallel models; leave seam gaps and clearances under 0.5 mm out of the solid "
        "(they belong on the drawing as tolerances), since faces a fraction of a millimetre apart are what makes the engine stall "
        "or abort; make every cutting tool overshoot the faces it cuts by at least 1 mm, never end exactly on a face; never grow "
        "or offset a complex solid in a loop; keep a chain to about 30 features: build parts (bosses, ribs, sockets) separately and "
        "join them once; fillets and chamfers last, smallest first, and check them on simple edges before complex ones. If a "
        "build takes more than about a minute, the model needs simplifying, not more waiting. Then say in one or two sentences "
        "what changed, in millimetres.")
