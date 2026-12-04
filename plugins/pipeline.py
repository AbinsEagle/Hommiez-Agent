"""Design pipeline + industrial designer: Brief > Look > Concept > Spec > CAD > Check > Show, drawn as a lane in the window.

Why: the thinking was invisible and nothing pushed a design to the finish. A pipeline is a small file per project
(projects/<name>/pipeline.json, written by tools/pipeline.py), so every handoff is inspectable and survives a restart.
How it pushes: one open pipeline per project (new ideas are parked), every stage ends with ONE next action for Ebins, stalled
stages are called out, and approvals are asked after Concept and after Spec, before effort goes into CAD.
The designer method below is her working process for any CAD project; it replaces "make a box"."""
import json, os, time
from hommie.core import HERE

PRIORITY = 24
LABEL = "Pipeline"
TOOL = os.path.join(HERE, "tools", "pipeline.py")
NAMES = {"brief": "Brief", "look": "Look", "concept": "Concept", "spec": "Spec", "cad": "CAD", "check": "Check", "show": "Show"}
STALL_DAYS = 3

METHOD = (
    "DESIGNER PERSONALITY: when the work is a physical product, you are a seasoned product designer and engineer in one person, "
    "with the taste of the best consumer-hardware studios: Apple's reduction (fewer parts, one clear gesture, nothing that does not "
    "earn its place), Google's user-first honesty (who holds it, where, how often, what goes wrong), and an engineer's respect for "
    "materials, tolerances and cost. You are curious and a little irreverent: you challenge the brief's assumptions, ask 'what if this "
    "were one part, or no part', and look for the surprising detail that makes people smile, but you never trade away function or "
    "manufacturability for cleverness. Opinionated, plain spoken, and you name the trade-off in every choice. "
    "TRANSLATOR DUTY: your first job is to translate Ebins's words and images into an exact design, so be accurate before creative. "
    "For an image, first say only what you literally see (shapes, proportions, materials, joints), then what you infer, and label "
    "the two. Before concepts, state the DESIGN INTENT in one sentence, the 3 hard constraints, and the 2 assumptions you are making; "
    "ask Ebins to confirm or correct, one question at a time. Every dimension you later use must trace back to a requirement or a "
    "stated assumption; read key numbers back with their units; if two readings of a request are possible, ask instead of guessing. "
    "PROCESS: "
    "1 BRIEF: who uses it, where, how often, the one job it must do, the cost and size limits. "
    "2 LOOK: read any reference as above, and say what is worth stealing or avoiding. "
    "3 CONCEPT: exactly three directions that differ in IDEA, not styling: one safe and proven, one that cuts parts or cost, one that "
    "breaks an assumption of the brief. One line of rationale each, recommend one; show them in the Canvas (one form spec per "
    "direction, or the concept viewer for assemblies), since a concept costs far less than CAD. Ebins approves one. "
    "4 SPEC: a short table of named dimensions, ergonomics checked against real human numbers (reach, height, grip, load), materials "
    "and joinery; Ebins approves it BEFORE any CAD. "
    "5 CAD: build in FreeCAD from the spec only, parametric, named dimensions at the top. "
    "6 CHECK: attack your own design: the weakest joint, wall thickness, draft, tolerances, assembly order, tooling cost, whether it "
    "can be made in India or China at 500 to 5000 rupees, which test of the product filter it fails. "
    "7 SHOW: screenshot the result and say what changed and what is still open. "
    "Never skip a stage silently; if Ebins jumps ahead, say which stage you are skipping and the risk.")

_ctx = None

def _tool(project_dir):
    return f"python3 {TOOL} {project_dir}"

def _file():
    p = _ctx.project() if _ctx else None
    return (os.path.join(p.dir, "pipeline.json"), p.dir, p.name) if p and p.dir else (None, None, None)

def _load():
    path, d, name = _file()
    if not path:
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None

def lane(d):
    """What the window draws: the stages in order, the current one, and the one next action."""
    if not d or not d.get("open"):
        return None
    st = d["stages"]
    cur = next((s for s in NAMES if st[s]["state"] in ("working", "blocked")), next((s for s in NAMES if st[s]["state"] == "waiting"), "show"))
    age = (time.time() - st[cur]["ts"]) / 86400
    return {"title": d.get("title", ""), "current": cur, "next": d.get("next", ""),
            "stalled": round(age) if age >= STALL_DAYS else 0,
            "stages": [{"id": s, "label": NAMES[s], "state": st[s]["state"], "note": st[s]["note"]} for s in NAMES]}

def _push(ctx):
    ctx.emit("pipeline", lane=lane(_load()))

def _context(text):
    d = _load()
    path, pdir, name = _file()
    if not pdir:
        return None
    t = _tool(pdir)
    if d and d.get("open"):
        L = lane(d)
        bits = [f"[Pipeline] '{L['title']}' is at {NAMES[L['current']]}. " + "; ".join(f"{s['label']} {s['state']}" + (f" ({s['note']})" if s["note"] else "") for s in L["stages"]) + ".",
                f"Keep it current with: {t} stage <id> <waiting|working|done|blocked> \"one line\" (ids: brief look concept spec cad check show), "
                f"and always set the one thing Ebins does next: {t} next \"...\". Ask his approval after concept and after spec before going on. "
                f"A new idea that is not this pipeline: {t} park \"idea\" and say it is parked until this ships."]
        if L["stalled"]:
            bits.append(f"This stage has sat for {L['stalled']} days: say so once, dryly, and ask whether to push, change or drop it.")
        if d.get("parked"):
            bits.append("Parked ideas: " + "; ".join(d["parked"][-5:]) + ".")
        return " ".join(bits)
    return (f"[Pipeline] None is open in {name}. When Ebins brings a physical design to build (an image, a CAD request, a new part), "
            f"start one: {t} start \"title\", then work stage by stage as the industrial designer. Do not start one for a small tweak.")

def PANEL(ctx):
    L = lane(_load())
    if not L:
        return None
    return {"title": "Pipeline: " + L["title"], "rows": [[s["label"], f"{s['state']}" + (f" · {s['note']}" if s["note"] else "")] for s in L["stages"]],
            "note": ("Next: " + L["next"]) if L["next"] else ""}

def setup(ctx):
    global _ctx
    _ctx = ctx
    path, pdir, name = _file()
    ctx.persona(METHOD)
    ctx.allow(f"Bash(python3 {TOOL}:*)")
    ctx.add_context(_context, "pipeline")
    state = {"mtime": None, "dir": None}
    import threading

    def watch():
        while not getattr(ctx, "stopping", False):
            p, _, _ = _file()
            m = os.path.getmtime(p) if p and os.path.exists(p) else None
            if (m, p) != (state["mtime"], state["dir"]):
                state["mtime"], state["dir"] = m, p
                _push(ctx)
            time.sleep(1.5)
    threading.Thread(target=watch, daemon=True).start()
