"""Fresh conversations without losing the thread. "new conversation" drops Claude's long session (so usage stops growing),
and the next request carries the last few exchanges plus the project's notes, so "make it a bit smaller" still makes sense.
Before the old conversation is dropped she writes a handoff from it (projects/<name>/handoff.md: where the work stands, decisions
with their numbers and why, what was rejected, open questions) and adds lasting decisions to notes.md; the new conversation starts
from that handoff plus the last exchanges, so it keeps the thread at a fraction of the cost.
It also happens by itself: when the conversation has grown past fresh_at tokens (every step of every reply re-reads all of it,
so a long one costs several times more and answers slower), or when you come back after idle_hours.
  projects/<name>/.buffer.json   the last exchanges of that project  (projects/.buffer.json when no project is open)
The buffer is only recent chat; lasting decisions belong in the project's notes.md (projects.py has her add them)."""
import json, os, time
from hommie.core import HERE

PRIORITY = 24                      # after projects (23), which owns the session this resets
HANDOFF = """This conversation is about to be cleared to save usage; a fresh one will continue the work. Before that, from everything
in this conversation, write the handoff file {path} with the Write tool (replace it if it exists). Plain markdown, at most 60 lines:
## Now: what we are working on, the current file(s) and version, and the very next step.
## Decisions: each with its numbers (mm, versions, parts) and why, newest first. Only what is still true.
## Rejected: options Ebins turned down, so they are not suggested again.
## Open: questions waiting for Ebins, and known problems.
## Facts: measurements and references worked out in the chat (photo scales, part sizes, file names) that are not in the files.
Then add any lasting decision that is missing from {notes} as one dated line each (- {date}: ...), without repeating what is there.
Reply with just the word saved."""

DEFAULTS = {"keep": 10, "max_chars": 6000, "reply_chars": 500, "fresh_at": 150_000, "idle_hours": 3}
DIR = os.path.join(HERE, "projects")

class Conversation:
    def __init__(self, ctx):
        self.ctx, self.cfg = ctx, ctx.cfg("conversation", DEFAULTS)
        self.pending, self.carry = None, None          # pending: the user's words waiting for their reply; carry: one-shot recap
        self.last, self.why = 0.0, ""                    # last: when she last answered; why: a reason to start fresh before the next request

    def _project(self):
        return self.ctx.cfg("projects", {"active": ""})["active"]

    def _path(self):
        name = self._project()
        return os.path.join(DIR, name, ".buffer.json") if name else os.path.join(DIR, ".buffer.json")

    def load(self):
        try:
            with open(self._path(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def save(self, pairs):
        keep, cap = int(self.cfg["keep"]), int(self.cfg["max_chars"])
        pairs = pairs[-keep:]
        while len(pairs) > 1 and sum(len(u) + len(r) for u, r in pairs) > cap:
            pairs = pairs[1:]                           # size limit: drop the oldest first
        try:
            with open(self._path(), "w", encoding="utf-8") as f:
                json.dump(pairs, f)
        except OSError:
            pass

    def heard(self, text="", **_):
        self.pending = text

    def reply(self, text="", source="", **_):
        if source != "brain" or not self.pending:      # only real conversation: local commands are not part of the flow
            return
        short = text if len(text) <= self.cfg["reply_chars"] else text[:self.cfg["reply_chars"]] + "…"
        self.save(self.load() + [[self.pending, short]])
        self.pending, self.last = None, time.time()
        brain = self.ctx.service("brain", "claude")
        size = getattr(brain, "context_tokens", 0) if brain is not None else 0
        if size > int(self.cfg["fresh_at"]):
            self.why = f"the conversation had grown to {size // 1000}k tokens"

    def context(self, text):
        """Runs as a request starts: start fresh first if the last conversation got too big or went quiet, then hand over the recap."""
        brain = self.ctx.service("brain", "claude")
        try:
            last = max(self.last, os.path.getmtime(self._path()))   # the buffer is saved after every reply, so this survives restarts
        except OSError:
            last = self.last
        if not self.why and time.time() - last > float(self.cfg["idle_hours"]) * 3600 and getattr(brain, "session", None):
            self.why = f"you were away for {int((time.time() - last) // 3600)} hours"
        if self.why and getattr(brain, "session", None):
            why, self.why = self.why, ""
            self._fresh(brain)
            self._note(f"Started a fresh conversation because {why}: replies stay quick and cheap. "
                       "I wrote a handoff first and kept the last exchanges.")
        self.why = ""
        recap, self.carry = self.carry, None            # one-shot: only the first request after a reset
        return recap

    def _note(self, text):
        for b in self.ctx.services("background"):
            if hasattr(b, "broadcast"):
                b.broadcast({"type": "note", "text": text})
        self.ctx.log(text)

    def reset(self, m, text):
        self._fresh(self.ctx.service("brain", "claude"))
        self.ctx.emit("project", name=self._project())     # the window reloads the chat view
        return "Fresh start. I wrote a handoff and kept the last few exchanges, so we don't lose the thread."

    def _handoff(self, brain):
        """Ask the old conversation to write handoff.md (and top up notes.md); return the handoff text, or "" if none was written."""
        name = self._project()
        if not name or brain is None or not getattr(brain, "session", None):
            return ""
        path, notes = os.path.join(DIR, name, "handoff.md"), os.path.join(DIR, name, "notes.md")
        before = os.path.getmtime(path) if os.path.exists(path) else 0
        self._note("Writing a handoff of this conversation before starting fresh…")
        try:
            brain.ask(HANDOFF.format(path=path, notes=notes, date=time.strftime("%Y-%m-%d")))
        except Exception as e:
            self.ctx.log(f"handoff failed: {e}")
        try:
            if os.path.getmtime(path) > before:
                with open(path, encoding="utf-8") as f:
                    return f.read()[:8000]
        except OSError:
            pass
        return ""

    def _fresh(self, brain):
        """Write the handoff, drop Claude's session (the next request starts a new one) and queue the recap for it."""
        handoff = self._handoff(brain)
        pairs = self.load()
        if brain is not None:
            brain.session = None
            brain.close()                               # next request starts a new claude process with no history
            brain.context_tokens = 0
        name = self._project()
        if name:
            try:
                os.remove(os.path.join(DIR, name, ".session"))
            except OSError:
                pass
        parts = []
        if handoff:
            parts.append("[Handoff you wrote from the previous conversation (handoff.md in the project folder):]\n" + handoff)
        if pairs:
            parts.append("[The last exchanges:]\n" + "\n".join(f"User: {u}\nYou: {r}" for u, r in pairs))
        if parts:
            self.carry = ("[Fresh conversation. Earlier history was cleared to save usage. Continue from here; the project notes "
                          "and files hold the rest.]\n" + "\n\n".join(parts))

def setup(ctx):
    c = Conversation(ctx)
    ctx.on("heard", c.heard)
    ctx.on("reply", c.reply)
    ctx.add_context(c.context, "conversation")
    ctx.command(r"\b(?:new|fresh)\s+(?:conversation|chat)\b|\b(?:reset|clear)\s+(?:the\s+)?(?:conversation|chat)\b",
                c.reset, "conversation_reset", priority=56)
