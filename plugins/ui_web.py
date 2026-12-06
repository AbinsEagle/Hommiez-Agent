"""Web UI: an animated orb, the conversation, a typing box and mic button, a settings panel built from whatever
plugins are loaded, and a plugin on/off list. Runs on http://127.0.0.1:8765 (this machine only).

Start with  jarvis.py --ui  (opens a window and runs hands-free), or just run Hommie normally and open the URL.
Delete this file and nothing else changes: it only listens to events and calls ctx.handle / ctx.say.

Safety: bound to 127.0.0.1; the Host header must be localhost (blocks DNS rebinding); every request that does
something needs a random per-run token that only the page we serve knows (blocks other websites from driving it).
"""
import collections, json, os, queue, re, secrets, shutil, subprocess, threading, time, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from hommie.core import HERE, speakable

PRIORITY = 90
DEFAULTS = {"port": 8765, "open_window": True}

_SHOW = None


def _show():
    """tools/show.py, loaded once: it knows how spec pages are built."""
    global _SHOW
    if _SHOW is None:
        import importlib.util
        sp = importlib.util.spec_from_file_location("hommie_show", os.path.join(HERE, "tools", "show.py"))
        _SHOW = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(_SHOW)
    return _SHOW


class WebUI:
    def __init__(self, ctx):
        self.ctx, self.cfg = ctx, ctx.cfg("ui_web", DEFAULTS)
        self.token = secrets.token_urlsafe(24)
        self.clients, self.history, self.state = [], collections.deque(maxlen=100), "idle"
        self.pending, self.last_spoken, self.blocked = {}, "", ""
        self.canvas_cur = ("", 0.0)
        self.live = None                                              # words of the reply being spoken, already on screen
        self.queue, self.doing = [], {}                               # typed requests waiting their turn; what she is doing now (status line)
        self.activity = collections.deque(maxlen=200)                  # what the right-hand "live activity" panel shows
        self.stats = {"replies": 0, "last": None, "total": 0.0, "t0": None, "since": time.time()}
        self.lock, self.url, self.server = threading.Lock(), "", None
        self.watch_window, self.seen_client, self.gone_since = False, False, None   # --ui: quit when the window is closed
        self.project, self.project_seen = "", False
        self.busy = set()                                              # lazy modules being switched right now
        ctx.on("module", self.module_changed)
        ctx.on("project", self._project)
        ctx.on("heard", self._heard)
        ctx.on("reply", self._reply)
        ctx.on("say", self._say)
        ctx.on("state", self._state)
        ctx.on("step", self._step)
        ctx.on("mic", self._mic)
        ctx.on("usage", self._usage)
        ctx.on("pipeline", self._pipeline)
        ctx.on("partial", self._partial)
        ctx.on("log", self._log)

    # ── events from Hommie -> browser ──
    def _add(self, role, text):
        self.history.append({"role": role, "text": text})
        self._save_chat()
        self.broadcast({"type": "msg", "role": role, "text": text})

    # one chat per project, kept in projects/<name>/chat.json so it survives a restart and a switch
    def _chat_file(self, name):
        return os.path.join(HERE, "projects", name, "chat.json") if name else os.path.join(HERE, "logs", "chat-no-project.json")

    def _save_chat(self):
        try:
            with open(self._chat_file(self.project), "w", encoding="utf-8") as f:
                json.dump(list(self.history), f)
        except OSError:
            pass

    def _project(self, name="", **kw):
        name = name or ""
        if name == self.project and self.project_seen:
            return
        carry = list(self.history) if not self.project_seen and not self.project else []   # the first project is applied after the first words arrive
        self._save_chat()
        self.project, self.project_seen = name, True
        try:
            with open(self._chat_file(name), encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = []
        self.history = collections.deque((old + carry)[-100:], maxlen=100)
        self._save_chat()
        self.broadcast(self.snapshot())

    def _heard(self, text, **kw):
        self.live = None
        self.stats["t0"] = time.time()
        self._act("info", "You", text)
        self._add("you", text)

    def _partial(self, text="", **kw):
        """A sentence of the reply is on its way to the speaker: show it now instead of when the whole reply and all its speech are done."""
        self.live = (self.live + " " + text) if self.live else text
        self.broadcast({"type": "live", "text": self.live})

    def _reply(self, text, source="brain", **kw):
        t0, self.stats["t0"] = self.stats["t0"], None
        if t0:
            self.stats["last"] = time.time() - t0
            self.stats["total"] += self.stats["last"]
            self.stats["replies"] += 1
        self._act("success", source if source != "brain" else getattr(self.ctx.service("brain"), "name", "brain"), text)
        node = node_for(source)
        if node:
            self.broadcast({"type": "pulse", "node": node})
        self.last_spoken = speakable(text)         # the spoken version arrives next as a "say" event; don't show it twice
        if self.live is not None:                  # its words are already on screen as a live message: make that the final one
            self.live = None
            self.history.append({"role": "hommie", "text": text})
            self._save_chat()
            self.broadcast({"type": "final", "text": text})
        else:
            self._add("hommie", text)
        self.broadcast({"type": "stats", "stats": self.stats_view()})

    def _log(self, text, **kw):
        level = "error" if re.search(r"fail|error|crash|couldn'?t|did not|can'?t", text, re.I) else \
                "warning" if re.search(r"block|protect|denied|not allowed|interrupt|skipp", text, re.I) else "info"
        if text.startswith("blocked: "):
            self.blocked = text[9:300]                         # what she is about to ask permission for
        self._act(level, "system", text)
        if level != "info":                                   # timings, mic levels and the like belong in Activity, not in the chat
            self.broadcast({"type": "note", "text": text})

    def _act(self, level, source, text):
        e = {"level": level, "source": str(source), "text": " ".join(str(text).split())[:400], "t": time.strftime("%H:%M:%S")}
        self.activity.append(e)
        self.broadcast({"type": "activity", **e})

    def _say(self, text, **kw):
        if text == self.last_spoken:
            self.last_spoken = ""
            return
        self._add("hommie", text)

    def _state(self, state, **kw):
        self.state = state
        self.broadcast({"type": "state", "state": state})
        if state == "thinking" and not self.doing.get("since"):
            self._work(since=time.time(), last=time.time(), step="Reading your request", steps=0)
        elif state == "idle":
            self.doing = {}
            self._work()

    def _usage(self, **kw):
        """A reply was counted: refresh the cards a moment later, once the counting plugin has added it."""
        threading.Timer(0.4, lambda: self.broadcast({"type": "panels", "panels": self.panels_view()})).start()

    def panels_view(self):
        """Read-only info cards: a plugin lists one in PANEL = fn(ctx) -> {"title", "rows": [[k, v]], "bars": [[label, n]], "note"}."""
        out = []
        for name, (mod, status) in self.ctx.plugins.items():
            fn = getattr(mod, "PANEL", None) if status == "ok" else None
            if callable(fn):
                try:
                    card = fn(self.ctx)
                except Exception:
                    card = None
                if card:
                    out.append(card)
        return out

    def _cad_history(self):
        mod, status = self.ctx.plugins.get("cad_history", (None, ""))
        return mod if status == "ok" else None

    def cad_history(self, path, body):
        """The History window: the version list (/api/history) or one click on a version (/api/history/do)."""
        mod = self._cad_history()
        if mod is None:
            return {"error": "CAD history is turned off (Settings, Plugins)."}
        try:
            return mod.view(str(body.get("model", ""))[:80]) if path == "/api/history" else mod.act(body)
        except Exception as e:
            return {"note": f"That failed: {e}"}

    def history_thumb(self, h, q):
        mod = self._cad_history()
        if q.get("t", [""])[0] != self.token or mod is None:
            return h._send(403, b"forbidden")
        data = mod.thumb(q.get("m", [""])[0], q.get("v", ["0"])[0])
        if not data:
            return h._send(404, b"no picture")
        h.send_response(200)                                     # a version's picture never changes: the browser may keep it
        h.send_header("Content-Type", "image/png")
        h.send_header("Content-Length", str(len(data)))
        h.send_header("Cache-Control", "private, max-age=86400")
        h.end_headers()
        h.wfile.write(data)

    def canvas_get(self, h, u):
        """The Canvas window: /canvas (page), /canvas/list, /canvas/a/<file> (one artifact), /canvas/vendor/<lib>.js (three.js)."""
        q = parse_qs(u.query)
        vend = os.path.join(HERE, "hommie", "vendor")
        if u.path.startswith("/canvas/vendor/"):
            f = os.path.join(vend, os.path.basename(u.path))
            if os.path.isfile(f):
                ctype = "text/css; charset=utf-8" if f.endswith(".css") else "application/javascript; charset=utf-8"
                with open(f, "rb") as fh:
                    return h._send(200, fh.read(), ctype)
            return h._send(404, b"not found")
        if u.path == "/canvas":                                  # the window itself needs no token: it carries the current one inside,
            with open(os.path.join(HERE, "hommie", "canvas.html"), encoding="utf-8") as fh:   # so a window left open from an older run just reloads
                body = fh.read().replace("__TOKEN__", self.token).encode()
            h.send_response(200)
            h.send_header("Content-Type", "text/html; charset=utf-8")
            h.send_header("Content-Length", str(len(body)))
            h.send_header("Cache-Control", "no-store")
            h.send_header("X-Frame-Options", "DENY")
            h.end_headers()
            h.wfile.write(body)
            return
        if q.get("t", [""])[0] != self.token:
            return h._send(403, b"forbidden")
        adir = ""
        try:
            pr = self.ctx.project()
            adir = os.path.join(pr.dir, "artifacts") if pr and pr.dir else ""
        except Exception:
            pass
        if u.path == "/canvas/annotate":
            self.canvas_cur = (q.get("cur", [""])[0], time.time())
            sk = self.ctx.plugins.get("sketch", (None, ""))
            if sk[1] != "ok":
                return h._send(503, b"Annotate is not available")
            sketch = getattr(sk[0], "_sketch", None)
            if sketch is None:
                return h._send(503, b"Annotate is not ready")
            return h._send(200, json.dumps({"note": sketch.start_from_canvas()}).encode(), "application/json")
        if u.path == "/canvas/list":
            self.canvas_cur = (q.get("cur", [""])[0], time.time())
            try:
                with open(os.path.join(adir, "index.json")) as fh:
                    items = json.load(fh)
            except (OSError, ValueError):
                items = []
            name = os.path.basename(os.path.dirname(adir)) if adir else ""
            return h._send(200, json.dumps({"project": name, "items": items}).encode(), "application/json")
        if u.path.startswith("/canvas/a/") and adir:
            f = os.path.join(adir, os.path.basename(u.path))
            if os.path.isfile(f):
                with open(f, "rb") as fh:
                    body = fh.read()
                h.send_response(200)
                h.send_header("Content-Type", "text/html; charset=utf-8")
                h.send_header("Content-Length", str(len(body)))
                h.send_header("Cache-Control", "no-store")
                # an artifact is code Claude wrote: it may run and draw, but cannot reach the network or the Hommie API
                h.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline' http://127.0.0.1:%d/canvas/vendor/; "
                              "style-src 'unsafe-inline' http://127.0.0.1:%d/canvas/vendor/; img-src data: blob:; font-src data:; connect-src 'none'" % (h.server.server_port, h.server.server_port))
                h.end_headers()
                h.wfile.write(body)
                return
        return h._send(404, b"not found")

    def canvas_spec(self, body):
        """The sketch panel on a spec page saved its spec. The file to write comes from the page itself (show.py records it),
        never from the message, so a page can only save back to the spec it was made from, inside the open project."""
        try:
            pr = self.ctx.project()
            pdir = os.path.realpath(pr.dir) if pr and pr.dir else ""
            if not pdir:
                return {"ok": False, "error": "no project is open"}
            art = os.path.join(pdir, "artifacts", os.path.basename(str(body.get("artifact", ""))))
            if not art.endswith(".html") or not os.path.isfile(art):
                return {"ok": False, "error": "that page is gone"}
            with open(art, encoding="utf-8") as fh:
                meta = _show().read_meta(fh.read())
            if not meta:
                return {"ok": False, "error": "this page is not a spec page"}
            spec = body.get("spec")
            if not isinstance(spec, dict) or not (isinstance(spec.get("body"), dict) or isinstance(spec.get("bodies"), list)):
                return {"ok": False, "error": "not a spec"}
            target = os.path.realpath(os.path.join(pdir, meta["file"]))
            if not target.startswith(pdir + os.sep) or not target.endswith(".json") or os.sep + "artifacts" + os.sep in target:
                return {"ok": False, "error": "the spec file is outside the project"}
            try:                                                 # only ever overwrite a spec: never chat.json, pipeline.json, ...
                with open(target, encoding="utf-8") as fh:
                    old = json.load(fh)
            except (OSError, ValueError):
                return {"ok": False, "error": "the spec file is missing or not a spec"}
            if not isinstance(old, dict) or not (isinstance(old.get("body"), dict) or isinstance(old.get("bodies"), list)):
                return {"ok": False, "error": "that file is not a spec"}
            for path, text in ((target, _show().dump_spec(spec)), (art, _show().viewer_page(spec, meta.get("title", ""), meta["file"]))):
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(text)
                os.replace(tmp, path)
            return {"ok": True, "file": meta["file"]}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    def canvas_approve(self, body):
        """Approve was pressed on a concept page: record it in the pipeline and tell Hommie to carry on to the Spec."""
        concept, title = str(body.get("concept", ""))[:80], str(body.get("title", ""))[:80]
        dims = "; ".join(f"{k} {v}" for k, v in (body.get("dims") or [])[:24] if isinstance(k, str))[:600]
        try:
            pr = self.ctx.project()
            pdir = pr.dir if pr and pr.dir else ""
            if pdir:
                tool = os.path.join(HERE, "tools", "pipeline.py")
                subprocess.run(["python3", tool, pdir, "stage", "concept", "done", f"Approved: {concept}"], capture_output=True, timeout=10)
                subprocess.run(["python3", tool, pdir, "next", "Check the Spec table, then approve it before CAD"], capture_output=True, timeout=10)
        except Exception:
            pass
        self.request(f'I approve the concept "{concept}" on the page "{title}". Its dimensions: {dims}. '
                     "Go on to the Spec stage: turn these into the Spec table, check them against the human numbers, and ask me to approve it.")
        return "ok"

    def _pipeline(self, lane=None, **kw):
        self.lane = lane
        self.broadcast({"type": "lane", "lane": lane})

    def _mic(self, on, reason="", **kw):
        self.broadcast({"type": "mic", "on": on, "reason": reason})

    def broadcast(self, msg):
        data = json.dumps(msg)
        with self.lock:
            for q in self.clients:
                q.put(data)

    # ── what the page shows ──
    def settings_view(self):
        out = []
        for name, (mod, status) in self.ctx.plugins.items():
            spec = _spec(mod)
            if status != "ok" or not spec:
                continue
            cfg = self.ctx.cfg(name, getattr(mod, "DEFAULTS", {}))
            out.append({"plugin": name, "title": getattr(mod, "UI_TITLE", name),
                        "fields": [{**f, "value": cfg[f["key"]]} for f in spec]})
        return out

    def plugins_view(self):
        enabled = self.ctx.cfg("plugins")
        return [{"name": n, "status": s, "on": s == "ok", "locked": n == "ui_web",
                 "doc": ((getattr(m, "__doc__", "") or "").strip().splitlines() or [""])[0]}
                for n, (m, s) in self.ctx.plugins.items() if m is not None and not getattr(m, "LAZY", False)]   # lazy ones are switched live from the Modules chips

    def modules_view(self):
        """The Modules chips: every lazy module, on or off, with the memory it uses and whether it is starting or stopping."""
        return [{**m, "busy": m["name"] in self.busy} for m in self.ctx.modules()]

    def module_changed(self, **kw):
        """A module was switched on or off (a chip, a voice trigger, anything): refresh everything that depends on what is loaded."""
        self.broadcast({"type": "modules", "modules": self.modules_view(), "quick": self.quick_view(), "nodes": self.nodes_view(),
                        "settings": self.settings_view(), "adds": self.adds_view(), "panels": self.panels_view()})

    def set_module(self, name, on):
        """A chip was clicked. Loading can take seconds (a minute for a big model), so it runs in a thread and the chip shows 'starting'."""
        if name not in {m["name"] for m in self.ctx.modules()} or name in self.busy:
            return False
        self.busy.add(name)
        self.module_changed()

        def work():
            try:
                ok = self.ctx.set_module(name, bool(on))
                if ok and on:
                    hook = getattr(self.ctx.plugins[name][0], "ON_CLICK", None)      # a module may greet or get ready when you switch it on by hand
                    if callable(hook):
                        threading.Thread(target=hook, args=(self.ctx,), daemon=True).start()
                if ok:
                    self.ctx.cfg("modules")[name] = bool(on)           # what you leave on by hand starts with Hommie next time; voice wake-ups don't count
                if not ok and on:
                    self.broadcast({"type": "note", "text": f"Could not start {name}: {self.ctx.plugins.get(name, (None, '?'))[1]}"})
            except Exception as e:
                self.broadcast({"type": "note", "text": f"{name} failed: {e}"})
            finally:
                self.busy.discard(name)
                self.module_changed()
        threading.Thread(target=work, daemon=True).start()
        return True

    def quick_view(self):
        """The tools row above the input: a plugin lists them in QUICK = [{"id", "label", "action": fn(ctx), "status": fn(ctx) -> text}].
        A status starting with "on" shows the tool as running. An entry with "kind": "switch" (plus "group" and "help") is an on/off
        setting instead: it goes in the Modules list under its group, not in the row."""
        out = []
        for name, (mod, status) in self.ctx.plugins.items():
            if status != "ok":
                continue
            for q in getattr(mod, "QUICK", None) or []:
                try:
                    text = q["status"](self.ctx) if q.get("status") else ""
                except Exception:
                    text = ""
                out.append({"plugin": name, "id": q["id"], "label": q["label"], "status": text,
                            **{k: q[k] for k in ("kind", "group", "help") if q.get(k)}})
        return out

    def adds_view(self):
        """Input-and-button forms for the dashboard: a plugin lists one in ADD = {"title", "label", "placeholder", "action": fn(ctx, text) -> {"note", "ask"}}."""
        out = []
        for name, (mod, status) in self.ctx.plugins.items():
            a = getattr(mod, "ADD", None) if status == "ok" else None
            if isinstance(a, dict):
                try:
                    items = a["items"](self.ctx) if a.get("items") else []
                except Exception:
                    items = []
                out.append({"plugin": name, "title": a.get("title", name), "label": a.get("label", "Add"),
                            "placeholder": a.get("placeholder", ""), "items": items})
        return out

    def run_add(self, plugin, text):
        mod = self.ctx.plugins.get(plugin, (None, ""))[0]
        a = getattr(mod, "ADD", None)
        text = str(text or "").strip()[:200]
        if not isinstance(a, dict) or not text:
            return False
        def work():
            try:
                res = a["action"](self.ctx, text) or {}
            except Exception as e:
                res = {"note": f"{a.get('label', 'Add')} failed: {e}"}
            if res.get("note"):
                self.broadcast({"type": "note", "text": res["note"]})
            self.broadcast({"type": "settings", "settings": self.settings_view()})
            self.broadcast({"type": "adds", "adds": self.adds_view()})
            if res.get("ask"):
                self.request(res["ask"])
        threading.Thread(target=work, daemon=True).start()
        return True

    def get_detail(self, plugin, ident):
        a = getattr(self.ctx.plugins.get(plugin, (None, ""))[0], "ADD", None)
        if not isinstance(a, dict) or not a.get("detail"):
            return {}
        try:
            return a["detail"](self.ctx, str(ident or "")[:80]) or {}
        except Exception:
            return {}

    def run_pick(self, plugin, ident, key="pick"):
        mod = self.ctx.plugins.get(plugin, (None, ""))[0]
        a = getattr(mod, "ADD", None)
        if not isinstance(a, dict) or not a.get(key) or not ident:
            return False
        def work():
            try:
                res = a[key](self.ctx, str(ident)[:80]) or {}
            except Exception as e:
                res = {"note": f"That failed: {e}"}
            if res.get("note"):
                self.broadcast({"type": "note", "text": res["note"]})
            self.broadcast({"type": "settings", "settings": self.settings_view()})
            self.broadcast({"type": "adds", "adds": self.adds_view()})
        threading.Thread(target=work, daemon=True).start()
        return True

    def add_images(self, urls, text):
        """Pictures pasted/dropped in the window: save them (images plugin) and ask Hommie about them."""
        mod = self.ctx.plugins.get("images", (None, ""))[0]
        if mod is None or self.ctx.plugins["images"][1] != "ok" or not isinstance(urls, list) or not urls:
            return "images are not available"
        try:
            paths = mod.save(self.ctx, urls)
        except ValueError as e:
            return str(e)
        names = ", ".join(os.path.basename(p) for p in paths)
        self.request(f"{(text or '').strip()[:2000] or 'What do you see in this image?'}\n[Attached: {', '.join(paths)}]")
        return None

    def run_quick(self, plugin, qid):
        mod = self.ctx.plugins.get(plugin, (None, ""))[0]
        q = next((q for q in getattr(mod, "QUICK", None) or [] if q["id"] == qid), None)
        if q is None:
            return False
        def work():
            try:
                note = q["action"](self.ctx)
                if note:
                    self.broadcast({"type": "note", "text": str(note)})
            except Exception as e:
                self.broadcast({"type": "note", "text": f"{q['label']} failed: {e}"})
            self.broadcast({"type": "quick", "quick": self.quick_view()})
        threading.Thread(target=work, daemon=True).start()
        return True

    def nodes_view(self):
        """What orbits the orb on the page: the loaded parts of Hommie that can light up while they work."""
        ok = lambda n: self.ctx.plugins.get(n, (None, ""))[1] == "ok"
        name = lambda kind: getattr(self.ctx.service(kind), "name", "")
        out = []
        for nid, label, kind in (("ears", "Ears", "listen"), ("brain", "Brain", "brain"), ("voice", "Voice", "tts")):
            if self.ctx.service(kind):
                out.append({"id": nid, "label": label, "sub": name(kind)})
        for nid, label, plugins in (("guide", "Screen guide", ["guide"]), ("freecad", "FreeCAD", ["proj_freecad"]),
                                    ("remote", "Remote", ["remote_access"]), ("notes", "Notes", ["obsidian", "brain_wiki"])):
            if any(ok(p) for p in plugins):
                out.append({"id": nid, "label": label, "sub": ""})
        return out

    def stats_view(self):
        st = self.stats
        return {"brain": getattr(self.ctx.service("brain"), "name", ""), "voice": getattr(self.ctx.service("tts"), "name", ""),
                "ears": getattr(self.ctx.service("listen"), "name", ""), "replies": st["replies"], "last": st["last"],
                "avg": st["total"] / st["replies"] if st["replies"] else None, "up": int(time.time() - st["since"])}

    def snapshot(self):
        return {"type": "snapshot", "history": list(self.history), "state": self.state, "quick": self.quick_view(),
                "activity": list(self.activity), "stats": self.stats_view(), "nodes": self.nodes_view(),
                "settings": self.settings_view(), "plugins": self.plugins_view(), "modules": self.modules_view(),
                "dirs": list(self.ctx.dirs), "can_listen": self.ctx.service("listen") is not None,
                "adds": self.adds_view(), "panels": self.panels_view(), "can_mic": hasattr(self.ctx, "set_mic"), "mic_on": getattr(self.ctx, "mic_on", True),
                "can_images": self.ctx.plugins.get("images", (None, ""))[1] == "ok", "lane": getattr(self, "lane", None),
                "work": {**self.doing, "queue": [{"text": q["text"][:120], "at": q["at"]} for q in self.queue], "now": time.time()}}

    # ── actions from the browser ──
    def request(self, text):
        """A typed request. If she is busy it waits its turn; the window shows it as waiting, so it never looks lost."""
        item = {"id": uuid.uuid4().hex[:8], "text": text, "at": time.time()}
        self.queue.append(item)
        self._work()
        def work():
            with self.ctx.lock:
                if item in self.queue:
                    self.queue.remove(item)
                self._work()
                self.ctx._tl.confirm = self.confirm
                try:
                    self.ctx.say(self.ctx.handle(text, echo=False))
                finally:
                    self.ctx._tl.confirm = None
        threading.Thread(target=work, daemon=True).start()

    def _work(self, **change):
        """What she is doing right now, for the status line: the current step, how many steps, since when, and what waits."""
        self.doing.update(change)
        self.broadcast({"type": "work", "work": {**self.doing, "queue": [{"text": q["text"][:120], "at": q["at"]} for q in self.queue],
                                                 "now": time.time()}})

    def _step(self, text="", **kw):
        d = self.doing
        if not d.get("since"):
            d["since"] = time.time()
        if text != d.get("step") or text.startswith(("Running", "Editing", "Reading", "Writing ", "Searching", "Using")):
            d["steps"] = d.get("steps", 0) + (0 if text in ("Thinking about the result", "Writing the reply") else 1)
        self._work(step=text, last=time.time())

    def cancel(self):
        """The Stop button while she is working: end the stuck request. The conversation itself is kept (resumed next time)."""
        brain = self.ctx.service("brain", "claude")
        if brain is not None and brain.proc is not None and brain.proc.poll() is None:
            brain.cancelled = True
            brain.close()
        self._work(step="Stopping…", last=time.time())

    def listen_once(self):
        ears = self.ctx.service("listen")
        if not ears:
            return
        if getattr(self.ctx, "wake_active", False):   # hands-free mode already owns the mic: just skip its wake word
            if not getattr(self.ctx, "mic_on", True):
                self.ctx.set_mic(True)
            self.ctx.talk_now = True
            self._state("listening")
            return
        def work():
            with self.ctx.lock:
                text = ears.hear(max_wait=8)
            if text:
                self.request(text)
            else:
                self._state("idle")
        threading.Thread(target=work, daemon=True).start()

    def confirm(self):
        cid, ev = uuid.uuid4().hex, threading.Event()
        self.pending[cid] = [ev, False]
        what, self.blocked = self.blocked, ""
        self.broadcast({"type": "confirm", "id": cid, "what": what})
        self._work(step="Waiting for your Allow or Deny (up to 60 s)", last=time.time())
        ev.wait(60)
        ok = self.pending.pop(cid, [None, False])[1]
        self.broadcast({"type": "confirm_done", "id": cid})
        return ok

    def answer(self, cid, ok):
        if cid in self.pending:
            self.pending[cid][1] = bool(ok)
            self.pending[cid][0].set()

    def set_setting(self, plugin, key, value):
        mod = self.ctx.plugins.get(plugin, (None, ""))[0]
        field = next((f for f in _spec(mod) if f["key"] == key), None)
        if field is None:
            return False
        if field["type"] == "select":
            if value not in [o[0] for o in field["options"]]:
                return False
        elif field["type"] == "toggle":
            value = bool(value)
        elif field["type"] == "text":
            value = str(value)[:300]
        elif field["type"] in ("range", "number"):
            value = min(field["max"], max(field["min"], float(value)))
            if field.get("step", 0) >= 1:
                value = int(round(value))
        else:
            return False
        self.ctx.cfg(plugin, getattr(mod, "DEFAULTS", {}))[key] = value
        self.broadcast({"type": "settings", "settings": self.settings_view()})
        return True

    def set_plugin(self, name, on):
        if name not in self.ctx.plugins or name == "ui_web":
            return False
        self.ctx.cfg("plugins")[name] = bool(on)
        return True

    # ── server ──
    def start(self, ctx=None):
        port = int(self.cfg["port"])
        ui = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _host_ok(self):
                return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

            def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urlparse(self.path)
                if not self._host_ok():
                    return self._send(403, b"forbidden")
                if u.path == "/":
                    return self._send(200, page().replace("__TOKEN__", ui.token).encode(), "text/html; charset=utf-8")
                if u.path.startswith("/canvas"):
                    return ui.canvas_get(self, u)
                if u.path == "/favicon.ico":
                    return self._send(204)
                if u.path == "/history/thumb":
                    return ui.history_thumb(self, parse_qs(u.query))
                if u.path == "/events" and parse_qs(u.query).get("t", [""])[0] == ui.token:
                    return self._stream()
                self._send(404, b"not found")

            def _stream(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                q = queue.Queue()
                with ui.lock:
                    ui.clients.append(q)
                try:
                    self.wfile.write(f"data: {json.dumps(ui.snapshot())}\n\n".encode())
                    self.wfile.flush()
                    while True:
                        try:
                            self.wfile.write(f"data: {q.get(timeout=15)}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    with ui.lock:
                        if q in ui.clients:
                            ui.clients.remove(q)

            def do_POST(self):
                if not self._host_ok() or self.headers.get("X-Hommie-Token") != ui.token:
                    return self._send(403, b"forbidden")
                path, ok = urlparse(self.path).path, True
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    limit = 70_000_000 if path == "/api/image" else 400_000 if path == "/canvas/spec" else 20000
                    if n > limit:
                        return self._send(413, b"too big")
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._send(400, b"bad json")
                if path == "/canvas/spec":
                    return self._send(200, json.dumps(ui.canvas_spec(body)).encode(), "application/json")
                if path == "/canvas/approve":
                    return self._send(200, json.dumps({"note": ui.canvas_approve(body)}).encode(), "application/json")
                if path in ("/api/history", "/api/history/do"):
                    return self._send(200, json.dumps(ui.cad_history(path, body)).encode(), "application/json")
                if path == "/api/detail":
                    return self._send(200, json.dumps(ui.get_detail(body.get("plugin"), body.get("id"))).encode(), "application/json")
                if path == "/api/say" and str(body.get("text", "")).strip():
                    ui.request(str(body["text"]).strip()[:2000])
                elif path == "/api/listen":
                    ui.listen_once()
                elif path == "/api/stop":                          # the Stop button: cut her off, same as talking over her
                    ui.ctx.barge_in()
                elif path == "/api/cancel":                        # Stop while she works: end the request she is stuck on
                    ui.cancel()
                elif path == "/api/mic" and hasattr(ui.ctx, "set_mic"):
                    ui.ctx.set_mic(bool(body.get("on")))
                elif path == "/api/confirm":
                    ui.answer(body.get("id"), body.get("ok"))
                elif path == "/api/setting":
                    ok = ui.set_setting(body.get("plugin"), body.get("key"), body.get("value"))
                elif path == "/api/image":
                    err = ui.add_images(body.get("images"), body.get("text"))
                    if err:
                        return self._send(400, json.dumps({"ok": False, "error": err}).encode(), "application/json")
                elif path == "/api/archive":
                    ok = ui.run_pick(body.get("plugin"), body.get("id"), "archive")
                elif path == "/api/pick":
                    ok = ui.run_pick(body.get("plugin"), body.get("id"))
                elif path == "/api/add":
                    ok = ui.run_add(body.get("plugin"), body.get("text"))
                elif path == "/api/quick":
                    ok = ui.run_quick(body.get("plugin"), body.get("id"))
                elif path == "/api/module":
                    ok = ui.set_module(body.get("name"), body.get("on"))
                elif path == "/api/plugin":
                    ok = ui.set_plugin(body.get("name"), body.get("on"))
                else:
                    ok = False
                self._send(200 if ok else 400, b'{"ok":true}' if ok else b'{"ok":false}', "application/json")

        for p in range(port, port + 10):
            try:
                self.server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
                break
            except OSError:
                continue
        else:
            raise OSError("no free port for the web UI")
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        self.ctx.ui_url = self.url
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self._levels, daemon=True).start()
        self.ctx.log(f"web UI at {self.url}")

    def _levels(self):
        tick = 0
        while True:
            time.sleep(0.1)
            tick += 1
            if tick % 20 == 0 and self.clients:                         # every 2 s: uptime, and remote/plugin status chips
                self.broadcast({"type": "stats", "stats": self.stats_view()})
                self.broadcast({"type": "quick", "quick": self.quick_view()})
            if self.watch_window:
                self._window_closed()
            ears = self.ctx.service("listen")
            if ears is not None and self.clients and self.state in ("idle", "listening"):
                self.broadcast({"type": "level", "v": round(getattr(ears, "level", 0.0), 3)})

    def _window_closed(self):
        """Started from the icon (no terminal to close): once the window has been open and then stays gone for a
        while (a page reload reconnects within seconds), Hommie quits instead of running on invisibly."""
        if self.clients:
            self.seen_client, self.gone_since = True, None
        elif self.seen_client:
            self.gone_since = self.gone_since or time.time()
            if time.time() - self.gone_since > 5:
                self.watch_window = False
                self.ctx.log("window closed, quitting")
                self.ctx.emit("closing")                           # things on the desktop (the character) go away at once
                self.ctx.quit_requested = True
                threading.Timer(8.0, self._force_exit).start()     # still here after 8 s (stuck in a long reply)? end her

    def _force_exit(self):
        try:
            self.ctx.shutdown()
        finally:
            os._exit(0)

    def stop(self):
        if self.server:
            self.server.shutdown()

def node_for(source):
    """Which node on the page lights up for a reply that came from this command or brain."""
    s = source or ""
    if s.startswith("guide"):
        return "guide"
    if s.startswith("remote"):
        return "remote"
    if "obsidian" in s or "wiki" in s:
        return "notes"
    return "brain" if s == "brain" else None

def _spec(mod):
    """A plugin's settings-panel description: a module-level list named UI (see tts_kokoro.py)."""
    spec = getattr(mod, "UI", None)
    return spec if isinstance(spec, list) else []

def open_window(url):
    """Open the UI once, in its own app-style window on a quarter of the screen (or raise it if it is already open)."""
    tool = os.path.join(HERE, "tools", "hommie_window.py")
    if os.path.exists("/usr/bin/python3") and os.path.exists(tool):
        subprocess.Popen(["/usr/bin/python3", tool, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, preexec_fn=lambda: os.nice(10))     # lower priority than the voice, so speech does not stutter
    else:
        webbrowser.open(url)

class UiMode:
    """--ui: open the window, then run hands-free if the wake mode and a microphone are available."""
    def run(self, ctx):
        open_window(ctx.ui_url)
        ui = ctx.service("background", "ui_web")
        if ui:
            ui.watch_window = True
        wake, ears = ctx.service("mode", "wake"), ctx.service("listen")
        if wake and ears:
            wake.run(ctx)
        else:
            print(f"Hommie UI running at {ctx.ui_url}  (Ctrl-C to quit)")
            ctx.say("Hommie online.")
            while not ctx.quit_requested:
                time.sleep(0.5)

def setup(ctx):
    ui = WebUI(ctx)
    ctx.provide("background", ui, "ui_web")
    ctx.provide("mode", UiMode(), "ui")

PAGE_PATH = os.path.join(HERE, "hommie", "ui.html")

def page():
    with open(PAGE_PATH, encoding="utf-8") as f:           # read per request, so editing the page needs no restart
        return f.read()
