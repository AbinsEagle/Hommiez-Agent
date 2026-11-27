#!/usr/bin/env python3
"""Thin client for Hommie's browser module. Hommie's brains call this through their shell tool:

    python3 tools/browser_cli.py open https://example.com
    python3 tools/browser_cli.py search best pizza dough recipe
    python3 tools/browser_cli.py read | click 7 | type 3 some text [--enter] | press Enter | scroll down | back
    python3 tools/browser_cli.py tabs | tab 2 | newtab https://example.com | closetab | shot | wait 2

It only talks to the browser plugin running inside Hommie (127.0.0.1, with a token kept in
~/.config/hommie-browser/endpoint, readable by you only). All the rules (asking you before risky clicks, blocked sites,
the stop switch) live in that plugin, not here. Standard library only."""
import json, os, sys, urllib.request

ENDPOINT = os.path.expanduser("~/.config/hommie-browser/endpoint")

def main(argv):
    if not argv:
        print(__doc__)
        return 2
    try:
        with open(ENDPOINT) as f:
            ep = json.load(f)
    except (OSError, ValueError):
        print("The browser module is off. Ask the user to switch the Browser chip on (or say 'open the browser').")
        return 1
    body = json.dumps({"cmd": argv[0], "args": argv[1:]}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{ep['port']}/act", body,
                                 {"Content-Type": "application/json", "X-Hommie-Browser": ep["token"]})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            print(json.load(r).get("text", ""))
        return 0
    except Exception as e:
        print(f"The browser module did not answer ({e}). It may have been switched off.")
        return 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
