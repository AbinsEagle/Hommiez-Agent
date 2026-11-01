# noview
# Prints what the sketch layer needs to know about the open model, as one JSON line after the marker HOMMIE_STATE:
# every object with its bounding box in mm and in pixels of the 3D view, what is selected, the camera direction and where the
# 3D view sits on the screen (best effort). Read-only; it does not change the model or the view.
import json
out = {"file": doc.FileName, "label": doc.Label, "objects": [], "selected": [], "view": None}
try:
    view = Gui.ActiveDocument.ActiveView
except Exception:
    view = None
if view is not None:
    try:
        size = view.getSize()
        out["view"] = {"size": [size[0], size[1]], "direction": [round(v, 3) for v in view.getViewDirection()]}
        from PySide import QtCore
        mw = Gui.getMainWindow()
        w = mw.centralWidget().activeSubWindow().widget() if hasattr(mw.centralWidget(), "activeSubWindow") else None
        if w is not None:
            p = w.mapToGlobal(QtCore.QPoint(0, 0))
            out["view"]["origin_on_screen"] = [p.x(), p.y()]
    except Exception as e:
        out["view_error"] = str(e)
for o in doc.Objects:
    sh = getattr(o, "Shape", None)
    if sh is None or sh.isNull():
        continue
    bb = sh.BoundBox
    item = {"name": o.Name, "label": o.Label, "type": o.TypeId, "visible": bool(getattr(o, "Visibility", True)),
            "bbox_mm": [round(v, 1) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)]}
    try:
        item["volume_mm3"] = round(sh.Volume)
    except Exception:
        pass
    for prop in ("Length", "Width", "Height", "Radius", "Radius1", "Radius2"):
        if hasattr(o, prop):
            try:
                item[prop] = float(getattr(o, prop).Value if hasattr(getattr(o, prop), "Value") else getattr(o, prop))
            except Exception:
                pass
    if view is not None:
        try:
            pts = [view.getPointOnViewport(FreeCAD.Vector(x, y, z)) for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax) for z in (bb.ZMin, bb.ZMax)]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            item["view_px"] = [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))]
        except Exception:
            pass
    out["objects"].append(item)
try:
    out["selected"] = [s.Name for s in Gui.Selection.getSelection()]
except Exception:
    pass
print("HOMMIE_STATE " + json.dumps(out))
