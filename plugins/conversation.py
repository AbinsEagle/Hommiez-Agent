"""Fresh conversations without losing the thread. "new conversation" drops Claude's long session (so usage stops growing),
and the next request carries the last few exchanges plus the project's notes, so "make it a bit smaller" still makes sense.
  projects/<name>/.buffer.json   the last exchanges of that project  (projects/.buffer.json when no project is open)
The buffer is only recent chat; lasting decisions belong in the project's notes.md (projects.py has her add them)."""
import json, os
from hommie.core import HERE

PRIORITY = 24                      # after projects (23), which owns the session this resets
DEFAULTS = {"keep": 10, "max_chars": 6000, "reply_chars": 500}
DIR = os.path.join(HERE, "projects")

class Conversation:
    def __init__(self, ctx):
        self.ctx, self.cfg = ctx, ctx.cfg("conversation", DEFAULTS)
        self.pending, self.carry = None, None          # pending: the user's words waiting for their reply; carry: one-shot recap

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
        self.pending = None

    def context(self, text):
        recap, self.carry = self.carry, None            # one-shot: only the first request after a reset
        return recap

    def reset(self, m, text):
        pairs = self.load()
        brain = self.ctx.service("brain", "claude")
        if brain is not None:
            brain.session = None
            brain.close()                               # next request starts a new claude process with no history
        name = self._project()
        if name:
            try:
                os.remove(os.path.join(DIR, name, ".session"))
            except OSError:
                pass
        if pairs:
            lines = "\n".join(f"User: {u}\nYou: {r}" for u, r in pairs)
            self.carry = ("[Fresh conversation. Earlier history was cleared to save usage. The last exchanges are below so the "
                          "flow continues; rely on the project notes for anything older.]\n" + lines)
        self.ctx.emit("project", name=name)             # the window reloads the chat view
        return "Fresh start. I kept the last few exchanges so we don't lose the thread."

def setup(ctx):
    c = Conversation(ctx)
    ctx.on("heard", c.heard)
    ctx.on("reply", c.reply)
    ctx.add_context(c.context, "conversation")
    ctx.command(r"\b(?:new|fresh)\s+(?:conversation|chat)\b|\b(?:reset|clear)\s+(?:the\s+)?(?:conversation|chat)\b",
                c.reset, "conversation_reset", priority=56)
