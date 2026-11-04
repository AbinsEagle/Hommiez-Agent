#!/usr/bin/python3
"""Clip, Hommie's desktop character: a small paperclip with a face that floats above every window and acts out what Hommie is
doing - idle (bobbing, blinking, glancing about), listening (leans in, eyes wide, ripples that follow your voice), thinking
(eyes up, thought bubble), speaking (mouth moves, bounces). Run by plugins/mascot.py with the SYSTEM python3 (it needs
gi/GTK3) and GDK_BACKEND=x11, so KDE Wayland lets this one small window stay on top. The drawing is original artwork.

Messages arrive as JSON lines on the unix socket $XDG_RUNTIME_DIR/hommie-mascot.sock:
  {"state": "idle" | "listening" | "thinking" | "speaking"}   {"level": 0.0-1.0}  (mic loudness, for the ripples)
  {"show": true | false}   {"quit": true}
Drag it with the left mouse button (the spot is remembered); right-click for Hide / Quit."""
import json, math, os, random, shutil, socket, subprocess, threading, time
import gi, cairo
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "hommie-mascot.sock")
POS = os.path.join(HERE, "logs", "mascot_pos.json")
W, H, SCALE = 210, 250, 1.15                        # drawing units; the window is these times k (the size setting)
SPRITE = os.path.join(HERE, "assets", "mascot.png")
RIG = os.path.join(HERE, "assets", "mascot")           # the layered version (tools/make_mascot_layers.py): hands, sparkles, body
SIZES = {"small": 0.62, "medium": 0.85, "large": 1.15}
BODY, SHINE, SHADE = (0.04, 0.52, 1.0), (0.62, 0.84, 1.0), (0.0, 0.0, 0.0)
LABELS = {"listening": "listening", "thinking": "thinking", "speaking": "speaking"}
TARGET = {   # how each state poses the face: eye size, brow lift, mouth open, lean (degrees), look (x, y)
    "idle":      dict(eye=1.0, brow=0.0, mouth=0.0, lean=0.0, lx=0.0, ly=0.0),
    "listening": dict(eye=1.22, brow=1.0, mouth=0.3, lean=-7.0, lx=0.0, ly=0.0),
    "thinking":  dict(eye=0.95, brow=0.6, mouth=0.0, lean=4.0, lx=2.6, ly=-2.6),
    "speaking":  dict(eye=1.08, brow=0.35, mouth=0.0, lean=0.0, lx=0.0, ly=0.3),
}

def clip_path(cr):
    """A paperclip drawn as one wire: outer loop, then a smaller inner loop. Centred on (0, 0)."""
    cr.new_path()
    cr.move_to(-22, 26)
    cr.line_to(-22, -38)
    cr.arc(0, -38, 22, math.pi, 2 * math.pi)
    cr.line_to(22, 40)
    cr.arc(5.5, 40, 16.5, 0, math.pi)
    cr.line_to(-11, -24)
    cr.arc(0, -24, 11, math.pi, 2 * math.pi)
    cr.line_to(11, 24)

class Spring:
    """A value that glides to its target and settles with a little overshoot, like something with weight. Frame-rate independent."""
    def __init__(self, x=0.0, k=90.0, zeta=0.8):
        self.x, self.v, self.target, self.k, self.zeta = x, 0.0, x, k, zeta

    def step(self, dt):
        c = 2.0 * self.zeta * math.sqrt(self.k)
        n = max(1, int(dt / 0.008))
        h = dt / n
        for _ in range(n):
            self.v += (self.k * (self.target - self.x) - c * self.v) * h
            self.x += self.v * h

def bump(u, power=1.5):
    """0 -> 1 -> 0 over u in [0, 1] (a smooth gesture shape); 0 outside."""
    return math.sin(math.pi * u) ** power if 0.0 <= u <= 1.0 else 0.0

class Rig:
    """The layered character: a body with its hands lifted out, each hand pre-bent to every angle, and four loose sparkles/dashes."""
    def __init__(self, folder):
        with open(os.path.join(folder, "layers.json")) as f:
            self.meta = json.load(f)
        png = lambda n: cairo.ImageSurface.create_from_png(os.path.join(folder, n + ".png"))
        self.base = png("base")
        self.hands = {n: png(n) for n in ("hand_up", "hand_low")}
        self.loose = {n: png(n) for n in ("sparkle1", "sparkle2", "dash1", "dash2")}

    def draw_hand(self, cr, name, angle, lift=0.0):
        """Paint the hand pose nearest to (tilt angle in degrees, lift in px; negative = up). Combinations that tear are held back."""
        m = self.meta[name]
        x0, y0, x1, y1 = m["rect"]
        w, h = x1 - x0, y1 - y0
        if name == "hand_up":
            lift = max(lift, -9.0 + 1.3 * max(0.0, angle))      # tilted up AND lifted high pulls the fist off the head
        else:
            lift = max(lift, -9.0 + 0.5 * max(0.0, angle - 6.0))
        i = int(round((max(m["amin"], min(m["amax"], angle)) - m["amin"]) / m["astep"]))
        j = int(round((max(m["dmin"], min(m["dmax"], lift)) - m["dmin"]) / m["dstep"]))
        cr.save()
        cr.rectangle(x0, y0, w, h)
        cr.clip()
        cr.set_source_surface(self.hands[name], x0 - i * w, y0 - j * h)
        cr.paint()
        cr.restore()

# where the head's right outline is, row by row: the arm beside it can lean without dragging the head along
HEAD_Y = (57, 62, 70, 80, 90, 100, 110, 120, 150, 160, 170, 180, 190, 215)
HEAD_X = (236, 238, 246, 258, 265, 269, 272, 274, 274, 273, 270, 264, 252, 245)
ARM_ROWS = 3                                            # the lean is applied in strips this tall (whole pixels, so no seams)

def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)

def head_x(y):
    if y <= HEAD_Y[0]:
        return HEAD_X[0]
    for i in range(1, len(HEAD_Y)):
        if y <= HEAD_Y[i]:
            t = (y - HEAD_Y[i - 1]) / (HEAD_Y[i] - HEAD_Y[i - 1])
            return HEAD_X[i - 1] + t * (HEAD_X[i] - HEAD_X[i - 1])
    return HEAD_X[-1]

def lean_arm(src, dst, amount, width):
    """Draw `src` into `dst` with the raised arm leaning sideways by `amount` px at the top, fading to nothing at the shoulder.
    Left of the head's outline nothing moves; right of it every row is stretched, so the arm swings out and in like rubber."""
    cr = cairo.Context(dst)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)
    edge = 300.0                                         # the sprite's right edge (the arm's outer outline ends just inside it)
    for y0 in range(0, 216, ARM_ROWS):
        y = y0 + ARM_ROWS / 2.0
        d = amount * smooth((215.0 - y) / 160.0)
        xs = head_x(y)
        dl = d * (1.0 - smooth((y - 52.0) / 12.0))       # above the head the whole row moves; beside the head only the arm does
        f = (edge + d - xs - dl) / (edge - xs)
        cr.save()
        if y < 52:
            cr.rectangle(0, y0, width, ARM_ROWS); cr.clip()
            cr.set_source_surface(src, d, 0); cr.paint()
        else:
            cr.rectangle(0, y0, xs + dl + 1, ARM_ROWS); cr.clip()
            cr.set_source_surface(src, dl, 0); cr.paint()
            cr.reset_clip()
            cr.rectangle(xs + dl, y0, width, ARM_ROWS); cr.clip()
            cr.translate(xs + dl, 0); cr.scale(f, 1.0); cr.translate(-xs, 0)
            cr.set_source_surface(src, 0, 0); cr.paint()
        cr.restore()
    cr.save()
    cr.rectangle(0, 216, width, 300); cr.clip()
    cr.set_source_surface(src, 0, 0); cr.paint()
    cr.restore()

class Clip(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_title("Clip")
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)                          # clicking Clip must never steal focus from what you are typing in
        self.set_focus_on_map(False)
        self.set_keep_above(True)
        self.set_app_paintable(True)
        self.set_visual(self.get_screen().get_rgba_visual())
        self.character, self.size_name, self.k = "cool", "medium", SIZES["medium"]
        try:
            self.sprite = cairo.ImageSurface.create_from_png(SPRITE)
        except Exception:                                      # no picture: fall back to the paperclip
            self.sprite, self.character = None, "clip"
        self.sprite_ok = self.sprite is not None
        try:
            self.rig = Rig(RIG)
            self.character = "cool"
        except Exception:                                      # no layers built: use the flat picture, or the paperclip
            self.rig = None
        self.init_motion()
        self.set_default_size(int(W * self.k), int(H * self.k))
        self.set_resizable(False)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.press, self.last_click = None, 0.0
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("configure-event", self.on_moved)
        self.state, self.level, self.shown, self.save_id = "idle", 0.0, True, None
        self.t0 = time.time()
        self.cur = dict(TARGET["idle"], bob=0.0, look_x=0.0, look_y=0.0, level=0.0)
        self.blink_at, self.glance_at, self.wave_at = self.t0 + 2.0, self.t0 + 4.0, self.t0 + 20.0
        self.blink_t = self.wave_t = self.hop_t = -9.0
        self.glance = (0.0, 0.0)
        self.place()
        self.connect("realize", lambda w: self.apply_size())
        self.menu = Gtk.Menu()
        for label, fn in (("Hide Clip", lambda *_: self.set_shown(False)), ("Quit Clip", lambda *_: Gtk.main_quit())):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", fn)
            self.menu.append(item)
        self.menu.show_all()
        self.show_all()
        GLib.timeout_add(40, self.tick)

    # ---- where it sits
    def place(self):
        geo = Gdk.Display.get_default().get_monitor(0).get_geometry()
        x, y = geo.x + geo.width - int(W * self.k) - 30, geo.y + geo.height - int(H * self.k) - 70   # bottom right, above the panel
        try:
            with open(POS) as f:
                p = json.load(f)
            x, y = int(p["x"]), int(p["y"])
        except (OSError, ValueError, KeyError):
            pass
        self.move(max(0, min(x, geo.width - 60)), max(0, min(y, geo.height - 60)))

    def apply_size(self):
        """Window = drawing size x k. Only the character itself takes clicks; the empty corners let them through to the app below."""
        self.resize(int(W * self.k), int(H * self.k))
        win = self.get_window()
        if win is not None:
            k = self.k
            box = cairo.RectangleInt(int(18 * k), int(40 * k), int(176 * k), int(200 * k))
            win.input_shape_combine_region(cairo.Region(box), 0, 0)

    def on_moved(self, w, ev):
        if self.save_id:
            GLib.source_remove(self.save_id)
        self.save_id = GLib.timeout_add(600, self.save_pos)

    def save_pos(self):
        self.save_id = None
        x, y = self.get_position()
        try:
            os.makedirs(os.path.dirname(POS), exist_ok=True)
            with open(POS, "w") as f:
                json.dump({"x": x, "y": y}, f)
        except OSError:
            pass
        return False

    def on_press(self, w, ev):
        if ev.button == 1:
            self.press = (ev.x_root, ev.y_root)               # not a drag until the pointer really moves: a plain click opens the window
        elif ev.button == 3:
            self.menu.popup_at_pointer(ev)
        return True

    def on_motion(self, w, ev):
        if self.press and (abs(ev.x_root - self.press[0]) > 5 or abs(ev.y_root - self.press[1]) > 5):
            x, y, self.press = self.press[0], self.press[1], None
            self.begin_move_drag(1, int(x), int(y), ev.time)
        return True

    def on_release(self, w, ev):
        if ev.button == 1 and self.press:
            self.press = None
            now = time.time()
            if now - self.last_click < 0.4:                   # double-click opens the window; a single click does nothing
                self.last_click = 0.0
                self.open_main_window()
            else:
                self.last_click = now
        return True

    def open_main_window(self):
        """Bring up Hommie's main window: raises the one that is open, or opens it (tools/hommie_window.py decides)."""
        url = os.environ.get("HOMMIE_URL") or "http://127.0.0.1:8765/"
        subprocess.Popen(["/usr/bin/python3", os.path.join(HERE, "tools", "hommie_window.py"), url],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    # ---- messages from Hommie (always on the GTK thread)
    def handle(self, msg):
        if "state" in msg and msg["state"] in TARGET and msg["state"] != self.state:
            if msg["state"] == "listening":
                self.hop_t = time.time() - self.t0              # a little hop when she starts listening to you
            self.on_state(self.state, msg["state"])
            self.state = msg["state"]
        if "level" in msg:
            self.level = max(0.0, min(1.0, float(msg["level"])))
        if msg.get("character") in ("cool", "clip", "blob") and (msg["character"] != "cool" or self.sprite or self.rig):
            self.character = msg["character"]
        if msg.get("size") in SIZES and msg["size"] != self.size_name:
            self.size_name, self.k = msg["size"], SIZES[msg["size"]]
            self.apply_size()
        if "show" in msg:
            self.set_shown(bool(msg["show"]))
        if msg.get("quit"):
            Gtk.main_quit()

    def set_shown(self, on):
        self.shown = on
        if on:
            self.show_all()
            self.set_keep_above(True)
        else:
            self.hide()

    # ---- motion (the layered character)
    def init_motion(self):
        sp = lambda k, z, x=0.0: Spring(x, k, z)
        self.sp = {"lean": sp(55, 0.62), "bob": sp(150, 0.5), "grow": sp(70, 0.7, 1.0), "squash": sp(230, 0.42),
                   "up": sp(170, 0.5, -1.5), "low": sp(170, 0.5, 2.0), "exc": sp(16, 1.0),
                   "arm": sp(90, 0.45), "upl": sp(140, 0.5), "lowl": sp(140, 0.5)}      # arm: the whole raised arm leaning; upl/lowl: hands lifting
        self.sp["grow"].target = 1.0
        self.last_now, self.lv, self.s1, self.s2 = None, 0.0, 0.0, 0.0
        self.gest, self.next_gest = ("none", -9.0), 6.0
        self.off = self.off2 = None

    def on_state(self, old, new):
        """A state change gets a small physical 'reaction' on top of the new pose: anticipation, a hop, an inhale."""
        sp = self.sp
        if new == "listening":
            sp["squash"].v += 3.2; sp["bob"].v -= 150; sp["up"].v += 55; sp["arm"].v += 60; sp["upl"].v -= 40
        elif new == "thinking":
            sp["lean"].v += 22; sp["up"].v -= 60; sp["squash"].v -= 1.0; sp["arm"].v -= 50
        elif new == "speaking":
            sp["grow"].v += 0.55; sp["bob"].v -= 70; sp["low"].v += 40; sp["lowl"].v -= 30
        elif new == "idle":
            sp["exc"].x = max(sp["exc"].x, 0.8); sp["squash"].v -= 2.2; sp["lean"].v -= 10; sp["arm"].v -= 40

    def advance(self, dt, now):
        """Work out where everything wants to be for the current state, then let the springs carry it there."""
        sp, st = self.sp, self.state
        self.lv += (self.level - self.lv) * min(1.0, dt * 10.0)
        talk = st == "speaking"
        self.s1 = abs(math.sin(now * 12.5) * 0.6 + math.sin(now * 8.1) * 0.4) if talk else self.s1 * 0.85
        self.s2 = abs(math.sin(now * 9.7 + 1.3) * 0.55 + math.sin(now * 6.3 + 0.4) * 0.45) if talk else self.s2 * 0.85
        s1, s2, lv = self.s1, self.s2, self.lv
        up_a = low_a = arm = upl = lowl = 0.0                  # what the current gesture adds on top of the resting pose
        if st == "idle" and now > self.next_gest:               # now and then it does something on its own, never twice alike in a row
            kinds = [k for k in ("point", "flourish", "wiggle", "wave") if k != self.gest[0]]
            self.gest, self.next_gest = (random.choice(kinds), now), now + random.uniform(9.0, 17.0)
        kind, t0 = self.gest
        u = now - t0
        if st == "idle":
            if kind == "point":                                 # the lower hand lifts and points up
                low_a, lowl, arm = 13.0 * bump(u / 0.55), -7.0 * bump(u / 0.55), 2.0 * bump(u / 0.7)
            elif kind == "flourish":                            # the raised arm swings out, the hand dips, sparkles burst
                arm, up_a, upl = 14.0 * bump(u / 1.0), -13.0 * bump(u / 0.9), -7.0 * bump(u / 1.0)
                if 0 <= u < dt * 1.5:
                    sp["exc"].x = 1.0
            elif kind == "wiggle":
                low_a = 9.0 * math.sin(2 * math.pi * 3.2 * u) * math.exp(-2.4 * u) if 0 <= u < 1.6 else 0.0
                lowl = -3.0 * bump(u / 1.2)
            elif kind == "wave":                                # the whole arm waves, the hand following a beat behind
                if 0 <= u < 2.4:
                    env = math.exp(-1.3 * u)
                    arm = 13.0 * math.sin(2 * math.pi * 1.5 * u) * env
                    up_a = -8.0 * math.sin(2 * math.pi * 1.5 * u - 0.9) * env
                    upl = -4.0 * abs(math.sin(2 * math.pi * 1.5 * u)) * env
        if st == "idle":
            tg = dict(lean=0.9 * math.sin(now * 0.55) + 0.5 * math.sin(now * 1.3 + 2), bob=1.6 * math.sin(now * 1.0), grow=1.0,
                      squash=0.010 * math.sin(now * 1.7), up=-1.5 + 1.2 * math.sin(now * 0.8 + 1) + up_a,
                      low=2.0 + 1.5 * math.sin(now * 1.15) + low_a, arm=1.4 * math.sin(now * 0.7) + arm,
                      upl=0.8 * math.sin(now * 0.9 + 1) + upl, lowl=0.8 * math.sin(now * 1.2) + lowl)
        elif st == "listening":
            flick = (4.0 + 8.0 * lv) * math.sin(2 * math.pi * 2.0 * now)
            tg = dict(lean=-6.0 + 0.8 * math.sin(now * 1.1), bob=0.8 * math.sin(now * 2.2), grow=1.05,
                      squash=0.012 * math.sin(now * 2.4), up=4.0 + 1.5 * math.sin(now * 4.4), low=7.0 + flick,
                      arm=8.0 + 3.0 * lv, upl=-4.0 - 2.0 * lv, lowl=-2.0 - 3.0 * lv)
        elif st == "thinking":
            x = now % 2.2
            tap = max(0.0, math.sin(2 * math.pi * x * 2.5)) ** 2 if x < 1.2 else 0.0      # tap, tap, tap ... pause
            tg = dict(lean=4.5 + 2.0 * math.sin(now * 0.9), bob=1.2 * math.sin(now * 1.6), grow=1.0,
                      squash=0.012 * math.sin(now * 1.3), up=-8.0 + 2.0 * math.sin(now * 0.9), low=1.0 + 12.0 * tap,
                      arm=-6.5 + 1.5 * math.sin(now * 0.9), upl=3.0, lowl=-4.0 * tap)
        else:                                                                                # speaking
            tg = dict(lean=1.4 * math.sin(now * 2.1) * (0.4 + 0.6 * s1), bob=-3.5 * abs(math.sin(now * 5.5)) * (0.4 + 0.6 * s1), grow=1.0,
                      squash=0.045 * s1 - 0.01, up=-6.0 + 11.0 * s2, low=1.0 + 13.0 * s1,
                      arm=2.0 + 11.0 * s2, upl=-6.0 * s2, lowl=-5.0 * s1)
        for k, v in tg.items():
            sp[k].target = v
        # follow-through: the hands lag behind the body, so they swing the other way when it moves
        sp["up"].v -= sp["lean"].v * 0.35 * dt * 60 * 0.1
        sp["low"].v -= sp["bob"].v * 0.25 * dt * 60 * 0.02
        for s_ in sp.values():
            s_.step(dt)

    def draw_rig(self, cr, now):
        sp, rig = self.sp, self.rig
        sw, sh = rig.base.get_width(), rig.base.get_height()
        unit = 150.0 / sh
        lean, bob = sp["lean"].x, sp["bob"].x
        exc, lv = max(0.0, sp["exc"].x), self.lv
        # the four loose sparkles and dashes drift on their own, following the body only a little
        cr.save()
        cr.translate(W / 2 + 4, 222 + bob * 0.6)
        cr.rotate(math.radians(lean * 0.35))
        cr.scale(unit, unit)
        cr.translate(-sw / 2, -sh)
        for i, (name, surf) in enumerate(rig.loose.items()):
            x0, y0, x1, y1 = rig.meta[name]["box"]
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            ph = i * 1.7
            cr.save()
            cr.translate(cx, cy)
            if name.startswith("sparkle"):
                pulse = 1.0 + 0.09 * math.sin(now * 2.1 + ph) + 0.38 * exc + 0.16 * lv * (1 if self.state == "listening" else 0)
                cr.rotate(math.radians(7 * math.sin(now * 1.2 + ph) + 26 * exc * (1 if i % 2 else -1)))
                cr.scale(pulse, pulse)
                alpha = 0.93 + 0.07 * math.sin(now * 2.6 + ph)
            else:
                swoosh = 5.0 * self.s1 * (1 if i % 2 else -1) if self.state == "speaking" else 0.0
                cr.translate(2.0 * math.sin(now * 1.1 + ph) + swoosh, 0)
                alpha = 0.92 + 0.08 * math.sin(now * 3.0 + ph)
            cr.set_source_surface(surf, x0 - cx, y0 - cy)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.paint_with_alpha(max(0.0, min(1.0, alpha)))
            cr.restore()
        cr.restore()
        # the body and both hands are put together once at full size, the raised arm is leaned, and the result is placed on screen
        if self.off is None:
            self.off = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw + 40, sh)
            self.off2 = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw + 40, sh)
        oc = cairo.Context(self.off)
        oc.set_operator(cairo.OPERATOR_SOURCE); oc.set_source_rgba(0, 0, 0, 0); oc.paint(); oc.set_operator(cairo.OPERATOR_OVER)
        oc.set_source_surface(rig.base, 0, 0)
        oc.paint()
        rig.draw_hand(oc, "hand_up", sp["up"].x, sp["upl"].x)
        rig.draw_hand(oc, "hand_low", sp["low"].x, sp["lowl"].x)
        if self.state == "speaking":
            self.draw_mouth(oc, self.s1)
        arm = sp["arm"].x
        final = self.off
        if abs(arm) > 0.25:
            lean_arm(self.off, self.off2, max(-12.0, min(14.0, arm)), sw + 40)
            final = self.off2
        sq = sp["squash"].x
        grow = sp["grow"].x
        cr.save()
        cr.translate(W / 2 + 4, 222 + bob)
        cr.rotate(math.radians(lean))
        cr.scale((1.0 - 0.6 * sq) * grow * unit, (1.0 + sq) * grow * unit)
        cr.translate(-sw / 2, -sh)
        cr.set_source_surface(final, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()
        cr.restore()
        if self.state == "listening":                            # ripples beside its ear
            cr.new_path()
            for i in range(3):
                ph = (now * 1.3 + i / 3.0) % 1.0
                cr.set_source_rgba(0.35, 0.65, 1.0, (1 - ph) * (0.4 + lv * 0.6))
                cr.set_line_width(2.6)
                cr.arc(W / 2 + 20 + max(0.0, arm) * 0.5, 130, 52 + ph * (16 + lv * 26), math.radians(-38), math.radians(38))
                cr.stroke()

    @staticmethod
    def draw_mouth(cr, speak):
        """Wipe the little drawn smile and put a mouth there that opens with the speech. (Sprite coordinates.)"""
        mx, my = 183.0, 135.5
        cr.save(); cr.translate(mx, my); cr.scale(1.0, 0.5); cr.arc(0, 0, 22, 0, 2 * math.pi); cr.restore()
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        ry = 1.6 + speak * 7.0
        cr.save(); cr.translate(mx, my); cr.scale(1.0, ry / 8.0); cr.arc(0, 0, 8.0, 0, 2 * math.pi); cr.restore()
        cr.set_source_rgb(0.1, 0.03, 0.05)
        cr.fill()

    # ---- animation
    def tick(self):
        if self.shown:
            self.queue_draw()
        busy = self.state != "idle"
        GLib.timeout_add(33 if busy else 50, self.tick)           # 30 frames a second while it acts, 20 at rest
        return False

    def on_draw(self, w, cr):
        now = time.time() - self.t0
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.new_path()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.scale(self.k, self.k)
        if self.character == "blob":
            self.draw_blob(cr, now)
            if self.state == "thinking":
                self.draw_thought(cr, now)
            if self.state in LABELS:
                self.draw_label(cr, LABELS[self.state])
            return
        if self.character == "cool" and self.rig:
            dt = 1 / 30 if self.last_now is None else max(0.001, min(0.05, now - self.last_now))
            self.last_now = now
            self.advance(dt, now)
            self.draw_rig(cr, now)
            if self.state == "thinking":
                self.draw_thought(cr, now)
            if self.state in LABELS:
                self.draw_label(cr, LABELS[self.state])
            return
        c, tg = self.cur, TARGET[self.state]
        for k in ("eye", "brow", "mouth", "lean", "lx", "ly"):                       # ease toward the pose for this state
            c[k] += (tg[k] - c[k]) * 0.18
        c["level"] += (self.level - c["level"]) * 0.35
        # idle life: blinks, glances, the odd wave
        if now > self.blink_at:
            self.blink_t, self.blink_at = now, now + random.uniform(2.5, 6.0)
        if now > self.glance_at:
            self.glance, self.glance_at = (random.uniform(-2.2, 2.2), random.uniform(-1.2, 1.0)), now + random.uniform(3.0, 8.0)
        if self.state == "idle" and now > self.wave_at:
            self.wave_t, self.wave_at = now, now + random.uniform(18, 35)
        blink = 1.0 - max(0.0, math.sin(math.pi * (now - self.blink_t) / 0.17)) if 0 <= now - self.blink_t < 0.17 else 1.0
        wave = math.sin((now - self.wave_t) * 16) * 9 * math.exp(-(now - self.wave_t) * 2.2) if 0 <= now - self.wave_t < 1.6 else 0.0
        hop = -14 * math.sin(math.pi * min(1.0, (now - self.hop_t) / 0.45)) if 0 <= now - self.hop_t < 0.45 else 0.0
        speak = abs(math.sin(now * 13) * 0.6 + math.sin(now * 8.3) * 0.4) if self.state == "speaking" else 0.0
        bob = math.sin(now * 2.0) * 2.5 - (abs(math.sin(now * 7.0)) * 3.5 if self.state == "speaking" else 0.0) \
              + (math.sin(now * 3.2) * 1.5 if self.state == "thinking" else 0.0) + hop
        sway = math.sin(now * 1.4) * 1.6 + (math.sin(now * 2.3) * 3.0 if self.state == "thinking" else 0.0)

        if self.character != "cool":                       # soft shadow on the "floor" (the sticker is cut off at the feet, so it has none)
            cr.save()
            cr.translate(W / 2, H - 52)
            cr.scale(1.0, 0.22)
            cr.arc(0, 0, 34 - bob * 0.4, 0, 2 * math.pi)
            cr.set_source_rgba(0, 0, 0, 0.16)
            cr.fill()
            cr.restore()

        if self.character == "cool":
            self.draw_sticker(cr, c, now, bob, sway, wave, speak)
        else:
            cr.save()
            cr.translate(W / 2, H / 2 + 4 + bob)
            cr.rotate(math.radians(c["lean"] + sway + wave))
            cr.scale(SCALE, SCALE)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            # the wire: shade, body, shine
            clip_path(cr); cr.translate(1.6, 2.4); cr.set_source_rgba(*SHADE, 0.22); cr.set_line_width(10); cr.stroke(); cr.translate(-1.6, -2.4)
            clip_path(cr); cr.set_source_rgb(*BODY); cr.set_line_width(8.5); cr.stroke()
            clip_path(cr); cr.translate(-1.4, -1.4); cr.set_source_rgba(*SHINE, 0.85); cr.set_line_width(2.4); cr.stroke(); cr.translate(1.4, 1.4)
            self.draw_ripples(cr, now)
            self.draw_face(cr, c, blink, speak)
            cr.restore()
        if self.state == "thinking":
            self.draw_thought(cr, now)
        if self.state in LABELS:
            self.draw_label(cr, LABELS[self.state])

    def draw_blob(self, cr, now):
        """The glass orb: a soft translucent blob (violet, blue, cyan) with two glowing eyes and blush, in the spirit of in-car
        assistants. It wobbles at rest, ripples with your voice while listening, drifts its colours while thinking, and pulses
        with her words while speaking; three small orbs circle it."""
        c, tg = self.cur, TARGET[self.state]
        for k in ("eye", "brow", "mouth", "lean", "lx", "ly"):
            c[k] += (tg[k] - c[k]) * 0.18
        c["level"] += (self.level - c["level"]) * 0.35
        if now > self.blink_at:
            self.blink_t, self.blink_at = now, now + random.uniform(2.5, 6.0)
        if now > self.glance_at:
            self.glance, self.glance_at = (random.uniform(-2.2, 2.2), random.uniform(-1.2, 1.0)), now + random.uniform(3.0, 8.0)
        blink = 1.0 - max(0.0, math.sin(math.pi * (now - self.blink_t) / 0.17)) if 0 <= now - self.blink_t < 0.17 else 1.0
        hop = -14 * math.sin(math.pi * min(1.0, (now - self.hop_t) / 0.45)) if 0 <= now - self.hop_t < 0.45 else 0.0
        speak = abs(math.sin(now * 13) * 0.6 + math.sin(now * 8.3) * 0.4) if self.state == "speaking" else 0.0
        st, lv = self.state, c["level"]
        amp = {"idle": 0.013, "listening": 0.02 + 0.07 * lv, "thinking": 0.03, "speaking": 0.02 + 0.04 * speak}[st]
        spd = {"idle": 1.0, "listening": 1.6, "thinking": 2.2, "speaking": 2.6}[st]
        cx, cy, R = W / 2, H / 2 + 6 + math.sin(now * 1.7) * 3 + hop, 56.0
        R *= 1.0 + (0.06 if st == "listening" else 0.0) + 0.05 * speak + 0.012 * math.sin(now * 1.8)
        mix = 0.5 + 0.5 * math.sin(now * (0.9 if st == "thinking" else 0.35))          # the colours drift; faster while thinking
        mixc = lambda a, b: tuple(a[i] + (b[i] - a[i]) * mix for i in range(3))

        def outline(r, extra=0.0):
            cr.new_path()
            for i in range(73):
                th = 2 * math.pi * i / 72
                w = amp * (math.sin(2 * th + now * 1.3 * spd) + 0.7 * math.sin(3 * th - now * 1.9 * spd) + 0.5 * math.sin(5 * th + now * 2.7 * spd))
                rr = r * (1.0 + w + extra)
                x, y = rr * math.cos(th) * 1.0, rr * math.sin(th) * (0.94 + 0.03 * math.sin(now * 1.8))
                cr.line_to(x, y) if i else cr.move_to(x, y)
            cr.close_path()

        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(c["lean"] * 0.5 + math.sin(now * 1.2) * 1.5))
        # ground glow
        cr.save(); cr.translate(0, R * 1.05); cr.scale(1.0, 0.2); cr.arc(0, 0, R * 0.8, 0, 2 * math.pi)
        cr.set_source_rgba(*mixc((0.45, 0.35, 1.0), (0.1, 0.8, 1.0)), 0.18); cr.fill(); cr.restore()
        # body: glassy radial fill, lit from the upper left
        violet, blue, cyan = (0.66, 0.38, 1.0), (0.32, 0.5, 1.0), (0.1, 0.88, 0.98)
        body = cairo.RadialGradient(-R * 0.35, -R * 0.45, R * 0.05, 0, 0, R * 1.15)
        body.add_color_stop_rgba(0, 0.93, 0.95, 1.0, 0.95)
        body.add_color_stop_rgba(0.3, *mixc(violet, cyan), 0.92)
        body.add_color_stop_rgba(0.75, *mixc(blue, violet), 0.9)
        body.add_color_stop_rgba(1, *mixc(violet, blue), 0.86)
        outline(R); cr.set_source(body); cr.fill_preserve()
        cr.save(); cr.clip()
        under = cairo.RadialGradient(R * 0.25, R * 0.75, 1, R * 0.25, R * 0.75, R * 0.8)          # light gathering in the bottom of the glass
        under.add_color_stop_rgba(0, *mixc(cyan, (1.0, 0.6, 0.9)), 0.75)
        under.add_color_stop_rgba(1, *cyan, 0.0)
        cr.set_source(under); cr.paint()
        cr.restore()
        outline(R); cr.set_source_rgba(1, 1, 1, 0.55); cr.set_line_width(1.6); cr.stroke()           # rim
        cr.save(); cr.translate(-R * 0.42, -R * 0.55); cr.rotate(-0.6); cr.scale(1.0, 0.5)          # window highlight
        cr.arc(0, 0, R * 0.22, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, 0.6); cr.fill(); cr.restore()
        # face
        lx = (c["lx"] + self.glance[0] * (st == "idle")) * 1.4
        ly = (c["ly"] + self.glance[1] * (st == "idle")) * 1.4
        ew, eh = 5.2 * c["eye"], 8.2 * c["eye"] * blink
        for sx in (-1, 1):
            ex, ey = sx * R * 0.34 + lx, -R * 0.06 + ly - c["brow"] * 1.5
            gl = cairo.RadialGradient(ex, ey, 1, ex, ey, 15)
            gl.add_color_stop_rgba(0, 1, 1, 1, 0.55); gl.add_color_stop_rgba(1, 1, 1, 1, 0.0)
            cr.set_source(gl); cr.arc(ex, ey, 15, 0, 2 * math.pi); cr.fill()
            cr.save(); cr.translate(ex, ey); cr.scale(ew, max(0.6, eh)); cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.set_source_rgba(1, 1, 1, 0.97); cr.fill(); cr.restore()
            cr.arc(ex + lx * 0.2, ey + 1.2, max(0.5, min(ew, eh) * 0.45), 0, 2 * math.pi)       # a violet pupil, so the look direction reads
            cr.set_source_rgba(0.42, 0.25, 0.85, 0.9); cr.fill()
            cr.save(); cr.translate(sx * R * 0.5, R * 0.17); cr.scale(1.0, 0.6); cr.arc(0, 0, 6.5, 0, 2 * math.pi)
            cr.set_source_rgba(1.0, 0.55, 0.8, 0.42); cr.fill(); cr.restore()                      # blush
        my = R * 0.2 + ly * 0.4
        cr.set_line_cap(cairo.LINE_CAP_ROUND); cr.set_source_rgba(1, 1, 1, 0.95)
        if speak > 0.12 or c["mouth"] > 0.15:
            op = max(speak, c["mouth"]) * 5.5
            cr.save(); cr.translate(lx * 0.4, my + 1); cr.scale(1.0, 0.5 + op / 4); cr.arc(0, 0, 3.6, 0, 2 * math.pi); cr.restore(); cr.fill()
        else:
            cr.set_line_width(2.2); cr.arc(lx * 0.4, my - 3, 5, math.radians(30), math.radians(150)); cr.stroke()
        cr.restore()
        # orbiting satellites; they swell with your voice while listening
        for i, (rad, sz, col) in enumerate(((R + 24, 4.6, cyan), (R + 36, 3.2, violet), (R + 17, 2.4, blue))):
            a = now * (0.7 + 0.35 * i) * spd + i * 2.1
            ox, oy = cx + rad * math.cos(a), cy + rad * 0.55 * math.sin(a) + 4
            z = sz * (1.0 + (1.2 * lv if st == "listening" else 0.0) + (0.5 * speak if st == "speaking" else 0.0))
            sg = cairo.RadialGradient(ox - z * 0.3, oy - z * 0.3, 0.3, ox, oy, z)
            sg.add_color_stop_rgba(0, 1, 1, 1, 0.95); sg.add_color_stop_rgba(0.5, *col, 0.9); sg.add_color_stop_rgba(1, *col, 0.55)
            cr.set_source(sg); cr.arc(ox, oy, z, 0, 2 * math.pi); cr.fill()
        if st == "listening":                                                                         # ripples that follow your voice
            for j in range(2):
                u = ((now * 0.9 + j * 0.5) % 1.0)
                cr.set_source_rgba(0.5, 0.7, 1.0, (1 - u) * (0.25 + 0.5 * lv)); cr.set_line_width(2.0)
                cr.save(); cr.translate(cx, cy); cr.scale(1.0, 0.94); cr.arc(0, 0, R * (1.1 + 0.5 * u), 0, 2 * math.pi); cr.restore(); cr.stroke()

    def draw_sticker(self, cr, c, now, bob, sway, wave, speak):
        """The cool sticker character: one picture, brought to life with squash-and-stretch, tilt and a moving mouth."""
        sw, sh = self.sprite.get_width(), self.sprite.get_height()
        unit = 150.0 / sh
        breathe = math.sin(now * 1.8) * 0.012
        sx = 1.0 - breathe * 0.6 - speak * 0.03
        sy = 1.0 + breathe + speak * 0.05 + (math.sin(now * 2.6) * 0.012 if self.state == "thinking" else 0.0)
        grow = 1.05 if self.state == "listening" else 1.0
        cr.save()
        cr.translate(W / 2 + 4, 222 + bob)                                    # pivot at the feet, so it tilts and bounces from the ground
        cr.rotate(math.radians(c["lean"] + sway + wave))
        cr.scale(sx * grow * unit, sy * grow * unit)
        cr.set_source_surface(self.sprite, -sw / 2, -sh)
        cr.paint()
        if self.state == "speaking":
            mx, my = 183 - sw / 2, 132 - sh                                   # where the sticker's little smile is
            cr.save()
            cr.translate(mx, my + 3.5)
            cr.scale(1.0, 0.5)
            cr.arc(0, 0, 22, 0, 2 * math.pi)                                  # wipe the drawn smile...
            cr.restore()
            cr.set_source_rgb(1, 1, 1)
            cr.fill()
            ry = 1.6 + speak * 7.0
            cr.save()
            cr.translate(mx, my + 3.5)
            cr.scale(1.0, ry / 8.0)
            cr.arc(0, 0, 8.0, 0, 2 * math.pi)                                 # ...and draw a mouth that opens and closes
            cr.restore()
            cr.set_source_rgb(0.1, 0.03, 0.05)
            cr.fill()
        cr.restore()
        if self.state == "listening":                                         # ripples beside its ear
            cr.new_path()
            lvl = c["level"]
            for i in range(3):
                ph = (now * 1.3 + i / 3.0) % 1.0
                cr.set_source_rgba(0.35, 0.65, 1.0, (1 - ph) * (0.4 + lvl * 0.6))
                cr.set_line_width(2.6)
                cr.arc(W / 2 + 20, 130, 52 + ph * (16 + lvl * 26), math.radians(-38), math.radians(38))
                cr.stroke()

    @staticmethod
    def ink(cr, width, color, fill=False):
        """Draw the current path in dark ink with a light halo, so features read on dark and light desktops alike."""
        cr.set_source_rgba(1, 1, 1, 0.92); cr.set_line_width(width + 3.2)
        cr.stroke_preserve()
        cr.set_source_rgb(*color)
        if fill:
            cr.fill_preserve()
        cr.set_line_width(width)
        cr.stroke()

    def draw_ripples(self, cr, now):
        cr.new_path()
        if self.state != "listening":
            return
        lvl = self.cur["level"]
        for i in range(3):
            ph = (now * 1.3 + i / 3.0) % 1.0
            r = 30 + ph * (16 + lvl * 26)
            cr.set_source_rgba(*SHINE, (1 - ph) * (0.35 + lvl * 0.6))
            cr.set_line_width(2.4)
            cr.arc(0, -8, r, math.radians(-42), math.radians(42))
            cr.stroke()

    def draw_face(self, cr, c, blink, speak):
        look_x, look_y = c["lx"] + self.glance[0] * (self.state == "idle"), c["ly"] + self.glance[1] * (self.state == "idle")
        for sx in (-1, 1):
            ex, ey, er = sx * 8.6, -33.0, 8.4 * c["eye"]
            cr.save()
            cr.translate(ex, ey)
            cr.scale(1.0, max(0.08, blink))
            cr.arc(0, 0, er, 0, 2 * math.pi)
            cr.set_source_rgb(1, 1, 1); cr.fill_preserve()
            cr.set_source_rgba(0.05, 0.12, 0.3, 0.55); cr.set_line_width(1.1); cr.stroke()
            pr = er * 0.5
            px, py = max(-er + pr + 0.6, min(er - pr - 0.6, look_x)), max(-er + pr + 0.6, min(er - pr - 0.6, look_y))
            cr.arc(px, py, pr, 0, 2 * math.pi)
            cr.set_source_rgb(0.06, 0.09, 0.16); cr.fill()
            cr.arc(px - pr * 0.3, py - pr * 0.35, pr * 0.3, 0, 2 * math.pi)
            cr.set_source_rgba(1, 1, 1, 0.9); cr.fill()
            cr.restore()
            # eyebrows: lifted when listening, one cocked while thinking
            lift = c["brow"] * 5.0 + (3.5 if (self.state == "thinking" and sx > 0) else 0.0) + (speak * 1.5 if self.state == "speaking" else 0.0)
            tilt = (-2.0 * sx if self.state == "thinking" and sx < 0 else 0.0) + (1.5 * sx if self.state == "listening" else 0.0)
            cr.move_to(sx * 8.6 - 6.5, -45.0 - lift + tilt * 0.6)
            cr.curve_to(sx * 8.6 - 2, -48.0 - lift - tilt, sx * 8.6 + 2, -48.0 - lift - tilt, sx * 8.6 + 6.5, -45.0 - lift - tilt * 0.6)
            self.ink(cr, 2.4, (0.04, 0.2, 0.55))
        # mouth
        my = -14.0
        if self.state == "speaking":
            ry = 1.2 + speak * 6.0
            cr.save(); cr.translate(0, my + ry * 0.3); cr.scale(1.0, ry / 4.5); cr.arc(0, 0, 4.8, 0, 2 * math.pi); cr.restore()
            self.ink(cr, 1.6, (0.08, 0.04, 0.16), fill=True)
        elif self.state == "listening":
            cr.arc(0, my, 2.6 + c["level"] * 2.5, 0, 2 * math.pi)
            self.ink(cr, 1.6, (0.08, 0.04, 0.16), fill=True)
        elif self.state == "thinking":
            cr.move_to(-4.5, my + 1); cr.line_to(4.5, my - 1)
            self.ink(cr, 2.2, (0.04, 0.16, 0.45))
        else:
            cr.arc(0, my - 3, 6.2, math.radians(30), math.radians(150))
            self.ink(cr, 2.2, (0.04, 0.16, 0.45))

    def draw_thought(self, cr, now):
        cr.new_path()
        ox, oy = W / 2, H / 2 + 4
        for x, y, r in ((ox + 38, oy - 70, 2.8), (ox + 48, oy - 82, 4.2)):
            cr.arc(x, y, r, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, 0.96); cr.fill_preserve()
            cr.set_source_rgba(0.1, 0.2, 0.4, 0.3); cr.set_line_width(1); cr.stroke()
        bx, by = ox + 66, oy - 104
        cr.save(); cr.translate(bx, by); cr.scale(1.0, 0.64); cr.arc(0, 0, 30, 0, 2 * math.pi); cr.restore()
        cr.set_source_rgba(1, 1, 1, 0.97); cr.fill_preserve(); cr.set_source_rgba(0.1, 0.2, 0.4, 0.3); cr.set_line_width(1.2); cr.stroke()
        for i in range(3):
            k = max(0.0, math.sin(now * 5.0 - i * 0.9))
            cr.arc(bx - 14 + i * 14, by - k * 3, 3.2 + k * 1.4, 0, 2 * math.pi)
            cr.set_source_rgba(*BODY, 0.55 + 0.45 * k); cr.fill()

    def draw_label(self, cr, text):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(11)
        ext = cr.text_extents(text)
        w, h, x, y = ext.width + 18, 20, W / 2, H - 24
        cr.new_sub_path()
        r = h / 2
        cr.arc(x - w / 2 + r, y, r, math.pi / 2, 3 * math.pi / 2); cr.arc(x + w / 2 - r, y, r, -math.pi / 2, math.pi / 2); cr.close_path()
        cr.set_source_rgba(0.08, 0.1, 0.16, 0.82); cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.move_to(x - ext.width / 2 - ext.x_bearing, y + h / 2 - 6)
        cr.show_text(text)

def serve(win):
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(4)

    def reader(conn):
        with conn, conn.makefile("r") as f:                   # one connection stays open and carries many lines
            for line in f:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                GLib.idle_add(lambda m=msg: win.handle(m) or False)

    while True:
        conn, _ = srv.accept()
        threading.Thread(target=reader, args=(conn,), daemon=True).start()

def watchdog(parent):
    if os.getppid() != parent:                                # Hommie exited: don't leave a stray character on the desktop
        Gtk.main_quit()
        return False
    return True

if __name__ == "__main__":
    win = Clip()
    threading.Thread(target=serve, args=(win,), daemon=True).start()
    GLib.timeout_add_seconds(2, watchdog, os.getppid())
    print("mascot ready", flush=True)
    Gtk.main()
    try:
        os.unlink(SOCK)
    except OSError:
        pass
