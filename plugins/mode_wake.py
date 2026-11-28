"""Hands-free mode: say "Hey Hommie ...", then keep talking for a few seconds without repeating the wake word."""
import os, random, re, threading, time
from hommie.core import HERE, is_yes

PRIORITY = 60
DEFAULTS = {"follow_up_seconds": 25, "confirm_seconds": 10, "auto_off_seconds": 60}
UI_TITLE = "Conversation"
UI = [{"key": "follow_up_seconds", "label": "Keep listening after a reply (s)", "type": "range", "min": 3, "max": 20, "step": 1},
      {"key": "auto_off_seconds", "label": "Switch the mic off after quiet for (s, 0 = never)", "type": "range", "min": 0, "max": 600, "step": 15}]
_NAME = r"(?:h[ao]m+[iey]+|home+y)"                       # Hommie / Homie / Hammy / Homey: whatever Whisper hears
_GREET = r"(?:hey|hi|hello|hallo|hay|hiya|howdy|yo|okay|ok)"
WAKE_RE = re.compile(                                      # "Hommie ...", "Hey/Hello Hommie ...", "... , Hommie"
    r"(?:^\W*(?:" + _GREET + r"\W+)?" + _NAME + r"\b[\s,.!?:-]*)"
    r"|(?:\b" + _GREET + r"\W+" + _NAME + r"\b[\s,.!?:-]*)"
    r"|(?:[\s,.!?:-]*\b" + _NAME + r"\W*$)", re.I)
ACKS = ["I'm here.", "Go ahead.", "What's up?", "Listening.", "Yeah, tell me.", "Mm-hm?",
        "What can I do for you?", "I'm all ears.", "Right here.", "Hit me."]

GREETINGS = [   # said once when she starts; one is picked at random
    "Hey Ebins! Your Hommie is here. What are we cooking up today?",
    "Hey Ebins, I'm in. So, what are we making today?",
    "Hey Ebins! Hommie reporting for duty. What's the plan?",
    "There you are, Ebins! Workshop's warm and I'm ready. What are we cooking up?",
    "Hey Ebins, your Hommie's all set. Got something fun for us today?",
]
IN_PROJECT = ["Hey Ebins! We're back in the {p} project. Where did we leave off?",
              "Hey Ebins, your Hommie is here. The {p} project is open. What's next?",
              "Hey Ebins! {p} is up on the bench. What are we cooking up?"]

def greeting(project=""):
    """A fresh opening line each time: about the open project if there is one."""
    if project:
        try:                                                   # say the project's own title ("Service Sense OS")
            with open(os.path.join(HERE, "projects", project, "project.md"), encoding="utf-8") as f:
                project = (re.search(r"^#\s+(.+?)\s*$", f.read(400), re.M) or [None, project.replace("-", " ")])[1]
        except OSError:
            project = project.replace("-", " ")
        return random.choice(IN_PROJECT).format(p=project)
    return random.choice(GREETINGS)

JUNK = {"", "you", "uh", "um", "hmm", "mm", "thanks for watching", "thank you for watching"}   # Whisper hears these in noise

def strip_wake(text):
    """'Hey Hommie open the log' -> (True, 'open the log')."""
    m = WAKE_RE.search(text)
    if not m:
        return False, text.strip()
    return True, (text[:m.start()] + " " + text[m.end():]).strip()

class WakeMode:
    def __init__(self, cfg):
        self.cfg, self.last_ack, self.last_said, self.said_at = cfg, None, set(), 0.0

    def remember(self, text, **kw):
        self.last_said, self.said_at = set(re.findall(r"[a-z']+", text.lower())), time.monotonic()

    def is_echo(self, heard):
        """True if this is (mostly) what she just said, picked up again through the mic."""
        words = re.findall(r"[a-z']+", heard.lower())
        return (len(words) >= 3 and time.monotonic() - self.said_at < 30
                and sum(w in self.last_said for w in words) / len(words) >= 0.75)

    def ack(self):
        self.last_ack = random.choice([a for a in ACKS if a != self.last_ack])
        return self.last_ack

    def run(self, ctx):
        ears = ctx.service("listen")
        if ears is None:
            print("Wake mode needs a 'listen' plugin (stt_whisper). Try:  jarvis.py --type")
            return
        print('Hommie online. Say "Hey Hommie ..." (Ctrl-C to quit).')
        ears.load(); ears.ensure()
        tts = ctx.service("tts")
        if hasattr(tts, "prewarm"):                         # stock phrases are rendered once, so they play with no delay
            threading.Thread(target=tts.prewarm, args=(ACKS,), daemon=True).start()
        project = ctx.cfg("projects").get("active", "")
        if not os.path.isfile(os.path.join(HERE, "projects", project, "project.md")):     # that project may have been archived or deleted
            project = ""
        ctx.say(greeting(project))
        ctx.on("say", self.remember)
        ctx.confirm = lambda: is_yes(ears.hear(max_wait=self.cfg["confirm_seconds"]))
        ctx.wake_active, ctx.talk_now = True, False        # a UI's Talk button sets talk_now = "next phrase is for you"
        ctx.mic_on, ctx.set_mic = True, lambda on: self.set_mic(ctx, ears, on)
        self.quiet_until = self._deadline()
        try:
            self._loop(ctx, ears)
        finally:
            ctx.wake_active = False

    def _deadline(self):
        """When the mic switches itself off if nobody has spoken to her (None = never)."""
        secs = self.cfg["auto_off_seconds"]
        return time.monotonic() + secs if secs else None

    def set_mic(self, ctx, ears, on, reason=""):
        """Start / stop listening. Off means the microphone recording is closed, not just ignored."""
        if bool(on) == ctx.mic_on:
            return
        ctx.mic_on = bool(on)
        self.quiet_until = self._deadline()
        if on:
            ears.resume()
        else:
            ears.pause()
            ctx.emit("state", state="idle")
        ctx.emit("mic", on=ctx.mic_on, reason=reason)

    def _loop(self, ctx, ears):
        while not ctx.quit_requested:
            if not ctx.mic_on:
                time.sleep(0.25)
                continue
            print("  (listening for the wake word)", flush=True)
            left = None if self.quiet_until is None else max(0.5, self.quiet_until - time.monotonic())
            heard = ears.hear(max_wait=left)
            if not ctx.mic_on:
                continue
            echo = self.is_echo(heard)
            woke, command = strip_wake(heard)
            if ctx.talk_now and heard and not echo:
                woke, command, ctx.talk_now = True, command if woke else heard, False
            if echo or not woke:
                if self.quiet_until is not None and time.monotonic() >= self.quiet_until:
                    self.set_mic(ctx, ears, False, "quiet")        # nobody has said the wake word for a while
                continue
            self.quiet_until = self._deadline()
            if not command:
                ctx.say(self.ack())
                command = self._next_command(ctx, ears, 10)
            # conversation window: keep going until it goes quiet or you say goodbye
            while command and not ctx.quit_requested:
                ctx.sleep_requested = False
                t0 = time.perf_counter()
                reply = ctx.handle(command)
                ctx.log(f"timing: request handled (thinking + speaking) in {time.perf_counter() - t0:.1f}s")
                ctx.say(reply)
                if ctx.sleep_requested or ctx.quit_requested:
                    break
                command = self._next_command(ctx, ears, self.cfg["follow_up_seconds"])
                ctx.talk_now = False
            self.quiet_until = self._deadline()                  # the clock starts again once the conversation ends

    def _next_command(self, ctx, ears, seconds):
        """Wait up to `seconds` for a real request. Noise, empty transcripts and a bare "Hommie" don't end the wait."""
        deadline = time.monotonic() + seconds
        while not ctx.quit_requested and (left := deadline - time.monotonic()) > 0:
            heard = ears.hear(max_wait=left)
            if heard.lower().strip(" .,!?") in JUNK or self.is_echo(heard):
                continue
            woke, command = strip_wake(heard)
            if command:
                return command
            if woke:                                         # just her name: answer, then keep waiting
                ctx.say(self.ack())
                deadline = time.monotonic() + 10
        return ""

def setup(ctx):
    ctx.provide("mode", WakeMode(ctx.cfg("mode_wake", DEFAULTS)), "wake")
