"""Form design: what Ebins says and draws becomes an exact product form. The form is a JSON spec (three orthographic curves:
side profile, top plan, front section) in projects/<name>/specs/, checked by a validator, rendered to four views and shown in
the Canvas, where Ebins can also draw the curves himself in the sketch panel.

Why: hand-written three.js drifted (one page reached 22 versions) and could not be checked. A spec is numbers the agent can
read, edit, validate and render; what can be drawn is drawn, and the agent only translates intent into numbers.
The full method is the hommiez-design skill (.claude/skills/hommiez-design/SKILL.md). Hommie's brain runs with skills switched
off, so this plugin points her at the skill, allows exactly its scripts, and tells her each turn which curves Ebins drew."""
import json, os, re, time
from hommie.core import HERE

PRIORITY = 25
LABEL = "Form design"
HELP = ("Turns what you say and draw into an exact product form: a spec with numbers, checked and shown in the Canvas, "
        "where you can draw the side, top and front outlines yourself. Hommie keeps what you draw.")
SKILL = os.path.join(HERE, ".claude", "skills", "hommiez-design")
SCRIPTS = os.path.join(SKILL, "scripts")
RECENT = 20 * 60                                   # a spec changed this recently (Ebins drew) is mentioned even without form words

GUIDE = (
    "FORM DESIGN: the form of a product (its size, proportions, edges, chamfers, undercuts, and where a button, grille or slot "
    "sits) is a JSON form spec, never hand-written three.js. Before your first form change in a conversation, Read {skill}/SKILL.md "
    "and follow its workflow: restate the request as numbers, start from the closest recipe, make the smallest edit, run "
    "node {scripts}/validate.js <spec> and fix what it reports, run node {scripts}/render.js <spec> and Read the four PNGs, show the "
    ".json with show.py, and reply in one to three sentences with the numbers. Specs live in <project dir>/specs/. "
    "Ebins can draw the side, top and front outlines in the Canvas sketch panel; what he draws is saved into the spec file and "
    "listed in that body's \"locked\". Read the spec file again before every change. Treat a locked curve as his drawing: change it "
    "only when this request is about it, that is it names the curve or a feature on it (\"the top chamfer\", \"the side profile\", "
    "\"the undercut\") or an overall size that curve sets (side: height and depth; plan: width and depth; front: width and height). "
    "Then move only the points that need it, keep his chamfers and undercuts as drawn, use node {scripts}/curve.js <spec> "
    "<side|plan|front> <operation> ... --asked \"<his words>\", and say in the reply that you changed his drawing and how. A request "
    "about anything else (a part, a material, another curve) never changes it; if you cannot tell, ask. "
    "node {scripts}/curve.js <spec> show lists a body's curves, chamfers and undercuts in numbers; use it to find what to change. "
    "Run each of these scripts, and show.py, as one plain command exactly in the form above, with the spec's absolute path written "
    "out: no shell variables, no cd, no && or | chains, no 2>&1. Any other form is blocked.")

FORM_WORDS = re.compile(
    r"\b(shape|form|profile|outline|silhouette|side|top|plan|front|back|chamfer\w*|undercut\w*|curve\w*|edge\w*|corner\w*|radius|round\w*|"
    r"soft\w*|crisp\w*|steep\w*|tall\w*|wide\w*|wider|narrow\w*|thin\w*|thick\w*|slim\w*|deep\w*|shallow\w*|lean\w*|float\w*|grille|button|"
    r"slot|spec|pebble|wedge|dome|tower|slab|sketch\w*|drew|drawn|draw\w*|bigger|smaller|height|width|depth|mm)\b", re.I)

_ctx = None


def _specs():
    """[(relative path, mtime, [(body id, shape, locked)])] for the open project's specs, newest first."""
    try:
        pr = _ctx.project()
        root = pr.dir if pr and pr.dir else ""
    except Exception:
        root = ""
    d = os.path.join(root, "specs") if root else ""
    if not d or not os.path.isdir(d):
        return root, []
    out = []
    for name in os.listdir(d):
        f = os.path.join(d, name)
        if not name.endswith(".json") or not os.path.isfile(f):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                spec = json.load(fh)
            bodies = spec.get("bodies") or ([spec["body"]] if isinstance(spec.get("body"), dict) else [])
            info = [(b.get("id") or f"body {i + 1}", b.get("shape", "?"), [c for c in (b.get("locked") or []) if c in ("side", "plan", "front")])
                    for i, b in enumerate(bodies) if isinstance(b, dict)]
        except (OSError, ValueError, AttributeError):
            continue
        out.append((os.path.relpath(f, root), os.path.getmtime(f), info))
    return root, sorted(out, key=lambda x: -x[1])[:8]


def _ago(t):
    s = time.time() - t
    return "just now" if s < 90 else f"{int(s // 60)} min ago" if s < 3600 else f"{int(s // 3600)} h ago" if s < 86400 else f"{int(s // 86400)} days ago"


def context(text):
    """Each turn about form, or right after Ebins drew: which specs exist and which curves are his."""
    root, specs = _specs()
    if not specs:
        return None
    fresh = time.time() - specs[0][1] < RECENT
    if not (FORM_WORDS.search(text or "") or fresh):
        return None
    lines = [f"FORM SPECS in {root} (newest first):"]
    for rel, mt, info in specs:
        bodies = "; ".join(f"{bid} {shape}" + (f", drawn by Ebins (locked): {', '.join(lk)}" if lk else "") for bid, shape, lk in info)
        lines.append(f"- {rel} (changed {_ago(mt)}): {bodies}")
    if any(lk for _, _, info in specs for _, _, lk in info):
        lines.append("Locked curves are Ebins's drawing: keep them unless this request names that curve, a feature on it or an overall size it sets; then use curve.js with --asked.")
    return "\n".join(lines)


def setup(ctx):
    global _ctx
    _ctx = ctx
    ctx.persona(GUIDE.replace("{skill}", SKILL).replace("{scripts}", SCRIPTS))
    for s in ("validate.js", "render.js", "curve.js"):
        ctx.allow(f"Bash(node {os.path.join(SCRIPTS, s)}:*)")
        ctx.allow(f"Bash(node .claude/skills/hommiez-design/scripts/{s}:*)")
    ctx.add_context(context, "form specs")
