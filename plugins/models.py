"""Models switchboard (Settings, Models): choose which voice and which listening model are running. What you do not pick is
stopped, so it stops using CPU and memory: the natural voice's worker (1+ GB) exits when another voice is chosen, and
starts again when you pick it back. Remove this file and every voice and the listening model stay as their plugins set them."""
import threading, time

PRIORITY = 80                      # loads after the voices have registered
DEFAULTS = {"voice": "auto", "ears": "base.en"}
UI_TITLE = "Models"
UI = [{"key": "voice", "label": "Voice engine", "type": "select", "options": [
          ["auto", "Automatic: natural voice, light backup"], ["pocket", "Natural (Pocket): heavy"],
          ["piper", "Light (Piper): easy on the CPU"], ["kokoro", "Kokoro: slow on this laptop"],
          ["espeak", "Basic (eSpeak): lightest"]]},
      {"key": "ears", "label": "Listening model", "type": "select", "options": [
          ["tiny.en", "Light (tiny): fastest"], ["base.en", "Balanced (base)"], ["small.en", "Accurate (small): heavy"]]}]

class Models:
    def __init__(self, ctx):
        self.ctx, self.cfg = ctx, ctx.cfg("models", DEFAULTS)
        self.all, self.voice, self.ears = None, None, None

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
        names = self.chain(want, self.all)
        ctx._services["tts"] = [(100 - i, n, self.all[n][2]) for i, n in enumerate(names)]
        pocket, kokoro = self.all.get("pocket", (0, 0, None))[2], self.all.get("kokoro", (0, 0, None))[2]
        if pocket is not None:
            self.pocket(pocket, "pocket" in names)
        if kokoro is not None and "kokoro" not in names and hasattr(kokoro, "k"):
            kokoro.k = None                                    # let go of its model; it loads again if you choose it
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
        ears = self.ctx.service("listen")
        if ears is not None and ears.cfg["model"] != want:
            ears.cfg["model"], ears.model = want, None         # the new model loads the next time she listens
            self.ctx.log(f"listening model: {want}")

    def watch(self):
        while not self.ctx.quit_requested:
            try:
                if self.cfg["voice"] != self.voice:
                    self.apply_voice(self.cfg["voice"])
                    self.voice = self.cfg["voice"]
                if self.cfg["ears"] != self.ears:
                    self.apply_ears(self.cfg["ears"])
                    self.ears = self.cfg["ears"]
            except Exception as e:
                self.ctx.log(f"models: could not apply a change ({e})")
            time.sleep(2)

def setup(ctx):
    m = Models(ctx)
    ctx.on("start", lambda: threading.Thread(target=m.watch, daemon=True).start())
