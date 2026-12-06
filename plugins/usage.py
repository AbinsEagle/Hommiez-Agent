"""Usage: how much the brains are being used. Claude and the Groq/Gemini brains announce a "usage" event after every reply
(tokens and, for Claude, a list-price cost). This keeps daily totals in logs/usage.json and shows them as a card in the window.
Remove this file and nothing else changes: the brains still send the events, and nobody listens."""
import json, os, threading, time
from hommie.core import HERE

PRIORITY = 85
PATH = os.path.join(HERE, "logs", "usage.json")
KEEP_DAYS = 60
NOTE = ("Prices are what the same tokens would cost on the Claude API, not your bill: a Claude plan is a flat fee. They still "
        "show how fast you use the plan's 5-hour and weekly limits. Groq and Gemini free tiers are not priced.")
ZERO = {"provider": "", "calls": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "cost": 0.0}
LONG = 400_000            # re-read per reply above this: the conversation has grown long enough to be worth starting fresh

def fmt(n):
    n = float(n)
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e4 else f"{int(n)}"

def money(c):
    return f"${c:,.2f}" if c >= 0.01 else f"${c:.3f}" if c > 0 else "$0"

def replies(n):
    return f"{n} repl{'y' if n == 1 else 'ies'}"

def pct(a, b):
    p = 100 * a / b if b else 0
    return f"{p:.0f}%" if p >= 1 or p == 0 else "<1%"

def nice(model):
    """'claude-opus-5-5' -> 'Opus 5.5', 'openai/gpt-oss-120b' -> 'gpt-oss-120b'."""
    m = model.split("/")[-1].replace("claude-", "")
    parts = m.split("-")
    if parts and parts[0] in ("opus", "sonnet", "haiku", "fable"):
        nums = [x for x in parts[1:] if x.isdigit()]
        return parts[0].capitalize() + (" " + ".".join(nums) if nums else "")
    return m

class Meter:
    def __init__(self, path=PATH, project=lambda: ""):
        self.path, self.lock, self.session, self.project = path, threading.Lock(), {}, project
        self.days, self.projects = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            days, projects = data.get("days", {}), data.get("projects", {})
            return (days if isinstance(days, dict) else {}), (projects if isinstance(projects, dict) else {})
        except (OSError, ValueError):
            return {}, {}

    def _save(self):
        keep = sorted(self.days)[-KEEP_DAYS:]
        self.days = {d: self.days[d] for d in keep}
        self.projects = {d: v for d, v in self.projects.items() if d in self.days}
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"days": self.days, "projects": self.projects}, f)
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
            try:
                name = self.project() or "No project"
            except Exception:
                name = "No project"
            pr = self.projects.setdefault(day, {}).setdefault(name, {"calls": 0, "cost": 0.0})
            pr["calls"] += 1
            pr["cost"] += cost or 0
            self._save()

    @staticmethod
    def total(table, key):
        return sum(r[key] for r in table.values())

    def _day(self, i):
        return time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i))

    def panel(self):
        """What a reply costs, where the tokens go, which model and project used them, and what to do about it."""
        with self.lock:
            t = self.total
            today = self.days.get(self._day(0), {})
            week = [(time.strftime("%a", time.localtime(time.time() - 86400 * i)), self.days.get(self._day(i), {})) for i in range(6, -1, -1)]
            n, cost = t(today, "calls"), t(today, "cost")
            reread, new, out = t(today, "cache_read"), t(today, "input") + t(today, "cache_write"), t(today, "output")
            allt = reread + new + out
            rows = [["Today", f"{replies(n)} · {money(cost)}"]]
            if n:
                rows.append(["Per reply", f"{money(cost / n)} · re-reads {fmt(reread / n)} · writes {fmt(out / n)} tokens"])
                rows.append(["Where tokens go", f"{pct(reread, allt)} re-reading the conversation · {pct(new, allt)} new · {pct(out, allt)} her replies"])
            wn, wc = sum(t(d, "calls") for _, d in week), sum(t(d, "cost") for _, d in week)
            rows.append(["Last 7 days", f"{replies(wn)} · {money(wc)}"])
            rows.append(["Since Hommie started", f"{replies(t(self.session, 'calls'))} · {money(t(self.session, 'cost'))}"])
            for model, r in sorted(today.items(), key=lambda kv: -kv[1]["cost"] - kv[1]["calls"] * 1e-6):
                share = f" · {pct(r['cost'], cost)} of today" if cost and r["cost"] else ""
                each = f" · {money(r['cost'] / r['calls'])} each" if r["cost"] and r["calls"] else ""
                price = money(r["cost"]) if r["cost"] or r.get("provider") == "claude" else "not priced (free tier)"
                rows.append([nice(model), f"{replies(r['calls'])} · {price}{each}{share}"])
            for name, r in sorted(self.projects.get(self._day(0), {}).items(), key=lambda kv: -kv[1]["cost"]):
                rows.append([name, f"project · {replies(r['calls'])} · {money(r['cost'])}"])
            tip = ""
            if n and reread / n > LONG:
                tip = (f"Each reply re-reads about {fmt(reread / n)} tokens of conversation, which is most of the cost and makes replies slower. "
                       "Say \"new conversation\" when you switch task: she keeps the thread's summary and starts light.")
            opus = next((r for m, r in today.items() if "opus" in m or "fable" in m), None)
            if opus and opus["cost"] > 0.8 * cost and cost > 5:
                tip += (" " if tip else "") + "Most of today went to the big model: switch to Sonnet for quick questions and keep Opus for CAD and concepts."
            bars = [[name, round(t(d, "cost"), 2), f"{name}: {money(t(d, 'cost'))}, {replies(t(d, 'calls'))}"] for name, d in week]
        out = {"title": "Usage", "rows": rows, "bars": bars, "bars_label": "Last 7 days, at API prices", "note": NOTE}
        if tip:
            out["tip"] = tip
        return out

_meter = None

def panel(ctx):
    return _meter.panel() if _meter else {}

PANEL = panel

def setup(ctx):
    global _meter
    def project():
        pr = ctx.project()
        return pr.name if pr and pr.name else ""
    _meter = Meter(project=project)
    ctx.on("usage", lambda **kw: _meter.add(**kw))
