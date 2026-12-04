#!/usr/bin/python3
"""Open Hommie's main window, once: if it is already open it is brought to the front, otherwise it opens as an app-style
window on the right edge of the screen: full height, a quarter of the width. Usage: hommie_window.py URL
The window lives in its own browser profile, so "is it open?" is just "is that profile's browser running?".
KDE Wayland has no way to place a window from outside, so a short KWin script does the placing and the raising."""
import os, shutil, subprocess, sys, tempfile, time

PROFILE = os.path.expanduser("~/.config/hommie-window")
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "brave")
GDBUS = ["gdbus", "call", "--session", "--dest", "org.kde.KWin"]

RAISE = 'for (const w of workspace.windowList()) if (String(w.caption).startsWith("Hommie")) { w.minimized = false; workspace.activeWindow = w; }'
PLACE = """
function place(w) {
  if (!String(w.caption).startsWith("Hommie") || w.hommiePlaced) return;
  w.hommiePlaced = true;
  const a = workspace.clientArea(KWin.MaximizeArea, w);
  w.frameGeometry = {x: a.x + a.width * 3 / 4, y: a.y, width: a.width / 4, height: a.height};
}
function watch(w) { place(w); w.captionChanged.connect(() => place(w)); }
workspace.windowAdded.connect(watch);
"""

def kwin_script(code, name, keep=0):
    """Run a KWin script; keep > 0 leaves it loaded that many seconds (to catch a window that has not appeared yet)."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(code)
    try:
        out = subprocess.run(GDBUS + ["--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.loadScript", f.name, name],
                             capture_output=True, text=True, timeout=5).stdout
        num = "".join(c for c in out if c.isdigit())
        if num:
            subprocess.run(GDBUS + ["--object-path", f"/Scripting/Script{num}", "--method", "org.kde.kwin.Script.run"],
                           capture_output=True, timeout=5)
        time.sleep(keep)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        subprocess.run(GDBUS + ["--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", name],
                       capture_output=True, timeout=5)
        os.unlink(f.name)

def is_open():
    """True if a browser is running with this profile. Looks at each process's own first words, not at any text that happens to contain
    the profile path (the assistant's command line lists allowed commands, and that text matched the old pgrep and made the window think it was open)."""
    flag = f"--user-data-dir={PROFILE}"
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        toks = b" ".join(argv).split()                      # Chromium rewrites its title into one string, so split on spaces as well
        if toks and os.path.basename(toks[0].decode(errors="ignore")) in ("chromium-browser", "chromium", "chrome", "google-chrome", "brave", "brave-browser") \
                and flag.encode() in toks[1:] and not any(t.startswith(b"--type=") for t in toks):
            return True
    return False

def main(url):
    if is_open():
        kwin_script(RAISE, "hommie-raise")
        return
    for exe in BROWSERS:
        path = shutil.which(exe)
        if path:
            subprocess.Popen([path, f"--user-data-dir={PROFILE}", "--no-first-run", f"--app={url}", "--window-size=480,1000"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            kwin_script(PLACE, "hommie-place", keep=12)
            return
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/")
