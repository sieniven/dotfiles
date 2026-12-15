#!/usr/bin/env python3
"""Read the hooks' decision log: what each check did, and which stayed quiet.

    gate_log.py                  per-check counts for the last 7 days
    gate_log.py --days 30        a longer window
    gate_log.py --check ID       the lines of one check (or one hook), newest last
    gate_log.py --json           the counts as JSON

Columns: `acted` is a deny, ask or block that took effect; `would` is what a
check in observe mode would have done; `let-through` is a Stop block still
open when the gate let the turn end on its second try.

How to read it:
  a line under `would`      a real catch (promote the check with
                            CLAUDE_HOOKS_ENFORCE=<id>) or a false alarm (fix the
                            check's pattern first)
  a let-through             a step Claude could not do even when told: fix the
                            step (the runner, the instruction), not the gate
  a check quiet for weeks   put it in CLAUDE_HOOKS_OBSERVE; if it stays quiet
                            there, the model no longer needs it

The log is `gate.jsonl` under the hooks' state directory
(CLAUDE_HOOK_STATE_DIR, default ~/.local/state/claude-hooks), with the
previous file kept as `gate.jsonl.1`. Reads only; never changes a hook.
"""

import argparse
import collections
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "hooks"))
from _common import CHECKS, gate_log_path, mode  # noqa: E402

ACTED = ("deny", "ask", "block")
WOULD = ("would-deny", "would-ask", "would-block")


def read(path, since):
    entries = []
    for part in (path + ".1", path):
        try:
            with open(part, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict) and e.get("check") and str(e.get("ts", "")) >= since:
                        entries.append(e)
        except OSError:
            continue
    return sorted(entries, key=lambda e: str(e.get("ts", "")))


def summarize(entries):
    rows = collections.OrderedDict((c, {"acted": 0, "would": 0, "let-through": 0, "last": ""}) for c in CHECKS)
    for e in entries:
        row = rows.setdefault(e["check"], {"acted": 0, "would": 0, "let-through": 0, "last": ""})
        outcome = e.get("outcome")
        key = "acted" if outcome in ACTED else "would" if outcome in WOULD else "let-through" if outcome == "let-through" else None
        if key:
            row[key] += 1
            row["last"] = max(row["last"], str(e.get("ts", ""))[:10])
    for check, row in rows.items():
        row["mode"] = mode(check)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--check", help="list the lines of one check id (or of a whole hook id)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    path = gate_log_path()
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = read(path, since)

    if args.check:
        for e in entries:
            if e["check"] == args.check or e["check"].split(":", 1)[0] == args.check:
                print("%s  %-11s %-24s %s  %s" % (
                    e.get("ts", ""), e.get("outcome", ""), e["check"], os.path.basename(e.get("cwd") or "") or "-", e.get("detail", "")))
        return 0

    rows = summarize(entries)
    if args.json:
        print(json.dumps({"days": args.days, "lines": len(entries), "log": path, "checks": rows}, indent=2))
        return 0

    print("gate log: last %d day(s), %d line(s), %s" % (args.days, len(entries), path))
    print("%-28s %-8s %6s %6s %12s  %s" % ("check", "mode", "acted", "would", "let-through", "last"))
    quiet = []
    for check, row in rows.items():
        if not (row["acted"] or row["would"] or row["let-through"]):
            quiet.append(check)
            continue
        print("%-28s %-8s %6d %6d %12d  %s" % (check, row["mode"], row["acted"], row["would"], row["let-through"], row["last"]))
    if quiet:
        print("quiet: " + ", ".join(quiet))
    return 0


if __name__ == "__main__":
    sys.exit(main())
