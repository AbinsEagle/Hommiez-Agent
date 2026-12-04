#!/usr/bin/env python3
"""pipeline.py <project dir> <command>: the design pipeline of one project, kept in <project dir>/pipeline.json so every
handoff is a file you can open. Hommie's window draws it as a lane. Commands:
  start "<title>"                       open a pipeline (refused while another is open: finish or drop it first)
  stage <id> <state> "<one line>"       state: waiting | working | done | blocked   (ids: brief look concept spec cad check show)
  next "<the one thing Ebins does next>"
  park "<side idea>"                    a new idea waits here until the open pipeline ships
  drop                                  close the open pipeline without shipping
  show                                  print it"""
import json, os, sys, time

STAGES = ["brief", "look", "concept", "spec", "cad", "check", "show"]
STATES = ["waiting", "working", "done", "blocked"]

def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def save(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, path)

def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    path, cmd, args = os.path.join(argv[1], "pipeline.json"), argv[2], argv[3:]
    d, now = load(path), time.time()
    if cmd == "start":
        if d.get("open"):
            sys.exit(f"ERROR: '{d.get('title')}' is still open. Ask Ebins to finish it or drop it first; park the new idea instead.")
        d = {"open": True, "title": args[0] if args else "Untitled", "started": now, "parked": d.get("parked", []), "next": "",
             "stages": {s: {"state": "waiting", "note": "", "ts": now} for s in STAGES}}
        d["stages"]["brief"]["state"] = "working"
    elif not d.get("open") and cmd not in ("park", "show"):
        sys.exit("ERROR: no open pipeline. Start one first.")
    elif cmd == "stage":
        if len(args) < 2 or args[0] not in STAGES or args[1] not in STATES:
            sys.exit("ERROR: stage <%s> <%s> \"note\"" % ("|".join(STAGES), "|".join(STATES)))
        d["stages"][args[0]] = {"state": args[1], "note": args[2] if len(args) > 2 else "", "ts": now}
        if all(v["state"] == "done" for v in d["stages"].values()):
            d["open"] = False
            d["shipped"] = now
    elif cmd == "next":
        d["next"], d["next_ts"] = args[0] if args else "", now
    elif cmd == "park":
        d.setdefault("parked", []).append(args[0] if args else "")
    elif cmd == "drop":
        d["open"] = False
    elif cmd != "show":
        sys.exit(__doc__)
    if cmd != "show":
        save(path, d)
    print(json.dumps(d, indent=1) if cmd == "show" else "ok")

main(sys.argv)
