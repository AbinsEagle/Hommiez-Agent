"""Models switchboard (Settings, Models): choose which voice and which listening model are running. What you do not pick is
stopped, so it stops using CPU and memory: the natural voice's worker (1+ GB) exits when another voice is chosen, and
starts again when you pick it back. Remove this file and every voice and the listening model stay as their plugins set them."""
import threading, time

PRIORITY = 80                      # loads after the voices have registered
DEFAULTS = {"voice": "auto", "ears": "base.en"}
UI_TITLE = "Models"
UI = [{"key": "voice", "label": "Voice engine", "type": "select", "options": [
          ["off", "Off: text only, frees the voice memory"], ["auto", "Automatic: natural voice, light backup"], ["pocket", "Natural (Pocket): heavy"],
          ["piper", "Light (Piper): easy on the CPU"], ["kokoro", "Kokoro: slow on this laptop"],
          ["espeak", "Basic (eSpeak): lightest"]]},
      {"key": "ears", "label": "Listening model", "type": "select", "options": [
          ["off", "Off: no listening, frees the listening memory"], ["tiny.en", "Light (tiny): fastest"], ["base.en", "Balanced (base)"], ["small.en", "Accurate (small): heavy"]]}]

class Models:
    def __init__(self, ctx):
        self.ctx, self.cfg = ctx, ctx.cfg("models", DEFAULTS)
        self.all, self.voice, self.ears = None, None, None
        self.last = {"voice": "auto", "ears": "base.en"}            # what to go back to when a switch is turned on again
        self.set_mic = getattr(ctx, "set_mic", None)

    def chain(self, want, have):
        """The voices to try, best first. Kokoro is only in the chain when you choose it (it is too slow on this laptop)."""
        light = ["piper"] if "piper" in have else ["kokoro"] if "kokoro" in have else []
        order = {"auto": ["pocket"] + light + ["espeak"], "pocket": ["pocket"] + light + ["espeak"],
                 "piper": ["piper", "espeak"], "kokoro": ["kokoro"] + light + ["espeak"], "espeak": ["espeak"]}[want]
        names = [n for n in dict.fromkeys(order) if n in have]
        return names or list(have)

    def apply_voice(self, want):
        ctx = self.ctx
        if self.all is None:
            self.all = {n: (pr, n, o) for pr, n, o in ctx._services.get("tts", [])}
        names = [] if want == "off" else self.chain(want, self.all)
        ctx._services["tts"] = [(100 - i, n, self.all[n][2]) for i, n in enumerate(names)]
        pocket, kokoro = self.all.get("pocket", (0, 0, None))[2], self.all.get("kokoro", (0, 0, None))[2]
        if pocket is not None:
            self.pocket(pocket, "pocket" in names)
        if kokoro is not None and "kokoro" not in names and hasattr(kokoro, "k"):
            kokoro.k = None                                    # let go of its model; it loads again if you choose it
        if not names:
            ctx.log("voice: off (text only)")
            return
        ctx.log(f"voice engine: {names[0]}" + (f" (backup: {', '.join(names[1:])})" if len(names) > 1 else ""))

    @staticmethod
    def pocket(p, on):
        """Stop or start the natural voice's worker process."""
        running = p.proc is not None and p.proc.poll() is None
        if on and not running:
            p.dead = False
            p.ready.clear()
            p.start()                                          # about a minute to load; the backup voice speaks meanwhile
        elif not on and running:
            with p.mu:
                p.stop()
            try:
                p.proc.wait(5)
            except Exception:
                pass
            time.sleep(0.3)                                    # let its reader thread see the exit before anything restarts it
            p.dead = True
            p.ready.clear()

    def apply_ears(self, want):
        ctx, ears = self.ctx, self.ctx.service("listen")
        ctx.ears_off = want == "off"
        if ears is not None and want == "off":
            if getattr(ctx, "mic_on", False) and self.set_mic:
                self.set_mic(False)                            # closes the microphone first
            ears.model = None                                  # lets go of the speech model's memory
            ctx.log("listening: off (typing only)")
            return
        if ears is not None and ears.cfg["model"] != want:
            ears.cfg["model"], ears.model = want, None         # the new model loads the next time she listens
            self.ctx.log(f"listening model: {want}")

    def guard(self):
        """While listening is off, the mic button cannot turn it on. The wake mode creates ctx.set_mic when it starts, so wrap it then."""
        ctx, orig = self.ctx, getattr(self.ctx, "set_mic", None)
        if orig is None or getattr(orig, "_guarded", False):
            return
        self.set_mic = orig

        def guarded(on, *a, **k):
            if on and getattr(ctx, "ears_off", False):
                ctx.log("Listening is switched off. Turn Listening on first.")
                return
            return orig(on, *a, **k)
        guarded._guarded = True
        ctx.set_mic = guarded

    def watch(self):
        while not self.ctx.quit_requested:
            try:
                self.guard()
                if self.cfg["voice"] != self.voice:
                    self.apply_voice(self.cfg["voice"])
                    self.voice = self.cfg["voice"]
                if self.cfg["ears"] != self.ears:
                    self.apply_ears(self.cfg["ears"])
                    self.ears = self.cfg["ears"]
            except Exception as e:
                self.ctx.log(f"models: could not apply a change ({e})")
            time.sleep(2)

def _toggle(m, key, off="off"):
    cur = m.cfg[key]
    if cur == off:
        m.cfg[key] = m.last[key]
    else:
        m.last[key] = cur
        m.cfg[key] = off
    return f"{'Voice' if key == 'voice' else 'Listening'} {'off' if m.cfg[key] == off else 'on'}."

_m = None
QUICK = [{"id": "voice", "label": "Voice", "action": lambda ctx: _toggle(_m, "voice"), "status": lambda ctx: "off" if _m and _m.cfg["voice"] == "off" else "on",
          "kind": "switch", "group": "Sound", "help": "Speaks her replies aloud. Off: text only, and the voice model's memory is freed."},
         {"id": "ears", "label": "Listening", "action": lambda ctx: _toggle(_m, "ears"), "status": lambda ctx: "off" if _m and _m.cfg["ears"] == "off" else "on",
          "kind": "switch", "group": "Sound", "help": "Understands what you say. Off: typing only, and the speech model's memory is freed."}]

def setup(ctx):
    global _m
    m = _m = Models(ctx)
    ctx.ears_off = False
    ctx.on("start", lambda: threading.Thread(target=m.watch, daemon=True).start())
