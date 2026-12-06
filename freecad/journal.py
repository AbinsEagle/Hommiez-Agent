"""The change journal: what Ebins edits by hand in the FreeCAD window, so Hommie can fold it into her model script.

Loaded by hommie_bridge.py inside FreeCAD. A document observer writes one JSON line per hand edit to live/edits.jsonl:
  {"t", "doc", "obj", "label", "type", "what": "changed" | "added" | "deleted", "prop", "old", "new"}
Hommie's own jobs (the bridge sets journal.in_job), recomputes and file loading are not hand edits and are not written.
Only properties a person sets are kept: numbers and lengths, placements, sketch dimensions, spreadsheet cells, links, text.
plugins/proj_freecad.py reads the new lines each turn, merges repeated edits of one value, and tells her.

It also keeps the version history (history.py): when a model in ./freecad that changed is saved, by Ebins or by one of her
scripts, that save becomes a version, noted with his edits or with the note her job was sent with (send.py --note).
Old versions opened just to look at (live/peek) are neither journaled nor versioned."""
import json, os, time

import FreeCAD
import history

LIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live")
PATH = os.path.join(LIVE, "edits.jsonl")
SKIP = {"Shape", "Visibility", "Label2", "ExpressionEngine", "Proxy", "Content", "Document", "InList", "OutList",
        "AddSubShape", "SuppressedShape", "BaseFeature", "_Body", "Tip", "Group", "Origin", "ViewObject", "MapMode",
        "AttachmentSupport", "Support", "AttacherType", "AttacherEngine", "Geometry", "ExternalGeo", "FullyConstrained",
        "cpu", "Refine", "Label"}
DIM = {"Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle"}
in_job = False                                  # set by the bridge while one of Hommie's scripts runs
job_note = ""                                   # what her running job changes (send.py --note), for the version it saves


def _num(x):
    return round(float(x), 3)


def value(obj, prop):
    """A small, comparable summary of a property, or None for ones a person does not set directly."""
    if prop in SKIP or prop.startswith("_"):
        return None
    try:
        if obj.TypeId == "Spreadsheet::Sheet" and not hasattr(obj, prop):
            v = obj.get(prop)
            return v if isinstance(v, (int, float, str)) else str(v)
        v = obj.getPropertyByName(prop)
    except Exception:
        return None
    if prop == "Constraints" and isinstance(v, list):                 # a sketch: its dimensions, by name or number
        return {(c.Name or f"#{i + 1}"): _num(c.Value if c.Type != "Angle" else c.Value * 57.29577951308232)
                for i, c in enumerate(v) if c.Type in DIM}
    if isinstance(v, FreeCAD.Placement):
        p, r = v.Base, v.Rotation
        ax = r.Axis
        return f"at ({_num(p.x)}, {_num(p.y)}, {_num(p.z)})" + (f", turned {_num(r.Angle * 57.29577951308232)} deg about "
                                                               f"({_num(ax.x)}, {_num(ax.y)}, {_num(ax.z)})" if abs(r.Angle) > 1e-6 else "")
    if hasattr(v, "UserString"):                                      # a Quantity: '12 mm', '30 deg'
        return v.UserString
    if isinstance(v, bool) or isinstance(v, (int, str)):
        return v
    if isinstance(v, float):
        return _num(v)
    if hasattr(v, "Name") and hasattr(v, "TypeId"):                   # a link to another object
        return v.Name
    if isinstance(v, (list, tuple)) and len(v) <= 40 and all(isinstance(x, (int, float, str)) for x in v):
        return list(v)
    return None


def _quiet(doc):
    return (in_job or getattr(doc, "Restoring", False) or getattr(doc, "Recomputing", False) or Observer.busy
            or history.is_peek(getattr(doc, "FileName", "")))


def _write(rec):
    Observer.edits.setdefault(rec["doc"], []).append(_short(rec))
    try:
        os.makedirs(LIVE, exist_ok=True)
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), **rec}) + "\n")
    except OSError:
        pass


def _picture_later(doc_name, name, v):
    """The thumbnail FreeCAD puts in the file is often blank when a script saves (the view has not caught up yet), so take
    our own picture of the 3D view a moment later, once her job has finished and fitted the view. No window: keep FreeCAD's."""
    if not getattr(FreeCAD, "GuiUp", False):
        return
    try:
        import FreeCADGui
        from PySide import QtCore
    except ImportError:
        return

    def shoot():
        try:
            g = FreeCADGui.getDocument(doc_name)
            view = g.ActiveView if g else None
            if view is not None and hasattr(view, "saveImage"):
                view.saveImage(os.path.join(history._dir(name, v), "thumb.png"), 480, 360, "Current")
        except Exception:
            pass

    QtCore.QTimer.singleShot(1500, shoot)


def _short(rec):
    """One hand edit in a few words, for the note on the version his next save makes."""
    if rec["what"] != "changed":
        return f"{rec['what']} {rec['label']}"
    return f"{rec['label']} {rec['prop']} {rec['old']} → {rec['new']}"


def _note(items):
    seen = []
    for i in items:
        if i not in seen:
            seen.append(i)
    if not seen:
        return "saved"
    return "; ".join(seen[:2]) + (f" (+{len(seen) - 2} more)" if len(seen) > 2 else "")


class Observer:
    busy = False                                                      # recomputing or loading (when the document cannot say)
    edits = {}                                                        # doc name -> his hand edits since its last version
    dirty = set()                                                     # docs changed (by anyone) since they were last saved

    def __init__(self):
        self.before = {}

    def slotBeforeRecomputeDocument(self, doc):
        Observer.busy = True

    def slotRecomputedDocument(self, doc):
        Observer.busy = False

    def slotStartRestoreDocument(self, doc):
        Observer.busy = True

    def slotFinishRestoreDocument(self, doc):
        Observer.busy = False
        Observer.dirty.discard(doc.Name)

    def _touch(self, doc):
        if not (Observer.busy or getattr(doc, "Restoring", False) or getattr(doc, "Recomputing", False)):
            Observer.dirty.add(doc.Name)

    def slotFinishSaveDocument(self, doc, path):
        """A save: if the model is one of ./freecad's and something changed, keep it as a version (history.py)."""
        try:
            name = history.tracked(path)
            if not name or (doc.Name not in Observer.dirty and history.versions(name)):
                return
            Observer.dirty.discard(doc.Name)
            if in_job:
                who, note = "Hommie", job_note or "rebuilt"
            else:
                who, note = "You", _note(Observer.edits.get(doc.Name, []))
            Observer.edits.pop(doc.Name, None)
            v = history.snapshot(name, path, who, note)
            _picture_later(doc.Name, name, v)
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"Hommie history: could not keep a version: {e}\n")

    def slotBeforeChangeObject(self, obj, prop):
        try:
            if not _quiet(obj.Document):
                self.before[(obj.Document.Name, obj.Name, prop)] = value(obj, prop)
        except Exception:
            pass

    def slotChangedObject(self, obj, prop):
        try:
            doc = obj.Document
            if prop not in ("Visibility", "Label2") and not history.is_peek(doc.FileName):
                self._touch(doc)
            key = (doc.Name, obj.Name, prop)
            old = self.before.pop(key, None)
            if _quiet(doc):
                return
            new = value(obj, prop)
            if new is None or new == old:
                return
            if isinstance(old, dict) and isinstance(new, dict):       # sketch dimensions: only the ones that changed
                ch = {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v}
                ch.update({k: [v, None] for k, v in old.items() if k not in new})
                if not ch:
                    return
                for k, (a, b) in ch.items():
                    _write({"doc": doc.Name, "obj": obj.Name, "label": obj.Label, "type": obj.TypeId, "what": "changed",
                            "prop": f"constraint {k}", "old": a, "new": b})
                return
            _write({"doc": doc.Name, "obj": obj.Name, "label": obj.Label, "type": obj.TypeId, "what": "changed",
                    "prop": prop, "old": old, "new": new})
        except Exception:
            pass

    def slotCreatedObject(self, obj):
        try:
            self._touch(obj.Document)
            if not _quiet(obj.Document):
                _write({"doc": obj.Document.Name, "obj": obj.Name, "label": obj.Label, "type": obj.TypeId, "what": "added"})
        except Exception:
            pass

    def slotDeletedObject(self, obj):
        try:
            self._touch(obj.Document)
            if not _quiet(obj.Document):
                _write({"doc": obj.Document.Name, "obj": obj.Name, "label": obj.Label, "type": obj.TypeId, "what": "deleted"})
        except Exception:
            pass


def start():
    obs = Observer()
    FreeCAD.addDocumentObserver(obs)
    return obs
