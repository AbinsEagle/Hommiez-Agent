#!/usr/bin/env python3
"""send.py [--note "what this changes"] <script.py>: run a FreeCAD script in the ONE open FreeCAD window (starting it first if needed), print the result.
Inside the script `doc` is the open document, plus FreeCAD, App and Gui.
Exit codes: 0 done, 1 the script raised or crashed FreeCAD (it is then set aside, never rerun), 4 still running or busy:
FreeCAD freezes while a long job runs, so that is not a dead window. Keep waiting with: send.py --wait <job>.
--note labels the version kept when the script saves the model (history.py), e.g. --note "lid 2 mm thinner"."""
import json, os, re, subprocess, sys, time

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

RUNNING, CRASHED, BUSY = (os.path.join(LIVE, n) for n in ("running", "crashed", "busy"))
WAIT = 100            # seconds one call waits for a result (the caller's own command timeout is about two minutes)

def running():
    """True if a FreeCAD Flatpak is running at all, frozen or not (the heartbeat stops while a long job runs)."""
    try:
        r = subprocess.run(["flatpak", "ps", "--columns=application"], capture_output=True, text=True, timeout=20)
        return "org.freecad.FreeCAD" in r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return alive()

def busy():
    """(job, seconds running) while the window is working on a job, else None."""
    try:
        with open(BUSY) as f:
            b = json.load(f)
        return b["job"], time.time() - b["since"]
    except (OSError, ValueError, KeyError):
        return None

def collect(name):
    """Wait up to WAIT seconds for job `name`: print its result and exit, or say it is still running, or that it crashed FreeCAD."""
    out = os.path.join(OUTBOX, name + ".out")
    end = time.time() + WAIT
    while time.time() < end:
        if os.path.exists(out):
            text = open(out).read()
            os.remove(out)
            print(text, end="")
            sys.exit(1 if text.startswith("ERROR") or "ERROR" in text.splitlines() else 0)
        job = os.path.join(RUNNING, name)
        if os.path.exists(job) and not alive() and not running():     # the job was running and FreeCAD is gone: it crashed
            os.makedirs(CRASHED, exist_ok=True)
            os.replace(job, os.path.join(CRASHED, name))
            try:
                os.remove(BUSY)
            except OSError:
                pass
            print("ERROR\nCRASHED: FreeCAD itself crashed while running this script (usually the geometry engine giving up on a "
                  "fillet, a boolean or an offset where faces nearly touch). It was set aside in "
                  f"{os.path.join(CRASHED, name)} and will not run again. Do not send it unchanged: find the heavy or fragile "
                  "step and simplify it (see the modelling rules). Starting FreeCAD again is safe.")
            sys.exit(1)
        if not os.path.exists(job) and not os.path.exists(os.path.join(INBOX, name)) and not os.path.exists(out):
            time.sleep(0.5)
            if not os.path.exists(out):
                print(f"ERROR\nJob {name} is not queued, running or finished (already collected, or never sent).")
                sys.exit(1)
        time.sleep(0.5)
    b = busy()
    state = (f"running for {b[1]:.0f} s" if b and b[0] == name else "queued behind another job" if os.path.exists(os.path.join(INBOX, name))
             else "still running")
    print(f"STILL RUNNING: job {name} is {state}. FreeCAD is busy, not dead: do not send the script again and do not "
          f"start or kill FreeCAD. Keep waiting with: python3 {os.path.abspath(__file__)} --wait {name}")
    sys.exit(4)

def main():
    for d in (INBOX, OUTBOX):
        os.makedirs(d, exist_ok=True)
    if len(sys.argv) == 3 and sys.argv[1] == "--wait":
        collect(os.path.basename(sys.argv[2]))
    note = ""
    if len(sys.argv) == 4 and sys.argv[1] == "--note":
        note = sys.argv[2].strip()[:200]
        del sys.argv[1:3]
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit('usage: send.py [--note "what it changes"] <script.py>   or   send.py --wait <job>')
    b = busy()
    if b and running():
        print(f"BUSY: FreeCAD is still working on job {b[0]} ({b[1]:.0f} s so far). Wait for it first with: "
              f"python3 {os.path.abspath(__file__)} --wait {b[0]}   Do not start or kill FreeCAD.")
        sys.exit(4)
    if not alive():
        if running():                                          # open but not answering yet (starting, or a dialog is open)
            if not wait(alive, 60):
                sys.exit("ERROR: FreeCAD is open but its Hommie link is not answering (a dialog may be open, or it was opened "
                         "by hand without the link). Ask Ebins to close FreeCAD; do not start another copy.")
        else:
            problem = qt_problem()
            if problem:
                sys.exit("ERROR: " + problem)
            print("starting FreeCAD...")
            subprocess.Popen(flatpak_run() + ["org.freecad.FreeCAD", os.path.join(HERE, "hommie_bridge.py")],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            if not wait(alive, 90):
                sys.exit("ERROR: FreeCAD did not connect in 90 seconds. " + (qt_problem() or "Close any FreeCAD window that was opened by hand and try once more."))
    name = "%d.py" % (time.time() * 1000)
    if note:                                                   # written before the job, so the bridge finds it with it
        with open(os.path.join(INBOX, name[:-3] + ".note"), "w") as f:
            f.write(note)
    tmp = os.path.join(INBOX, name + ".tmp")
    with open(sys.argv[1]) as src, open(tmp, "w") as dst:
        dst.write(src.read())
    os.replace(tmp, os.path.join(INBOX, name))
    print(f"job {name}")
    collect(name)

main()
