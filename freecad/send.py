#!/usr/bin/env python3
"""send.py <script.py>: run a FreeCAD script in the ONE open FreeCAD window (starting it first if needed), print the result.
Inside the script `doc` is the open document, plus FreeCAD, App and Gui. Exit code 1 if the script raised."""
import os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(HERE, "live")
INBOX, OUTBOX, BEAT = (os.path.join(LIVE, n) for n in ("inbox", "outbox", "alive"))

def alive():
    try:
        return time.time() - float(open(BEAT).read()) < 5
    except (OSError, ValueError):
        return False

def wait(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.3)
    return False

def flatpak_run():
    """How to start the Flatpak: a user install (needs no admin rights, can be kept up to date alone) if there is one."""
    try:
        user = subprocess.run(["flatpak", "info", "--user", "org.freecad.FreeCAD"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        user = False
    return ["flatpak", "run", "--user"] if user else ["flatpak", "run"]

def qt_problem():
    """'' if FreeCAD's Qt libraries load, else a one-line reason. A Flatpak update can leave the app's PySide6 and the
    KDE runtime on different Qt versions; FreeCAD then opens but its bridge (and every addon) cannot start."""
    try:
        r = subprocess.run(flatpak_run() + ["--command=sh", "org.freecad.FreeCAD", "-c",
                            "python3 -c 'import PySide6.QtCore' 2>&1 | tail -1"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    last = r.stdout.strip()
    if "Qt_6_PRIVATE_API" in last or "undefined symbol" in last:
        need = re.search(r"QtPrivate_(\d+)_(\d+)_(\d+)", last)
        need = ".".join(need.groups()) if need else "a different version"
        try:                                               # the Qt that the runtime actually ships
            have = subprocess.run(flatpak_run() + ["--command=sh", "org.freecad.FreeCAD", "-c",
                                   "ls /usr/lib/x86_64-linux-gnu/libQt6Core.so.6.*"], capture_output=True, text=True, timeout=60).stdout
            have = (re.search(r"so\.(6\.\d+\.\d+)", have) or [None, "unknown"])[1]
        except (OSError, subprocess.TimeoutExpired):
            have = "unknown"
        return (f"FreeCAD's Flatpak is broken: FreeCAD needs Qt {need} but its runtime has Qt {have}, so the bridge cannot "
                "start. Fix: run 'sudo flatpak update' so FreeCAD and the runtime update together (if a runtime is pinned with "
                "'flatpak mask', remove that first). Do not retry until that is done.")
    if last.startswith("ImportError"):
        return "FreeCAD's Qt libraries do not load: " + last[:200]
    return ""

def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit("usage: send.py <script.py>")
    for d in (INBOX, OUTBOX):
        os.makedirs(d, exist_ok=True)
    if not alive():
        problem = qt_problem()
        if problem:
            sys.exit("ERROR: " + problem)
        print("starting FreeCAD...")
        subprocess.Popen(flatpak_run() + ["org.freecad.FreeCAD", os.path.join(HERE, "hommie_bridge.py")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        if not wait(alive, 90):
            sys.exit("ERROR: FreeCAD did not connect in 90 seconds. " + (qt_problem() or "Close any FreeCAD window that was opened by hand and try once more."))
    name = "%d.py" % (time.time() * 1000)
    tmp = os.path.join(INBOX, name + ".tmp")
    with open(sys.argv[1]) as src, open(tmp, "w") as dst:
        dst.write(src.read())
    os.replace(tmp, os.path.join(INBOX, name))
    out = os.path.join(OUTBOX, name + ".out")
    if not wait(lambda: os.path.exists(out), 60):
        sys.exit("FreeCAD did not answer in 60 seconds (is a dialog open in the window?)")
    text = open(out).read()
    os.remove(out)
    print(text, end="")
    sys.exit(1 if "ERROR" in text.splitlines() else 0)

main()
