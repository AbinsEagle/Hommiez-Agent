"""Eyes for the screen guide: take a screenshot of the WHOLE desktop, every monitor in one picture (spectacle, KDE), tell when the screen has changed and settled, and ask
a vision model (Gemini) where the next thing to click is. Only called when the user asks for a guide; a screenshot is
sent to the model only for each step, never in the background. Screenshots live in the runtime tmpfs and are deleted."""
import base64, io, json, os, re, shutil, subprocess, tempfile, time, urllib.error, urllib.request
from PIL import Image, ImageChops
from hommie.core import HERE
from hommie.keys import api_key

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
TMP = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()

def capture():
    """Full-screen screenshot as a PIL image (spectacle ~1 s). Spectacle can exit before the file is on disk (or fail once while the
    desktop is busy), so wait for the file and try up to three times. Raises RuntimeError if it still fails."""
    path = os.path.join(TMP, f"hommie-shot-{os.getpid()}.png")
    err = "no file written"
    try:
        for _ in range(3):
            try:
                subprocess.run(["spectacle", "-b", "-n", "-f", "-o", path], check=True, timeout=20,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError) as e:
                err = str(e)
            end = time.time() + 3
            while time.time() < end and not (os.path.exists(path) and os.path.getsize(path) > 0):
                time.sleep(0.1)
            try:
                with Image.open(path) as im:
                    return im.convert("RGB")
            except (OSError, ValueError) as e:
                err = str(e)
                time.sleep(0.5)
        raise RuntimeError(f"screenshot failed: {err}")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

def thumb(img):
    """Small grayscale signature of a screenshot, for cheap change detection."""
    return img.convert("L").resize((240 * max(1, round(img.width / img.height / (16 / 9))), 135), Image.BILINEAR)

def changed(a, b, threshold=10):
    """Fraction (0..1) of the picture that differs noticeably between two thumbnails."""
    d = ImageChops.difference(a, b).point(lambda v: 255 if v > threshold else 0)
    return d.histogram()[255] / (a.width * a.height)

PROMPT = """You are a screen guide that teaches the user to use any software, one click at a time. Below is a screenshot of \
their screen ({w}x{h}). The user's goal: "{goal}".
Steps you already gave: {history}
What just happened: {event}

Decide the ONE next action and reply with ONLY a JSON object, no other text:
{{"status": "next" | "done" | "blocked", "say": "...", "label": "...", "box": {box_fmt} or null}}
- say: at most 20 words, spoken aloud, plain words: what to click or press and where it is ("Click the Part Design tab at the top").
- label: 2 to 5 words shown on screen next to the target ("Part Design tab").
- box: a TIGHT bounding box around the exact control to use, {box_desc}. null if the action has no \
target (press a key combination, type text).
- If the control you need is not visible (inside a closed menu, another tab, a collapsed panel), the next step is whatever reveals it. \
If the user just opened a menu, submenu or dialog, point at the item inside it.
- If the screen shows the user did something other than the last step, give a step that gets them back on track, starting "That's not it,".
- status "done" when the goal is complete; "blocked" only if the screen cannot be used for this (locked, wrong program) and say why.
- Only point at things you can actually see. Never invent controls."""

MAXSIDE = 2560          # a desktop with several monitors is wide, so keep more pixels than a single screen needs

def jpeg_b64(img, limit=MAXSIDE):
    small = img.copy()
    small.thumbnail((limit, limit))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=85)
    return small, base64.b64encode(buf.getvalue()).decode()

def monitors(img):
    """[(name, image)] one picture per physical screen, cut out of the full-desktop screenshot (a single entry when there is
    only one screen or the layout can't be read). Scaled by proportion, so HiDPI and fractional scaling both work."""
    try:
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return [("screen", img)]
    mons = [(m.group(5), *map(int, m.group(3, 4, 1, 2)))
            for m in re.finditer(r"(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)\s+(\S+)", out)]     # name, x, y, w, h
    if len(mons) < 2:
        return [("screen", img)]
    x0, y0 = min(m[1] for m in mons), min(m[2] for m in mons)
    sx = img.width / (max(m[1] + m[3] for m in mons) - x0)
    sy = img.height / (max(m[2] + m[4] for m in mons) - y0)
    return [(n, img.crop((round((x - x0) * sx), round((y - y0) * sy), round((x + w - x0) * sx), round((y + h - y0) * sy))))
            for n, x, y, w, h in sorted(mons, key=lambda m: (m[1], m[2]))]

def _gemini(content, model):
    """-> (reply text, None) or (None, error text to say aloud)."""
    key = api_key("GEMINI_API_KEY")
    if not key:
        return None, "I need a Gemini key to look at your screen. Add GEMINI_API_KEY to your bashrc."
    body = {"model": model, "reasoning_effort": "low", "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "hommie/1.0"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)["choices"][0]["message"]["content"], None
        except urllib.error.HTTPError as e:
            if e.code == 503 and attempt == 1:
                time.sleep(2)
                continue
            return None, {429: "Gemini says I'm out of free requests for now. Try again in a minute.",
                          503: "Gemini is overloaded right now. Try again in a moment."}.get(e.code, f"Gemini gave an error, number {e.code}.")
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as e:
            if attempt == 1:                                    # a hung or dropped request: one quick retry
                continue
            return None, "I couldn't reach Gemini to look at your screen."

def ask(img, goal, history, event, model="gemini-3.5-flash"):
    """-> (dict with status/say/label/box, None) or (None, error text to say aloud)."""
    small, b64 = jpeg_b64(img)
    prompt = PROMPT.format(w=img.width, h=img.height, goal=goal, event=event, history="; ".join(history) if history else "none yet",
                           box_fmt="[ymin, xmin, ymax, xmax]", box_desc="normalized 0-1000 with (0,0) at the top-left")
    text, err = _gemini([{"type": "text", "text": prompt},
                         {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}], model)
    return (None, err) if err else parse(text)

def parse(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        res = json.loads(m.group(0))
        res.setdefault("status", "next")
        box = res.get("box")
        if box and (len(box) != 4 or not all(isinstance(v, (int, float)) for v in box)):
            res["box"] = None
        return res, None
    except (AttributeError, ValueError):
        return None, "I couldn't make sense of what I saw. Try again."

class ClaudeEye:
    """Claude reading a screenshot, kept fast: a `claude` process is started ahead of time (while the user is busy clicking)
    and the screenshot goes in as an image in the message, so a step costs one model turn instead of a process start plus a
    file-read turn. Each process answers one question and a fresh one is started for the next, so no old screenshots pile up."""
    def __init__(self):
        self.proc, self.model = None, None

    def warm(self, model):
        if self.proc and self.proc.poll() is None and self.model == model:
            return
        self.close()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}      # never let an API key take over billing
        try:
            self.proc = subprocess.Popen(
                ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", model,
                 "--effort", "low", "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", ""],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=tempfile.gettempdir(), env=env)
            self.model = model
        except OSError:
            self.proc = None

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    def _answer(self, content):
        """Send one message to the warm process and wait for its reply text; None if the process died."""
        proc, self.proc = self.proc, None
        try:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") == "result":
                    return e.get("result", "") if not e.get("is_error") else e.get("result", "") or None
        except (BrokenPipeError, OSError):
            pass
        finally:
            if proc.poll() is None:
                proc.terminate()
        return None

    def converse(self, content, model):
        """One question to a warm Claude process -> reply text, or None if it never answered."""
        out = None
        for _ in range(2):                                      # a warm process that died while idle: start one and retry once
            self.warm(model)
            if self.proc:
                out = self._answer(content)
            if out is not None:
                break
        self.warm(model)                                        # start the next one now, while the user clicks
        return out

    def ask(self, img, goal, history, event, model):
        if not shutil.which("claude"):
            return None, "The claude command isn't available to look at your screen."
        small, b64 = jpeg_b64(img)
        w, h = small.size
        text = PROMPT.format(w=w, h=h, goal=goal, event=event, history="; ".join(history) if history else "none yet",
                             box_fmt="[x1, y1, x2, y2]", box_desc=f"in PIXELS of this {w}x{h} image, (0,0) at the top-left, x to the right") \
               + "\nReply with only the JSON object."
        out = self.converse([{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                             {"type": "text", "text": text}], model)
        if out is None:
            return None, "Claude didn't answer in time."
        res, err = parse(out)
        if res and res.get("box"):                              # pixels -> the 0-1000 [ymin, xmin, ymax, xmax] grid the overlay code uses
            x1, y1, x2, y2 = res["box"]
            res["box"] = [y1 / h * 1000, x1 / w * 1000, y2 / h * 1000, x2 / w * 1000]
        if err and re.search(r"limit|quota", out, re.I):
            err = "Claude says I've hit my usage limit for now."
        return res, err

EYE = ClaudeEye()

def look(img, goal, history, event, model):
    """model is 'claude:sonnet', 'claude:haiku' or a Gemini model name."""
    if model.startswith("claude:"):
        return EYE.ask(img, goal, history, event, model.split(":", 1)[1])
    return ask(img, goal, history, event, model)

def to_pixels(box, w, h):
    """Gemini's [ymin, xmin, ymax, xmax] on a 0-1000 grid -> [x1, y1, x2, y2] in screenshot pixels, clamped."""
    ymin, xmin, ymax, xmax = (max(0, min(1000, v)) for v in box)
    return [xmin / 1000 * w, ymin / 1000 * h, xmax / 1000 * w, ymax / 1000 * h]


LOOK = """You are Hommie, a sharp, dry workshop partner speaking out loud to Ebins (Abins), founder of Hommiez, a Kerala brand \
whose first product is a premium wooden kitchen prep stool. He is showing you his screen so you can see what he sees: {n_desc}. \
He said: "{request}"
React to what is actually on the screen. If it is inspiration (Pinterest boards, product photos, references), say what you notice \
in styles, shapes, materials and finishes, and what is worth stealing or avoiding for his work. If it is code, a design or a \
document, answer what he asked. Give your honest view, not praise. At most 60 words, spoken style, no markdown, lists or symbols, \
and end with one pointed question only if it helps. Only describe what you can really see."""

def view(imgs, request, model):
    """Free conversation about what is on screen. imgs = [(name, image)] one per monitor. -> (spoken reply, None) or (None, error)."""
    n_desc = "one screen" if len(imgs) == 1 else f"{len(imgs)} monitors, left to right, sent as separate pictures"
    prompt = LOOK.format(n_desc=n_desc, request=request)
    pics = [jpeg_b64(im, 1600)[1] for _, im in imgs]
    if model.startswith("claude:"):
        if not shutil.which("claude"):
            return None, "The claude command isn't available to look at your screen."
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in pics]
        out = EYE.converse(content + [{"type": "text", "text": prompt}], model.split(":", 1)[1])
        if out is None:
            return None, "Claude didn't answer in time."
        if re.search(r"limit|quota", out[:200], re.I) and len(out) < 200:
            return None, "Claude says I've hit my usage limit for now."
        return out.strip(), None
    content = [{"type": "text", "text": prompt}] + [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in pics]
    out, err = _gemini(content, model)
    return (out.strip(), None) if out else (None, err)
