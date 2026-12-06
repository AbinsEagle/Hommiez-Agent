"""The brain: one long-lived `claude` process (your claude.ai login, no API key), run from a neutral folder
so each turn skips startup cost. Anything blocked is confirmed out loud, then allowed for that one action.
Which model it runs (and Groq/Gemini instead) is chosen by brain_router.py."""
import fnmatch, json, os, re, shutil, subprocess, threading
from hommie.core import HERE

PRIORITY = 40
DEFAULTS = {
    "model": "haiku",           # haiku = fastest, sonnet = smarter
    "effort": "low",
    "base_allow": ["Read", "Glob", "Grep", "Edit", "Write", "Bash(ls:*)", "Bash(cat:*)"],
}
# The Brain dropdown and the "use the smart model" commands live in brain_router.py, which sets cfg["model"].
PERMISSION_NOTE = ("If a tool is blocked for permissions, say in one short sentence what you tried; the app "
                   "will ask the user to confirm out loud, so don't ask yourself.")

def _step(name, inp):
    """A tool call as a short line for the window: 'Editing phone_clamp.py', 'Running: rebuild v5 in FreeCAD'."""
    base = lambda p: os.path.basename(str(p or "").rstrip("/")) or str(p or "")
    if name == "Bash":
        what = inp.get("description") or " ".join(base(w) if "/" in w else w for w in str(inp.get("command", "")).split()[:4])
        return "Running: " + what[:90]
    verbs = {"Read": "Reading", "Edit": "Editing", "Write": "Writing", "MultiEdit": "Editing", "NotebookEdit": "Editing"}
    if name in verbs:
        return f"{verbs[name]} {base(inp.get('file_path'))}"
    if name in ("Grep", "Glob"):
        return f"Searching files for {str(inp.get('pattern', ''))[:60]}"
    if name == "WebSearch":
        return f"Searching the web: {str(inp.get('query', ''))[:70]}"
    if name == "WebFetch":
        from urllib.parse import urlparse
        return f"Reading {urlparse(str(inp.get('url', ''))).netloc or 'a web page'}"
    return f"Using {name}"

_brain = None

class Brain:
    def __init__(self, ctx, cfg):
        self.ctx, self.cfg = ctx, cfg
        self.proc, self.session, self.allow, self.model, self.effort = None, None, (), None, None
        self.spent = 0.0                                   # total_cost_usd at the last result (only used by older CLIs)
        self.streams, self.last_spoken = True, False      # streams: ask() can hand text to a SpeechStream as it arrives
        self.stale = False                                 # a module was switched: persona, allowed tools and folders changed
        self.cancelled = False                             # set by the window's Stop while she works
        self.context_tokens = 0                            # the conversation's size at the last model step (conversation.py starts fresh above a limit)

    def _start(self, extra_allow):
        self.close()
        self.stale = False
        persona = " ".join(self.ctx.persona_parts + [PERMISSION_NOTE])
        allowed = list(self.cfg["base_allow"]) + self.ctx.allowed + list(extra_allow)
        cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--model", self.cfg["model"], "--effort", self.cfg["effort"], "--disable-slash-commands",
               "--strict-mcp-config", "--append-system-prompt", persona, "--allowedTools", *allowed]
        if self.ctx.denied:
            cmd += ["--disallowedTools", *self.ctx.denied]
        for d in self.ctx.dirs:
            cmd += ["--add-dir", d]
        if self.session:
            cmd += ["--resume", self.session]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, cwd=HERE)
        self.allow, self.model, self.effort = tuple(extra_allow), self.cfg["model"], self.cfg["effort"]

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    def _turn(self, prompt, extra_allow=(), on_text=None):
        """Returns (reply_text, permission_denials)."""
        if (not self.proc or self.proc.poll() is not None or self.allow != tuple(extra_allow)
                or self.model != self.cfg["model"] or self.effort != self.cfg["effort"] or self.stale):      # restarting resumes the same session with the new instructions
            self._start(extra_allow)
        try:
            self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
            self.proc.stdin.flush()
            for line in self.proc.stdout:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("session_id"):
                    self.session = e["session_id"]
                if e.get("type") == "assistant":                   # a tool she is about to use: tell the window what she is doing
                    for b in (e.get("message") or {}).get("content") or []:
                        if b.get("type") == "tool_use":
                            self.ctx.emit("step", text=_step(b.get("name", ""), b.get("input") or {}))
                        elif b.get("type") == "text" and b.get("text", "").strip():
                            self.ctx.emit("step", text="Writing the reply")
                elif e.get("type") == "user":                      # a tool finished: she is reading its result
                    self.ctx.emit("step", text="Thinking about the result")
                if e.get("type") == "assistant":                   # each model step: how much it had to read (the conversation so far)
                    u = (e.get("message") or {}).get("usage") or {}
                    n = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                    if n:
                        self.context_tokens = n
                if on_text and e.get("type") == "stream_event":
                    delta = (e.get("event") or {}).get("delta") or {}
                    if delta.get("type") == "text_delta":
                        on_text(delta.get("text", ""))
                if e.get("type") == "result":
                    self._report(e)
                    return e.get("result", ""), e.get("permission_denials") or []
        except (BrokenPipeError, OSError, ValueError):
            pass
        self.close()
        if self.cancelled:                                     # the Stop button in the status line ended this request
            self.cancelled = False
            return "Stopped. The conversation is kept, so ask again whenever you're ready.", []
        return "Sorry, I lost my connection to Claude. Try that again.", []

    def _report(self, e):
        """Tell whoever is counting (the usage plugin) what this turn used. Never lets a bad number break a reply."""
        try:
            per = e.get("model_usage_since_last_result")
            if per:
                for model, u in per.items():
                    self.ctx.emit("usage", provider="claude", model=model, input=u.get("inputTokens", 0), output=u.get("outputTokens", 0),
                                  cache_read=u.get("cacheReadInputTokens", 0), cache_write=u.get("cacheCreationInputTokens", 0),
                                  cost=u.get("costUSD", 0.0))
            else:                                              # an older CLI: this turn's totals, and the cost since the last result
                u, total = e.get("usage") or {}, e.get("total_cost_usd") or 0.0
                self.ctx.emit("usage", provider="claude", model=self.cfg["model"], input=u.get("input_tokens", 0),
                              output=u.get("output_tokens", 0), cache_read=u.get("cache_read_input_tokens", 0),
                              cache_write=u.get("cache_creation_input_tokens", 0), cost=max(0.0, total - self.spent))
                self.spent = total
        except Exception:
            pass

    def ask(self, text, stream=None):
        self.last_spoken = False
        reply, denials = self._turn(text, on_text=stream.push if stream else None)
        if not denials:
            self.last_spoken = bool(stream and stream.began)   # the whole reply went through the stream
            return reply
        if stream:
            stream.finish()                                    # let what she already said end before asking permission
        spoken, shown, rule = self._describe(denials[0])
        if self._protected(denials[0]):               # a plugin denied this for good; asking would be pointless
            self.ctx.log(f"protected: {shown}")
            return "I'm not allowed to change that one. It's protected."
        self.ctx.log(f"blocked: {shown}")
        self.ctx.say(f"I need your permission to run this: {spoken}. Say yes to confirm.")
        if self.ctx.ask_confirm():
            reply, _ = self._turn("The user confirmed. Go ahead and do it now.", extra_allow=[rule])
            return reply
        return "I didn't hear a yes, so I skipped that. Ask me again if you want it done."

    def _protected(self, denial):
        """True if a ctx.deny() rule (e.g. a read-only vault) covers this file edit."""
        tool = denial.get("tool_name", "")
        path = os.path.realpath((denial.get("tool_input") or {}).get("file_path", "") or "/nonexistent")
        for rule in self.ctx.denied:
            m = re.match(r"(\w+)\(/(/.*?)/?\*\*\)$", rule)
            if m and m.group(1) == tool and path.startswith(os.path.realpath(m.group(2)) + os.sep):
                return True
            g = re.match(r"(\w+)\(/(/.*)\)$", rule)                  # a file pattern, e.g. Read(//repo/**/.env*)
            if g and g.group(1) == tool and fnmatch.fnmatch(path, g.group(2).replace("**/", "*").replace("**", "*")):
                return True
        return False

    @staticmethod
    def _describe(denial):
        """(spoken description, text for the screen, allow-rule) for one blocked tool call."""
        tool, inp = denial.get("tool_name", "a tool"), denial.get("tool_input", {})
        if tool == "Bash":
            c = inp.get("command", "")
            words = c.split()
            short = "run " + " ".join([words[0]] + [os.path.basename(w) for w in words[1:2]]) if words else "a shell command"
            return inp.get("description") or short, f"Bash: {c}", f"Bash({c})"
        target = inp.get("file_path") or inp.get("path") or ""
        return f"{tool} {os.path.basename(target)}".strip(), f"{tool}: {target}", tool

def setup(ctx):
    global _brain
    if not shutil.which("claude"):
        raise FileNotFoundError("the claude CLI is not on PATH")
    cfg = ctx.cfg("brain_claude", DEFAULTS)
    brain = _brain = Brain(ctx, cfg)
    ctx.provide("brain", brain, "claude", priority=100)
    ctx.on("module", lambda **kw: setattr(brain, "stale", True))   # a module was switched: pick up its instructions on the next turn
    ctx.on("start", lambda: threading.Thread(target=brain._turn, args=("Reply with just the word ready.",), daemon=True).start())

def teardown(ctx):
    _brain.close()
