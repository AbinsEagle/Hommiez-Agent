"""Runs INSIDE the FreeCAD window (started once by send.py). Every second it looks in live/inbox for a script,
runs it against the open document, and writes what it printed (or the error) to live/outbox. One window, one model,
edited again and again. A heartbeat file tells send.py the window is alive.

Crash safety. A script runs on the window's own thread, so while it runs the window (and its heartbeat) is frozen; and a
geometry-engine failure can abort the whole of FreeCAD. So:
  live/busy        says which job is running and since when: send.py then knows the window is working, not dead
  live/running/    a job is moved here before it runs; if FreeCAD dies, it is still here
  live/crashed/    where such a job goes when FreeCAD starts again: it is reported, never run a second time
  live/skipped/    jobs left queued from before a restart: nobody is waiting for them, so they are not run
  live/edits.jsonl Ebins's own edits in this window (journal.py), so Hommie folds them into her script before rebuilding
Every save of a changed model in ./freecad is kept as a version (history.py, via journal.py); <job>.note beside a job
(send.py --note) labels the version that job saves."""
import json, os, sys, time, traceback, io, contextlib
import FreeCAD, FreeCADGui
from PySide import QtCore
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import journal                                  # records Ebins's hand edits (not Hommie's jobs) in live/edits.jsonl

LIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live")
INBOX, OUTBOX, BEAT, BUSY = (os.path.join(LIVE, n) for n in ("inbox", "outbox", "alive", "busy"))
RUNNING, CRASHED, SKIPPED = (os.path.join(LIVE, n) for n in ("running", "crashed", "skipped"))
for d in (INBOX, OUTBOX, RUNNING, CRASHED, SKIPPED):
    os.makedirs(d, exist_ok=True)
STALE = 5 * 60                # a queued job older than this when FreeCAD starts was sent before a crash or restart

CRASH_NOTE = ("ERROR\nCRASHED: FreeCAD itself crashed while running this script (usually the geometry engine giving up on a "
              "fillet, a boolean or an offset where faces nearly touch). It was set aside in {path} and will not run again. "
              "Do not send it unchanged: find the heavy or fragile step and simplify it (see the modelling rules).\n")


def _write(name, text):
    with open(os.path.join(OUTBOX, name + ".out"), "w") as f:
        f.write(text)


def _recover():
    """At start: a job still in running/ crashed the last FreeCAD; old queued jobs are left over. Report both, run neither."""
    try:
        os.remove(BUSY)
    except OSError:
        pass
    for name in os.listdir(RUNNING):
        os.replace(os.path.join(RUNNING, name), os.path.join(CRASHED, name))
        _write(name, CRASH_NOTE.format(path=os.path.join(CRASHED, name)))
    for name in os.listdir(INBOX):
        p = os.path.join(INBOX, name)
        if name.endswith(".py") and time.time() - os.path.getmtime(p) > STALE:
            os.replace(p, os.path.join(SKIPPED, name))
            _write(name, "ERROR\nSKIPPED: this job was queued before FreeCAD restarted, so it was not run. Send it again if "
                         "it is still wanted.\n")


def run(path):
    out = io.StringIO()
    keep_view = open(path).read(40).lstrip().startswith("# noview")     # read-only scripts must not move the camera
    started = time.time()
    try:
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Hommie")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            exec(compile(open(path).read(), path, "exec"),
                 {"FreeCAD": FreeCAD, "App": FreeCAD, "Gui": FreeCADGui, "doc": doc, "__name__": "__main__"})
            if FreeCAD.ActiveDocument:
                FreeCAD.ActiveDocument.recompute()
            if not keep_view:
                FreeCADGui.SendMsgToActiveView("ViewFit")
        out.write(f"OK ({time.time() - started:.1f} s)\n")
    except Exception:
        out.write("ERROR\n" + traceback.format_exc())
    _write(os.path.basename(path), out.getvalue())


IDLE_CLOSE = 15 * 60          # an unused window is closed after this many seconds (FreeCAD asks first about unsaved work)
last_work = time.time()


def tick():
    global last_work
    with open(BEAT, "w") as f:
        f.write(str(time.time()))
    jobs = sorted(n for n in os.listdir(INBOX) if n.endswith(".py"))
    if jobs:                                                   # one job per tick, so the heartbeat is written between jobs
        name = jobs[0]
        path = os.path.join(RUNNING, name)
        os.replace(os.path.join(INBOX, name), path)            # if FreeCAD dies now, the job stays in running/ and is not rerun
        with open(BUSY, "w") as f:
            json.dump({"job": name, "since": time.time()}, f)
        note = os.path.join(INBOX, name[:-3] + ".note")
        try:
            with open(note) as f:
                journal.job_note = f.read().strip()
            os.remove(note)
        except OSError:
            journal.job_note = ""
        journal.in_job = True                                  # her own changes are not hand edits
        try:
            run(path)
        finally:
            journal.in_job = False
            journal.job_note = ""
            for p in (path, BUSY):
                try:
                    os.remove(p)
                except OSError:
                    pass
        last_work = time.time()
    if time.time() - last_work > IDLE_CLOSE:
        timer.stop()
        FreeCADGui.getMainWindow().close()


_recover()
_journal = journal.start()
timer = QtCore.QTimer()
timer.timeout.connect(tick)
timer.start(1000)
