# Hommie (voice assistant)

Run: `jarvis.py` (hands-free, "Hey Hommie ...") · `jarvis.py --type` (keyboard) · `jarvis.py --plugins` (what loaded)
Desktop icons: "Hommie" (window + hands-free, same as `jarvis.py --ui`) and "Hommie (typing mode)".
Web UI: http://127.0.0.1:8765 whenever Hommie runs (plugins/ui_web.py; delete it to remove the UI).

## Setup (Linux with PipeWire)
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# put the voice models in voices/ (see voices/README.md)
# needs: the `claude` CLI logged in (claude.ai login, no API key), pw-record/pw-play (PipeWire)
# optional: Groq / Gemini keys, see "Choosing the brain" below
./jarvis.py --plugins   # check what loaded
./jarvis.py --ui        # hands-free + web window
```
Natural voice (optional): `plugins/tts_pocket.py` runs Pocket TTS in its own Python (torch is big, so it is not in the main venv):
`python3 -m venv ~/tts-trial/.venv && ~/tts-trial/.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu pocket-tts soundfile`.
Until it has loaded (about a minute) or if it fails, Kokoro speaks. Set `tts_pocket.voice` to a .wav path to clone a voice.

Only one Hommie can run at a time (a lock stops a second copy). Logs go to `logs/hommie.log`.
`audio_aec.py` starts a private echo canceller (`aec/echo-cancel.conf`) so she can hear you while she talks; delete it to turn that off.
Settings are saved to `settings.json` (created on first change, not in git).

## Everything is a plugin
`hommie/core.py` only loads plugins and routes events. Every feature is one file in `plugins/`:

| file | feature | delete it and... |
|---|---|---|
| brain_claude | Claude (your claude.ai login) as a brain, with file/shell tools | Claude is no longer an option |
| brain_router | the Brain switch: Claude / Groq / Gemini from a dropdown or by voice; Groq and Gemini get the same tools via `hommie/agent_tools.py` | Claude alone answers again |
| tts_kokoro / tts_piper / tts_espeak | voices, best one that works is used | next voice takes over |
| stt_whisper | microphone + speech recognition | no voice input; `--type` still works |
| mode_wake / mode_typed | hands-free / keyboard front ends | that mode disappears |
| persona_hommie | personality | she loses her personality prompt |
| proj_workspace / proj_firmware | folders and tools Claude may use | Claude loses access to them |
| cmd_session | "goodbye", "shut down Hommie" | those commands vanish |
| console | prints the conversation | silent terminal |
| brain_wiki | your restructured knowledge base (`~/AbinsAI/Brain`) as her memory: searches it on every question | she stops consulting your notes |
| obsidian | reads/searches your Obsidian vault, writes only to `Hommie/` ("note that ...") | Hommie stops knowing about Obsidian |
| audio_aec | echo-free mic + interrupting her (barge-in) | she can't hear you while talking |
| ui_web | web UI: orb, chat, settings panel, plugin toggles (`--ui`) | no UI; everything else unchanged |
| guide | screen guide: highlights the next thing to click in any app (see below) | no screen guide |
| sketch | annotate the screen with pins, arrows, boxes, circles, lines, splines, free drawing and text (see below) | no annotation |
| mascot | the desktop character; double-click it for the main window (see below) | no character |
| browser | Hommie drives a real browser in its own profile: open, read, click, type (see "Modules" below) | no browser control |

## Modules (switch parts on and off to save memory)
Some plugins are **lazy modules**: Browser, Annotate, Screen guide, Character, FreeCAD and Remote access. They are off until needed and
use no memory while off. Switch them with the chips above the chat box (click to toggle; a green chip shows the memory it uses), or just
ask: "open the browser", "annotate", "start remote access" wake the module and then carry out what you said. A chip you leave on by hand
starts with Hommie next time. Making a plugin lazy is three lines: `LAZY = True`, `LABEL = "Name"`, `TRIGGERS = [regex, ...]`; its
`teardown(ctx)` must stop anything it started, and `SWITCH_OFF(ctx)` (optional) runs only when switched off by hand.
Natural voice and the listening model are switched in Settings, Models (that panel already frees the voice worker's memory).

**Browser**: `plugins/browser.py` starts Brave with a private profile (`~/.config/hommie-browser`, no saved logins) and a debugging port
on 127.0.0.1; Claude, Groq and Gemini call `tools/browser_cli.py` (open, search, read, click N, type N text, press, scroll, back, tabs,
shot). Rules enforced in the plugin: page text is marked untrusted; risky clicks (buy, pay, send, delete, sign in, submit...) and Enter in
login/checkout forms are confirmed out loud or with the Allow button; passwords are never typed; the "Never open" setting blocks mail,
banks and password managers; "stop browsing" halts at once; it switches itself off after the idle time (Settings, Browser).
Anything you log in to in that profile stays there until you clear it.

## Choosing the brain (Claude, Groq, Gemini)
Pick who answers in the web UI: Settings, **Brain**, **Who answers**. Or say or type it:
`use Groq` · `use Gemini` · `use Claude` · `use the smart model` · `use the fast model` · `which brain are you using`.
The choice is saved in `settings.json` (`brain_router.choice`).

| choice | good for | notes |
|---|---|---|
| Claude Haiku / Sonnet | the best at code and reasoning; uses your claude.ai quota | needs the `claude` CLI logged in |
| Groq gpt-oss 20B / 120B | fast (about 1 s), free tier, the dependable everyday pick | free tier rate-limits bursts of tool calls (HTTP 429) |
| Gemini 3.5 Flash / Pro | backup | free tier returns 429/503 often and is slow with tools; Pro has no free quota |

Groq and Gemini act like Claude: they read, search and edit files, run shell commands and search your Brain
(`hommie/agent_tools.py`), under the same rules. Reads and edits in the working folders are automatic; shell commands
run unasked only if they are simple and on the allow list (`brain_claude.base_allow` + `ctx.allow()`); anything else is
confirmed out loud; folders denied with `ctx.deny()` (the Brain, the Obsidian vault) stay read-only; and secret files
(`.bashrc`, `.ssh`, `.env`, `auth.json`...) are never read, because their text is sent to a third-party API.

### Add the API keys
1. Get a free key: Groq at https://console.groq.com/keys, Gemini at https://aistudio.google.com/apikey.
2. Put it in your shell config, typed yourself so it never lands in git or a chat. In Claude Code use the `!` prefix:
   ```
   echo 'export GROQ_API_KEY=your_key_here' >> ~/.bashrc
   echo 'export GEMINI_API_KEY=your_key_here' >> ~/.bashrc
   ```
3. Restart Hommie. The plugin reads `GROQ_API_KEY` / `GEMINI_API_KEY` from the environment, and if they are not there
   (the desktop icon does not load `.bashrc`) from the `export` lines in `~/.bashrc`. Keys are never stored in this repo.
If a key is missing, Hommie says so out loud and does not fall back to Claude by itself (so it never spends your quota unasked).

### Add a model or another provider
Both are edits in `plugins/brain_router.py`, nothing else:
- **A new model for an existing provider:** add a line to `CHOICES`, `("groq:<model id>", "Label shown in the dropdown")`.
  Model ids come from `opencode models groq` / `opencode models google`, or the provider's models page.
- **A new provider** (anything with an OpenAI-compatible chat API, e.g. OpenRouter, Together, Mistral): add an entry to `APIS`
  (`name: (chat-completions URL, ENV_VAR_NAME, "Name to say aloud")`), add its models to `CHOICES` as `"name:<model id>"`,
  put the key in `~/.bashrc`, and add the name to the `use X` regex in `setup()` so "use X" works by voice.
  The model must support tool calling for the file/shell abilities to work.
The dropdown is built from `CHOICES`, so it updates by itself. Delete `brain_router.py` to go back to Claude alone.

For coding in a plain terminal (not Hommie), [opencode](https://opencode.ai) reads the same two keys; `opencode -m groq/openai/gpt-oss-120b`
or `opencode -m google/gemini-3.5-flash`, and `/models` switches inside it.

## Screen guide (learn any program, one click at a time)
Say "guide me to add a fillet", "show me where the extrude tool is", "walk me through exporting an STL" or "highlight the save icon".
Hommie looks at your screen, draws an amber box and a numbered label on the one control to use next, glides a ghost cursor
to it (an overlay, so it never steals clicks) and says the step aloud. Then you just use the app:
- It does not listen to the mouse. While a step shows, it takes a cheap screenshot about once a second; when the picture changes
  and settles (a menu, submenu or dialog opened, a tab switched) it asks the vision model for the next step, with the goal and the
  steps so far, so it points *inside* the submenu that just appeared, or says "That's not it" and shows the way back.
- Changes inside one control (a checkbox) can't be seen: say "next" or "done". Also "repeat" and "stop the guide".
- Who looks at the screen: Settings, **Screen guide**: Claude Sonnet (default, accurate, about 5-10 s per step, uses your Claude
  quota), Claude Haiku (cheaper), or Gemini Flash (free tier is only about 20 requests a day). Groq has no vision model that points well.
- Privacy: a screenshot is sent to the chosen model only for each step of a guide you asked for, never in the background; Hommie says
  "looking at your screen" first. Screenshots are kept in the runtime tmpfs and deleted straight away.
- Needs: KDE `spectacle`, the *system* `python3` with GTK3 (`tools/overlay.py`, run through XWayland because KDE Wayland blocks normal
  always-on-top windows), Pillow in the venv (`pip install pillow`), and the `claude` CLI (or `GEMINI_API_KEY`).
- Not done: moving the real mouse pointer (needs `ydotool` + membership of the `input` group; the ghost cursor shows the way instead).

## The window, the orb and the character
- **Main window:** double-click the desktop character (a single click does nothing; dragging moves it). `tools/hommie_window.py` opens the web UI
  as an app-style Chromium/Brave window in its own profile (`~/.config/hommie-window`), full screen height and a quarter of the screen width on the
  right edge (a short KWin script places it, because KDE Wayland won't let an app place its own window). If the window is already open it is raised,
  never duplicated. Closing the window quits Hommie when she was started from the icon.
- **The orb:** the state indicator in the web UI is a glowing ring with an eye. Idle: it breathes. Listening: the ring swells and ripples with your voice.
  Thinking: a bright arc circles it. Speaking: it pulses. It follows reduced-motion settings.
- **Stop:** while she speaks a **Stop** button appears under the orb (clicking the orb does the same). It cuts her off like talking over her does
  (`/api/stop` in `plugins/ui_web.py`). It does not cancel a reply she is still thinking about.
- **Icon:** `assets/icon/hommie.svg` (a ring with a kitchen stool) is the launcher icon (`Icon=hommie` in the two `.desktop` files, installed into
  `~/.local/share/icons/hicolor`) and the window favicon. `assets/` is not in git, so copy it with the project.

## Annotate the screen (sketch)
Say "annotate" / "mark this up" or press Annotate. Hommie freezes the screen; draw on it, type what should change, press Submit, and she reads the open
FreeCAD model and edits the model script to match. Tools: Pin (numbered, with a note), Arrow, Box, Circle, Line, **Spline**, Draw, Text.
- **Spline:** click to place points; a smooth curve passes through them and previews to the pointer. Double-click or Enter finishes it, Esc drops it,
  Ctrl+Z takes back the last point. Submit or switching tool finishes a curve in progress. Hommie receives the points in order (`through`) and treats it
  as a curved edge or profile. She can only fit a curve through those points if the model script has a spline or sketch feature to change.
- Needs KDE `spectacle`, the system `python3` with GTK3 (`tools/sketch.py`), Pillow in the venv. The screenshot goes to the brain only after Submit.

## Listening (speech to text)
`plugins/stt_whisper.py` keeps one microphone stream open, cuts it into phrases by loudness and transcribes each phrase locally with faster-whisper.
Settings (`stt_whisper` in `settings.json`, or Settings, **Listening**): `model` (`tiny.en` fast, `base.en`, `small.en` accurate), `beam` (decode
effort, default 4; 1 is fastest and least accurate), `threads` (default 4), `end_silence` (pause that ends a sentence), `barge_in` and `barge_gate`.
- Accuracy: the prompt and `hotwords` list your words (Hommie, Hommiez, FreeCAD, Abins). Add yours in `transcribe()`. The model loads and runs a
  one-second warm-up first so the first phrase is not slow.
- Slow transcription means a busy CPU (the log line `timing: transcribed ...` shows it). Wait for VS Code/Pylance indexing to finish, or use `base.en`.
- Talking over her only works if the mic is loud enough: the mic input volume must be high (aim for 80-100%, `wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.9`)
  and `audio_aec` must be running. The log line `no barge-in: mic level ... gate ...` shows why it did not trigger: your voice has to cross the gate.

## Add a feature
Copy `plugins/_example.py` to `plugins/cmd_whatever.py` and edit. No other file changes.
A plugin can add controls to the UI settings panel (a module-level `UI = [...]` list, see tts_kokoro.py), voice commands, a voice/brain/mode, event listeners (a UI is just a plugin that listens),
folders and tools for Claude, and its own saved settings.

## Remove or pause a feature
Delete the file, or rename it with a leading `_`, or set `{"plugins": {"name": false}}` in `settings.json`.
A plugin that fails to import, set up, or is missing a dependency is skipped; the rest keep running.

Settings live in `settings.json` (created on first change), one section per plugin.
Backup of the old single-file version: `backup/`.

## The Brain (knowledge base)
`tools/build_brain.py` rebuilds `~/AbinsAI/Brain` from the markdown under `~/AbinsAI` (read-only on the sources, ~10 s, no model):
one note per conversation (full text kept), topic hubs, tags, related links, a search index, and provenance of every copy.
`tools/summarize_topics.py` asks Claude for the short overview at the top of each topic hub (titles + first questions only,
phone numbers/emails/IDs redacted). Re-run build after adding notes; summaries are kept in `Brain/_meta/summaries.json`.
