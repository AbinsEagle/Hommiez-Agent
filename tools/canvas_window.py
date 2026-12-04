#!/usr/bin/python3
"""Open Hommie's Canvas window (the second window, for what Hommie shows: concept models, drawings, tables). Usage: canvas_window.py URL
Its own browser profile, so "is it open?" is "is that profile's browser running?". Opens large, centred by the window manager."""
import os, shutil, subprocess, sys

PROFILE = os.path.expanduser("~/.config/hommie-canvas")
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "brave")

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
        return
    for exe in BROWSERS:
        path = shutil.which(exe)
        if path:
            subprocess.Popen([path, f"--user-data-dir={PROFILE}", "--no-first-run", f"--app={url}", "--window-size=1100,800"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

main(sys.argv[1])
