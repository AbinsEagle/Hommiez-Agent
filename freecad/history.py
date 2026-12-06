"""Version history for the CAD models in ./freecad: every save of <name>.FCStd keeps a version you can open or restore.

    history/<name>/v0012/model.FCStd   the model file as it was saved
                         script.py     Hommie's build script for it (<name>.py) at that moment, if there is one
                         thumb.png     FreeCAD's own thumbnail from inside the file
                         meta.json     {"v", "t", "who": "You" | "Hommie", "note", "pinned"}

Who writes versions: journal.py inside FreeCAD, when a changed model in ./freecad is saved (by Ebins, or by one of Hommie's
scripts); plugins/cad_history.py when a version is restored. The newest KEEP versions of each model are kept, plus every
pinned one; older ones are deleted. Restoring never deletes: the current state is kept as a version first, and the restored
one comes back as the newest version, model file AND script together, so her next rebuild cannot undo it.

Standard library only: it is imported inside FreeCAD's Flatpak Python as well as by Hommie."""
import hashlib, json, os, re, shutil, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "history")
LIVE = os.path.join(HERE, "live")
PEEK = os.path.join(LIVE, "peek")                 # old versions opened just to look at: never versioned, never journaled
EVENTS = os.path.join(LIVE, "history_events.txt")  # what Hommie must be told (a restore), read and cleared by the plugin
NAME = re.compile(r"^[\w.-]{1,80}$")
KEEP = 10


def keep():
    try:
        with open(os.path.join(ROOT, "config.json")) as f:
            return max(1, int(json.load(f).get("keep", KEEP)))
    except (OSError, ValueError, TypeError):
        return KEEP


def set_keep(n):
    os.makedirs(ROOT, exist_ok=True)
    with open(os.path.join(ROOT, "config.json"), "w") as f:
        json.dump({"keep": int(n)}, f)


def tracked(path):
    """The model name if `path` is a model file this history covers (directly in ./freecad), else None."""
    path = os.path.realpath(path or "")
    name, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() != ".fcstd" or os.path.dirname(path) != os.path.realpath(HERE) or not NAME.match(name):
        return None
    return name


def _dir(name, v=None):
    if not NAME.match(name or ""):
        raise ValueError("bad model name")
    d = os.path.join(ROOT, name)
    return d if v is None else os.path.join(d, "v%04d" % int(v))


def _meta(d):
    try:
        with open(os.path.join(d, "meta.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_meta(d, m):
    tmp = os.path.join(d, "meta.json.tmp")
    with open(tmp, "w") as f:
        json.dump(m, f)
    os.replace(tmp, os.path.join(d, "meta.json"))


def versions(name):
    """All versions of a model, newest first."""
    try:
        subs = os.listdir(_dir(name))
    except OSError:
        return []
    out = []
    for s in subs:
        if re.match(r"^v\d{4}$", s):
            m = _meta(os.path.join(_dir(name), s))
            if m:
                out.append(m)
    return sorted(out, key=lambda m: m["v"], reverse=True)


def models():
    """[{"name", "count", "last"}] for every model with versions, most recently changed first."""
    out = []
    try:
        names = os.listdir(ROOT)
    except OSError:
        return []
    for n in names:
        if NAME.match(n) and os.path.isdir(os.path.join(ROOT, n)):
            vs = versions(n)
            if vs:
                out.append({"name": n, "count": len(vs), "last": vs[0]["t"]})
    return sorted(out, key=lambda m: m["last"], reverse=True)


def _hash(path):
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def snapshot(name, model_path, who, note="", script=None, thumb=None):
    """Keep model_path (a .FCStd) as the next version of `name`, with the script and thumbnail. Returns the version number."""
    vs = versions(name)
    v = (vs[0]["v"] + 1) if vs else 1
    d = _dir(name, v)
    os.makedirs(d, exist_ok=True)
    shutil.copy2(model_path, os.path.join(d, "model.FCStd"))
    script = script if script is not None else os.path.join(HERE, name + ".py")
    has_script = os.path.isfile(script)
    if has_script:
        shutil.copy2(script, os.path.join(d, "script.py"))
    got = False
    try:
        with zipfile.ZipFile(model_path) as z:
            data = z.read("thumbnails/Thumbnail.png")
        with open(os.path.join(d, "thumb.png"), "wb") as f:
            f.write(data)
        got = True
    except (OSError, KeyError, zipfile.BadZipFile):
        pass
    if not got and thumb and os.path.isfile(thumb):
        shutil.copy2(thumb, os.path.join(d, "thumb.png"))
    _save_meta(d, {"v": v, "t": time.time(), "who": who, "note": (note or "").strip()[:200], "pinned": False,
                   "size": os.path.getsize(model_path), "script": has_script})
    prune(name)
    return v


def prune(name, n=None):
    """Delete the oldest unpinned versions beyond the newest n (pinned versions are never deleted)."""
    n = n or keep()
    loose = [m for m in versions(name) if not m.get("pinned")]
    for m in loose[n:]:
        shutil.rmtree(_dir(name, m["v"]), ignore_errors=True)


def pin(name, v, on=True):
    d = _dir(name, v)
    m = _meta(d)
    if not m:
        raise ValueError(f"{name} has no version {v}")
    m["pinned"] = bool(on)
    _save_meta(d, m)
    if not on:
        prune(name)


def note(name, v, text):
    d = _dir(name, v)
    m = _meta(d)
    if not m:
        raise ValueError(f"{name} has no version {v}")
    m["note"] = str(text or "").strip()[:200]
    _save_meta(d, m)


def current_differs(name):
    """True if the model file or script in ./freecad is not the same as the newest version (so restoring would lose it)."""
    model = os.path.join(HERE, name + ".FCStd")
    script = os.path.join(HERE, name + ".py")
    vs = versions(name)
    if not vs:
        return os.path.isfile(model)
    d = _dir(name, vs[0]["v"])
    if os.path.isfile(model) and _hash(model) != _hash(os.path.join(d, "model.FCStd")):
        return True
    if os.path.isfile(script) and _hash(script) != _hash(os.path.join(d, "script.py")):
        return True
    return False


def restore(name, v):
    """Make version v current: model file and script back in ./freecad, kept as the newest version. The state it replaces
    is kept as a version first. Pending hand edits from before are dropped (they belong to the state being replaced).
    The caller closes the document in FreeCAD first and reopens it after."""
    src = _dir(name, v)
    m = _meta(src)
    if not m:
        raise ValueError(f"{name} has no version {v}")
    model = os.path.join(HERE, name + ".FCStd")
    script = os.path.join(HERE, name + ".py")
    if current_differs(name):
        snapshot(name, model, "You", f"kept automatically before restoring v{v}")
    shutil.copy2(os.path.join(src, "model.FCStd"), model + ".tmp")
    os.replace(model + ".tmp", model)
    if os.path.isfile(os.path.join(src, "script.py")):
        shutil.copy2(os.path.join(src, "script.py"), script + ".tmp")
        os.replace(script + ".tmp", script)
    new = snapshot(name, model, "You", f"restored v{v}" + (f" ({m['note']})" if m.get("note") else ""))
    try:                                         # hand edits not yet told to Hommie belonged to the replaced state
        journal = os.path.join(LIVE, "edits.jsonl")
        with open(journal + ".seen", "w") as f:
            f.write(str(os.path.getsize(journal)))
    except OSError:
        pass
    when = time.strftime("%d %b %H:%M", time.localtime(m["t"]))
    os.makedirs(LIVE, exist_ok=True)
    with open(EVENTS, "a", encoding="utf-8") as f:
        f.write(f"Ebins restored {name} to v{v} (saved {when} by {m['who']}" + (f": {m['note']}" if m.get("note") else "")
                + f"); it is now v{new}. " + (f"Its script {script} is back to that version too, so re-read it before any change "
                "and do not redo edits made after it unless he asks." if m.get("script") else
                "That version had no script, so the script was left as it is: tell him before you rebuild, since a rebuild "
                "from the current script would replace the restored model.") + "\n")
    return new


def peek(name, v):
    """A copy of version v to open beside the current model, just to look at."""
    src = os.path.join(_dir(name, v), "model.FCStd")
    if not os.path.isfile(src):
        raise ValueError(f"{name} has no version {v}")
    os.makedirs(PEEK, exist_ok=True)
    for f in os.listdir(PEEK):                   # old peeks are only copies
        p = os.path.join(PEEK, f)
        if time.time() - os.path.getmtime(p) > 86400:
            try:
                os.remove(p)
            except OSError:
                pass
    dst = os.path.join(PEEK, f"{name}_v{int(v)}.FCStd")
    shutil.copy2(src, dst)
    return dst


def has_picture(name, v):
    """A real thumbnail, not FreeCAD's blank one (a plain grey square is under about a kilobyte)."""
    try:
        return os.path.getsize(os.path.join(_dir(name, v), "thumb.png")) > 1200
    except OSError:
        return False


def is_peek(path):
    return os.path.realpath(os.path.dirname(path or "")) == os.path.realpath(PEEK)


VAR = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^#\n]+?)\s*(?:#.*)?$")
OBJ = re.compile(rb'<Object type="([^"]+)" name="([^"]+)"')


def _vars(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = VAR.match(line)
                if m and len(m.group(2)) <= 60:                  # dimensions and settings, not long tables
                    out.setdefault(m.group(1), m.group(2))
    except OSError:
        pass
    return out


def _objects(path):
    try:
        with zipfile.ZipFile(path) as z:
            return {n.decode(): t.decode() for t, n in OBJ.findall(z.read("Document.xml"))}
    except (OSError, KeyError, zipfile.BadZipFile):
        return {}


def compare(name, a, b):
    """What changed from version a to version b: script values that differ, objects added and removed."""
    da, db = _dir(name, a), _dir(name, b)
    va, vb = _vars(os.path.join(da, "script.py")), _vars(os.path.join(db, "script.py"))
    vals = [[k, va.get(k), vb.get(k)] for k in list(va) + [k for k in vb if k not in va] if va.get(k) != vb.get(k)]
    oa, ob = _objects(os.path.join(da, "model.FCStd")), _objects(os.path.join(db, "model.FCStd"))
    return {"values": vals[:60], "added": sorted(set(ob) - set(oa))[:60], "removed": sorted(set(oa) - set(ob))[:60],
            "same": not vals and set(oa) == set(ob)}
