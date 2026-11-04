#!/usr/bin/python3
"""Sketch layer for Hommie: freezes the screenshot it is given, shows it full screen on the monitor under the mouse, and lets
you mark it up with basic shapes (numbered pins with a note, arrows, rectangles, circles, lines, splines, free drawing, text), type
a message and press Submit. Run by plugins/sketch.py with the SYSTEM python3 (it needs gi/GTK3) and GDK_BACKEND=x11.

  sketch.py <desktop.png> <out_dir>
On Submit it writes out_dir/annotated.png (the screenshot with your marks), out_dir/clean.png (without) and out_dir/annotated.json
(message + every shape in the pixels of those images) and exits 0. Cancel / Esc exits 2.

Drawing is on a frozen picture, so what you see is exactly what the model sees. Ctrl+Z undoes, Enter in the message box submits.
Spline: click to place points, a smooth curve runs through them; double-click or Enter finishes it, Esc drops it."""
import json, math, os, sys
import gi, cairo
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

INK = (1.0, 0.22, 0.45)             # rose: reads on dark and light apps and is not the guide's amber
MAXSIDE = 1600                      # the exported pictures are at most this wide
TOOLS = [("pin", "① Pin"), ("arrow", "↗ Arrow"), ("rect", "▭ Box"), ("ellipse", "◯ Circle"), ("line", "╱ Line"),
         ("spline", "〰 Spline"), ("free", "✎ Draw"), ("text", "T Text")]
CSS = b"""
.bar { background: rgba(24,24,30,0.88); border-radius: 14px; padding: 6px; }
.bar button { color: #eee; background: transparent; border: none; border-radius: 9px; padding: 6px 10px; box-shadow: none; }
.bar button:checked { background: #ff3873; color: white; }
.bar button:hover { background: rgba(255,255,255,0.14); }
.bar button.go { background: #ff3873; color: white; font-weight: bold; }
.bar entry { background: #fff; color: #111; border-radius: 9px; padding: 6px 10px; min-height: 20px; }
.note entry { background: #fff; color: #111; border: 2px solid #ff3873; border-radius: 8px; }
"""

class Sketch(Gtk.Window):
    def __init__(self, shot, out):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.out = out
        disp = Gdk.Display.get_default()
        _, px, py = disp.get_default_seat().get_pointer().get_position()
        mon = disp.get_monitor_at_point(px, py)
        geo = mon.get_geometry()
        rects = [disp.get_monitor(i).get_geometry() for i in range(disp.get_n_monitors())]
        gx, gy = min(r.x for r in rects), min(r.y for r in rects)
        vw = max(r.x + r.width for r in rects) - gx
        full = cairo.ImageSurface.create_from_png(shot)
        k = full.get_width() / vw                                   # screenshot pixels per logical pixel
        cx, cy, cw, ch = int((geo.x - gx) * k), int((geo.y - gy) * k), int(geo.width * k), int(geo.height * k)
        self.bg = cairo.ImageSurface(cairo.FORMAT_ARGB32, cw, ch)
        c = cairo.Context(self.bg)
        c.set_source_surface(full, -cx, -cy)
        c.paint()
        self.iw, self.ih = cw, ch                                   # annotation space = pixels of the cropped screenshot
        self.ww, self.wh = geo.width, geo.height
        self.s = self.ww / cw                                       # window pixels per image pixel
        self.tool, self.shapes, self.cur, self.editing = "pin", [], None, None
        self.spl, self.hover = None, None                           # the spline being placed, and where the pointer is

        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.move(geo.x, geo.y)
        self.set_default_size(self.ww, self.wh)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.area = Gtk.DrawingArea()
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_press)
        self.area.connect("motion-notify-event", self.on_motion)
        self.area.connect("button-release-event", self.on_release)
        self.area.connect("realize", lambda w: w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), "crosshair")))
        ov = Gtk.Overlay()
        ov.add(self.area)
        self.add(ov)

        top = Gtk.Box(spacing=2)
        top.get_style_context().add_class("bar")
        top.set_halign(Gtk.Align.CENTER); top.set_valign(Gtk.Align.START); top.set_margin_top(14)
        group = None
        for name, label in TOOLS:
            b = Gtk.RadioButton.new_with_label_from_widget(group, label)
            group = group or b
            b.set_mode(False)
            b.connect("toggled", lambda w, n=name: w.get_active() and self.set_tool(n))
            top.pack_start(b, False, False, 0)
        for label, fn in (("↶ Undo", self.undo), ("✕ Clear", self.clear)):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda w, f=fn: f())
            top.pack_start(b, False, False, 0)
        ov.add_overlay(top)

        bottom = Gtk.Box(spacing=8)
        bottom.get_style_context().add_class("bar")
        bottom.set_halign(Gtk.Align.CENTER); bottom.set_valign(Gtk.Align.END); bottom.set_margin_bottom(22)
        self.msg = Gtk.Entry()
        self.msg.set_width_chars(58)
        self.msg.set_placeholder_text("What should change? (pins carry their own notes)")
        self.msg.connect("activate", lambda w: self.submit())
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda w: self.finish(2))
        go = Gtk.Button(label="Submit  ⏎")
        go.get_style_context().add_class("go")
        go.connect("clicked", lambda w: self.submit())
        for w in (self.msg, cancel, go):
            bottom.pack_start(w, w is self.msg, w is self.msg, 0)
        ov.add_overlay(bottom)

        self.note = Gtk.Entry()                                      # the little box that appears beside a new pin / text
        self.note.set_width_chars(26)
        self.note.get_style_context().add_class("note")
        self.note.set_halign(Gtk.Align.START); self.note.set_valign(Gtk.Align.START)
        self.note.set_no_show_all(True)
        self.note.connect("activate", lambda w: self.end_note(True))
        ov.add_overlay(self.note)
        self.connect("key-press-event", self.on_key)
        self.show_all()
        self.note.hide()
        self.present()
        GLib.idle_add(lambda: (self.fullscreen_on_monitor(self.get_screen(), self.monitor_index(mon)), False)[1])

    def monitor_index(self, mon):
        disp = Gdk.Display.get_default()
        for i in range(disp.get_n_monitors()):
            if disp.get_monitor(i) == mon:
                return i
        return 0

    # ---- tools and input
    def set_tool(self, name):
        self.end_note(False)
        self.end_spline(True)
        self.tool = name

    def end_spline(self, keep):
        """Finish the spline being placed: kept if it has two points or more, dropped otherwise (or when keep is False)."""
        spl, self.spl = self.spl, None
        if spl and keep and len(spl["pts"]) >= 2:
            self.shapes.append(spl)
        self.area.queue_draw()

    def to_img(self, ev):
        return ev.x / self.s, ev.y / self.s

    def on_key(self, w, ev):
        if self.spl and self.area.has_focus() and ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.end_spline(True)
            return True
        if ev.keyval == Gdk.KEY_Escape:
            if self.spl:
                self.end_spline(False)
            elif self.note.get_visible():
                self.end_note(False)
            else:
                self.finish(2)
            return True
        if ev.state & Gdk.ModifierType.CONTROL_MASK and ev.keyval in (Gdk.KEY_z, Gdk.KEY_Z):
            self.undo()
            return True
        return False

    def on_press(self, w, ev):
        if ev.button != 1:
            return True
        self.end_note(True)
        self.area.grab_focus()
        x, y = self.to_img(ev)
        if self.tool == "spline":
            if ev.type == Gdk.EventType._2BUTTON_PRESS:                 # double-click: that is the last point
                self.end_spline(True)
            elif not self.spl:
                self.spl = {"t": "spline", "pts": [[x, y]]}
            elif math.hypot(x - self.spl["pts"][-1][0], y - self.spl["pts"][-1][1]) > 4 / self.s:    # the first click of a double-click is not a new point
                self.spl["pts"].append([x, y])
        elif self.tool == "pin":
            n = 1 + sum(1 for s in self.shapes if s["t"] == "pin")
            sh = {"t": "pin", "p": [x, y], "n": n, "note": ""}
            self.shapes.append(sh)
            self.begin_note(sh, x, y, "What about this spot?")
        elif self.tool == "text":
            sh = {"t": "text", "p": [x, y], "text": ""}
            self.shapes.append(sh)
            self.begin_note(sh, x, y, "Label")
        else:
            self.cur = {"t": self.tool, "pts": [[x, y], [x, y]] if self.tool != "free" else [[x, y]]}
        self.area.queue_draw()
        return True

    def on_motion(self, w, ev):
        if self.spl:
            self.hover = self.to_img(ev)
            self.area.queue_draw()
        if self.cur:
            x, y = self.to_img(ev)
            if self.cur["t"] == "free":
                self.cur["pts"].append([x, y])
            else:
                self.cur["pts"][1] = [x, y]
            self.area.queue_draw()
        return True

    def on_release(self, w, ev):
        if self.cur:
            pts = self.cur["pts"]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(max(xs) - min(xs), max(ys) - min(ys)) > 6 / self.s:       # a click without a drag draws nothing
                self.shapes.append(self.cur)
            self.cur = None
            self.area.queue_draw()
        return True

    def begin_note(self, shape, x, y, hint):
        self.editing = shape
        self.note.set_placeholder_text(hint)
        self.note.set_text("")
        self.note.set_margin_start(int(max(0, min(x * self.s + 22, self.ww - 330))))
        self.note.set_margin_top(int(max(0, min(y * self.s - 16, self.wh - 120))))
        self.note.show()
        self.note.grab_focus()

    def end_note(self, keep):
        if not self.editing:
            return
        shape, self.editing = self.editing, None
        text = self.note.get_text().strip() if keep else ""
        self.note.hide()
        if shape["t"] == "pin":
            shape["note"] = text
        elif text:
            shape["text"] = text
        else:
            self.shapes.remove(shape)
        self.area.queue_draw()

    def undo(self):
        self.end_note(False)
        if self.spl:                                                 # takes back the last point of the curve being placed
            self.spl["pts"].pop()
            if not self.spl["pts"]:
                self.spl = None
            self.area.queue_draw()
        elif self.shapes:
            self.shapes.pop()
            self.area.queue_draw()

    def clear(self):
        self.end_note(False)
        self.spl = None
        self.shapes.clear()
        self.area.queue_draw()

    # ---- drawing (unit = the size of one screen pixel in the current coordinates)
    @staticmethod
    def pill(cr, text, x, y, unit, size=15):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(size * unit)
        ext = cr.text_extents(text)
        pad = 6 * unit
        w, h = ext.width + 2 * pad, size * unit + 2 * pad * 0.7
        cr.new_path()
        r = h / 2
        cr.arc(x + r, y + r, r, math.pi / 2, 3 * math.pi / 2)
        cr.arc(x + w - r, y + r, r, -math.pi / 2, math.pi / 2)
        cr.close_path()
        cr.set_source_rgba(0.07, 0.07, 0.1, 0.9); cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.move_to(x + pad - ext.x_bearing, y + h / 2 - ext.height / 2 - ext.y_bearing)
        cr.show_text(text)

    def draw_shape(self, cr, sh, unit):
        t, lw = sh["t"], 3.5 * unit
        cr.set_line_cap(cairo.LINE_CAP_ROUND); cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgb(*INK); cr.set_line_width(lw)
        if t == "pin":
            x, y = sh["p"]
            cr.arc(x, y, 13 * unit, 0, 2 * math.pi); cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1); cr.set_line_width(2 * unit); cr.stroke()
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); cr.set_font_size(15 * unit)
            s = str(sh["n"]); e = cr.text_extents(s)
            cr.move_to(x - e.width / 2 - e.x_bearing, y - e.height / 2 - e.y_bearing); cr.show_text(s)
            if sh.get("note"):
                self.pill(cr, sh["note"], x + 20 * unit, y - 14 * unit, unit)
        elif t == "text":
            if sh["text"]:
                self.pill(cr, sh["text"], sh["p"][0], sh["p"][1], unit, 17)
        elif t == "free":
            pts = sh["pts"]
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.stroke()
        elif t == "spline":
            self.spline_path(cr, sh["pts"])
            cr.stroke()
        else:
            (x1, y1), (x2, y2) = sh["pts"]
            if t == "line":
                cr.move_to(x1, y1); cr.line_to(x2, y2); cr.stroke()
            elif t == "arrow":
                a, head = math.atan2(y2 - y1, x2 - x1), 16 * unit
                cr.move_to(x1, y1); cr.line_to(x2, y2); cr.stroke()
                cr.move_to(x2, y2); cr.line_to(x2 - head * math.cos(a - 0.45), y2 - head * math.sin(a - 0.45))
                cr.line_to(x2 - head * math.cos(a + 0.45), y2 - head * math.sin(a + 0.45)); cr.close_path(); cr.fill()
            elif t == "rect":
                cr.rectangle(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
                cr.set_source_rgba(*INK, 0.12); cr.fill_preserve(); cr.set_source_rgb(*INK); cr.stroke()
            elif t == "ellipse":
                cr.save(); cr.translate((x1 + x2) / 2, (y1 + y2) / 2)
                cr.scale(max(abs(x2 - x1) / 2, 0.01), max(abs(y2 - y1) / 2, 0.01)); cr.arc(0, 0, 1, 0, 2 * math.pi); cr.restore()
                cr.set_source_rgba(*INK, 0.12); cr.fill_preserve(); cr.set_source_rgb(*INK); cr.stroke()

    @staticmethod
    def spline_path(cr, pts):
        """A smooth curve through every point (Catmull-Rom turned into cubic Beziers); two points are a straight line."""
        cr.move_to(*pts[0])
        for i in range(len(pts) - 1):
            p0, p1, p2, p3 = pts[max(i - 1, 0)], pts[i], pts[i + 1], pts[min(i + 2, len(pts) - 1)]
            cr.curve_to(p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6,
                        p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6, p2[0], p2[1])

    def on_draw(self, w, cr):
        cr.scale(self.s, self.s)
        unit = 1.0 / self.s
        cr.set_source_surface(self.bg, 0, 0)
        cr.paint()
        for sh in self.shapes + ([self.cur] if self.cur else []):
            self.draw_shape(cr, sh, unit)
        if self.spl:                                                 # being placed: the curve to the pointer, and a dot on every point
            pts = self.spl["pts"] + ([self.hover] if self.hover else [])
            cr.set_source_rgb(*INK); cr.set_line_width(3.5 * unit); cr.set_line_cap(cairo.LINE_CAP_ROUND)
            self.spline_path(cr, pts)
            cr.stroke()
            for x, y in self.spl["pts"]:
                cr.arc(x, y, 5 * unit, 0, 2 * math.pi); cr.set_source_rgb(1, 1, 1); cr.fill_preserve()
                cr.set_source_rgb(*INK); cr.set_line_width(2 * unit); cr.stroke()
        cr.set_source_rgb(*INK); cr.set_line_width(6 * unit)                   # a rose frame says "you are drawing, not using the app"
        cr.rectangle(0, 0, self.iw, self.ih); cr.stroke()

    # ---- finishing
    def describe(self, e):
        """Every shape in the pixels of the exported pictures, in words a model can use."""
        r = lambda v: [round(a * e) for a in v]
        out = []
        for sh in self.shapes:
            t = sh["t"]
            if t == "pin":
                out.append({"shape": "pin", "n": sh["n"], "at": r(sh["p"]), "note": sh["note"]})
            elif t == "text":
                out.append({"shape": "text", "at": r(sh["p"]), "text": sh["text"]})
            elif t == "free":
                xs, ys = [p[0] for p in sh["pts"]], [p[1] for p in sh["pts"]]
                out.append({"shape": "freehand", "box": r([min(xs), min(ys), max(xs), max(ys)])})
            elif t == "spline":
                out.append({"shape": "spline", "through": [r(p) for p in sh["pts"]]})     # the curve passes through these points, in order
            else:
                (x1, y1), (x2, y2) = sh["pts"]
                if t in ("arrow", "line"):
                    out.append({"shape": t, "from": r([x1, y1]), "to": r([x2, y2])})
                else:
                    out.append({"shape": "box" if t == "rect" else "circle", "box": r([min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)])})
        return out

    def submit(self):
        self.end_note(True)
        self.end_spline(True)                                        # a curve still being placed counts
        e = min(1.0, MAXSIDE / self.iw)
        size = (int(self.iw * e), int(self.ih * e))
        for name, marks in (("clean.png", False), ("annotated.png", True)):
            sf = cairo.ImageSurface(cairo.FORMAT_RGB24, *size)
            cr = cairo.Context(sf)
            cr.scale(e, e)
            cr.set_source_surface(self.bg, 0, 0); cr.paint()
            if marks:
                for sh in self.shapes:
                    self.draw_shape(cr, sh, 1.0 / e)
            sf.write_to_png(os.path.join(self.out, name))
        with open(os.path.join(self.out, "annotated.json"), "w") as f:
            json.dump({"message": self.msg.get_text().strip(), "image": [size[0], size[1]], "shapes": self.describe(e)}, f)
        self.finish(0)

    def finish(self, code):
        self.hide()
        Gtk.main_quit()
        self.code = code

if __name__ == "__main__":
    os.makedirs(sys.argv[2], exist_ok=True)
    win = Sketch(sys.argv[1], sys.argv[2])
    win.code = 2
    Gtk.main()
    sys.exit(win.code)
