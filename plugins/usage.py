"""Usage: how much the brains are being used. Claude and the Groq/Gemini brains announce a "usage" event after every reply
(tokens and, for Claude, a list-price cost). This keeps daily totals in logs/usage.json and shows them as a card in the window.
Remove this file and nothing else changes: the brains still send the events, and nobody listens."""
import json, os, threading, time
from hommie.core import HERE

PRIORITY = 85
PATH = os.path.join(HERE, "logs", "usage.json")
KEEP_DAYS = 60
NOTE = ("Claude costs are list-price estimates reported by the CLI, not your bill: a Claude plan is a flat fee, and its 5-hour "
        "and weekly limits cannot be read from here. Groq and Gemini free tiers show tokens only.")
ZERO = {"provider": "", "calls": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "cost": 0.0}

def fmt(n):
    n = float(n)
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e4 else f"{int(n)}"

def money(c):
    return f"${c:.2f}" if c >= 0.01 else f"${c:.3f}" if c > 0 else "free / unpriced"

class Meter:
    def __init__(self, path=PATH):
        self.path, self.lock, self.session = path, threading.Lock(), {}
        self.days = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                days = json.load(f).get("days", {})
            return days if isinstance(days, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        keep = sorted(self.days)[-KEEP_DAYS:]
        self.days = {d: self.days[d] for d in keep}
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"days": self.days}, f)
            os.replace(tmp, self.path)
        except OSError:
            pass                                               # losing a day of counts is not worth interrupting a reply

    def add(self, provider, model, input=0, output=0, cache_read=0, cache_write=0, cost=0.0, **kw):
        day = time.strftime("%Y-%m-%d")
        with self.lock:
            for table in (self.days.setdefault(day, {}), self.session):
                row = table.setdefault(model, dict(ZERO, provider=provider))
                row["calls"] += 1
                for k, v in (("input", input), ("output", output), ("cache_read", cache_read),
                             ("cache_write", cache_write), ("cost", cost)):
                    row[k] += v or 0
            self._save()

    @staticmethod
    def total(table, key):
        return sum(r[key] for r in table.values())

    def panel(self):
        with self.lock:
            today = self.days.get(time.strftime("%Y-%m-%d"), {})
            week = [(time.strftime("%a", time.localtime(time.time() - 86400 * i)),
                     self.days.get(time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i)), {})) for i in range(6, -1, -1)]
            t = self.total
            rows = [["Today", f"{t(today, 'calls')} replies"],
                    ["Tokens in", fmt(t(today, "input") + t(today, "cache_write"))],
                    ["Cached reads", fmt(t(today, "cache_read"))],
                    ["Tokens out", fmt(t(today, "output"))],
                    ["Estimated cost", money(t(today, "cost"))],
                    ["This week", money(sum(t(d, "cost") for _, d in week))],
                    ["This session", f"{t(self.session, 'calls')} replies · {money(t(self.session, 'cost'))}"]]
            for model, r in sorted(today.items(), key=lambda kv: -(kv[1]["input"] + kv[1]["output"] + kv[1]["cache_write"])):
                rows.append([model.replace("claude-", ""), f"{r['calls']}× · {fmt(r['input'] + r['cache_write'] + r['output'])} tokens · {money(r['cost'])}"])
            bars = [[name, t(d, "input") + t(d, "cache_write") + t(d, "output")] for name, d in week]
        return {"title": "Usage", "rows": rows, "bars": bars, "bars_label": "Last 7 days: tokens in + out (cache reads left out)", "note": NOTE}

_meter = None

def panel(ctx):
    return _meter.panel() if _meter else {}

PANEL = panel

def setup(ctx):
    global _meter
    _meter = Meter()
    ctx.on("usage", lambda **kw: _meter.add(**kw))
