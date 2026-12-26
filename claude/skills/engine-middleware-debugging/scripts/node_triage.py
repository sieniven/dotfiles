#!/usr/bin/env python3
"""Triage an engine-middleware node's stderr log against the signature tables.

Reads, never writes. Python 3.8+ standard library only.

  triage LOG...        split the log into runs, and for each: what binary and
                       version ran, the state timeline, how it ended, every
                       signature that matched (faults first), the warn and
                       error lines no signature covers, and what an info-level
                       log cannot show. Run this first.
  signatures           print signature rows: --area eng, --id ID, --grep RX
  check --repo PATH    verify every signature against a checkout's call sites,
                       every table row parses, and the stamped version is the
                       checkout's (needs log_catalog.py beside this file)

The signatures are the tables in ../references/signatures-*.md, true of the
engine-middleware version ../SKILL.md states. A finding is a line that matched
a row, not a diagnosis: read the row's `next check`.
"""
import argparse
import glob
import os
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.realpath(__file__))
REFS = os.path.join(os.path.dirname(HERE), "references")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PREFIX = re.compile(r"^(?:[\w.-]+\s+\|\s|[A-Z][a-z]{2}\s+\d+\s[\d:]{8}\s\S+\s[^\s:]+:\s)")
LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}T[\d:.]+Z)\s+(TRACE|DEBUG|INFO|WARN|ERROR)\s+((?:[\w-]+\{[^}]*\}:\s*)*)([\w:]+):\s(.*)$")
FIELD = re.compile(r'(?:^|\s)([A-Za-z_][\w.]*)=("(?:[^"\\]|\\.)*"|\S+)')
EDGE = re.compile(r"^(Ready|Running|Stopping|Resuming) -> (Ready|Running|Stopping|Resuming)\b")
SKILL = os.path.join(os.path.dirname(HERE), "SKILL.md")
STAMP = re.compile(r"The tables are true of engine-middleware `(\d+\.\d+\.\d+[^`]*)`")
SEMVER = re.compile(r"\d+\.\d+\.\d+")
ROW_ID = re.compile(r"^[a-z]+-[a-z0-9-]+$")
FAULT_LINE = re.compile(r"pid \d+ fault: (SIGSEGV|SIGBUS|SIGILL|SIGFPE|SIGABRT) at 0x[0-9a-f]+")
EXITS = ("config load failed", "strategy methods refused", "connectivity could not be", "build failed", "store init failed", "store carry", "the store carry could not be printed", "live clock unavailable", "launch refused", "launch failed error=", "failed to start node", "engine failed", "engine terminated abnormally")
RUST_PANIC = re.compile(r"^thread '.*' (?:\(\d+\) )?panicked at ")
ORDER = {"fault": 0, "degraded": 1, "edge": 2, "benign": 3}
LEVELS = {"TRACE": 0, "DEBUG": 1, "INFO": 2, "WARN": 3, "ERROR": 4}
BANNER = "starting engine"
CLEAN_END = "engine stopped cleanly"
SILENT_AT_INFO = "this log carries no debug line: the engine's own rejects and risk-gate refusals, most refusals before the wire, a kill-switch trip by an operator or the strategy, unrouted order events and book recovery write nothing at info (see rule 5 in SKILL.md and 'Silent at info' in the references)"


def load_stamp():
    """The version SKILL.md says the tables are true of, and its line."""
    try:
        with open(SKILL, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                m = STAMP.search(line)
                if m:
                    return m.group(1), n
    except OSError:
        pass
    return None, None


def load_signatures():
    """Every signature row, and every row of a signature table that does not parse."""
    rows, bad = [], []
    for path in sorted(glob.glob(os.path.join(REFS, "signatures-*.md"))):
        header = None
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.startswith("|"):
                    header = None
                    continue
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if header is None:
                    header = cells
                    continue
                signature_table = "id" in header and "match" in header
                if cells[0] and set(cells[0]) <= set("-: "):
                    continue
                if not cells or not ROW_ID.match(cells[0]) or len(cells) != len(header):
                    if signature_table:
                        bad.append((os.path.basename(path), n, "%d cells where the header has %d, or no row id" % (len(cells), len(header))))
                    continue
                row = dict(zip(header, cells))
                row["file"] = os.path.basename(path)
                rows.append(row)
    rows.sort(key=lambda r: -len(r.get("match", "")))
    return rows, bad


def workspace_version(repo):
    """`[workspace.package] version` from the checkout's root Cargo.toml."""
    try:
        with open(os.path.join(repo, "Cargo.toml"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    section = None
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("["):
            section = line.strip("[] ")
        elif section == "workspace.package":
            m = re.match(r'version\s*=\s*"([^"]+)"', line)
            if m:
                return m.group(1)
    return None


def matcher(row):
    text = row["match"]
    if text.startswith("key:"):
        rx = re.compile(r'alert\.key="?' + re.escape(text[4:]))
        return lambda message: rx.search(message) is not None
    return lambda message: text in message


class Rec:
    __slots__ = ("n", "ts", "level", "target", "message")

    def __init__(self, n, ts, level, target, message):
        self.n, self.ts, self.level, self.target, self.message = n, ts, level, target, message

    def fields(self):
        return {k: v.strip('"') for k, v in FIELD.findall(self.message)}

    def head(self):
        m = FIELD.search(self.message)
        return self.message[:m.start()].strip() if m else self.message


def read(path):
    """Yield (Rec or None, line number, raw text) for every line."""
    opener = open
    if path.endswith(".gz"):
        import gzip
        opener = gzip.open
    with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
        for n, raw in enumerate(fh, 1):
            text = PREFIX.sub("", ANSI.sub("", raw.rstrip("\n")), count=1)
            m = LINE.match(text)
            if m:
                yield Rec(n, m.group(1), m.group(2), m.group(4), m.group(5)), n, text
            else:
                yield None, n, text


def seconds(ts):
    h, m, s = ts[11:-1].split(":")
    days = int(ts[8:10]) + 31 * int(ts[5:7]) + 372 * int(ts[0:4])
    return days * 86400 + int(h) * 3600 + int(m) * 60 + float(s)


def clip(text, width):
    return text if len(text) <= width else text[:width - 3] + "..."


class Run:
    def __init__(self, index):
        self.index = index
        self.first = self.last = None
        self.banner = {}
        self.records = 0
        self.levels = set()
        self.targets = set()
        self.timeline = []
        self.hits = {}
        self.unmatched = {}
        self.state = None
        self.open_at_rest = None
        self.sources = {}
        self.down_edges = {}
        self.not_ready = None
        self.exit_line = None
        self.clean = False
        self.panic = None
        self.fault = None
        self.tail = []
        self.drain_timeout = None
        self.tool = None
        self.mock_instrument = False
        self.stops = []

    def note(self, rec, text):
        self.timeline.append((rec.n, rec.ts, text))


def triage_file(path, rows, args):
    by_target = {}
    for row in rows:
        by_target.setdefault(row["target"], []).append((matcher(row), row))
    runs, run = [], Run(1)
    for rec, n, text in read(path):
        if run.fault is None and FAULT_LINE.search(text):
            run.fault = (n, text.strip())
        if rec is None:
            if text.strip():
                run.tail = (run.tail + [(n, text)])[-3:]
                if RUST_PANIC.match(text) and run.panic is None:
                    run.panic = (n, text)
            continue
        if rec.target.endswith("::boot") and rec.message.startswith(BANNER) and run.records:
            runs.append(run)
            run = Run(len(runs) + 1)
        run.records += 1
        run.first = run.first or rec
        run.last = rec
        run.levels.add(rec.level)
        run.targets.add(rec.target)
        run.tail = (run.tail + [(n, text)])[-3:]
        f = None
        if rec.message.startswith(BANNER):
            run.banner = rec.fields()
        if "instrument=mock:" in rec.message or "exchange=mock " in rec.message + " ":
            run.mock_instrument = True
        edge = EDGE.match(rec.message) if rec.target == "pgd::engine::state" else None
        if edge:
            f = rec.fields()
            run.state = edge.group(2)
            run.open_at_rest = int(f.get("open_orders", "0") or 0) if edge.group(1) == "Stopping" else None
            if edge.group(2) == "Running":
                run.not_ready = None
            run.note(rec, "%s -> %s  open_orders=%s" % (edge.group(1), edge.group(2), f.get("open_orders", "?")))
        elif rec.target == "pgd::engine::state" and rec.message.startswith("the node stopped"):
            f = rec.fields()
            run.stops.append(f.get("cause", "?"))
            run.note(rec, "stopped: cause=%s%s resumes=%s" % (f.get("cause", "?"), (" source=" + f["source"]) if "source" in f else "", f.get("resumes", "?")))
        elif rec.target == "pgd::engine::state" and rec.message.startswith("connectivity source moved"):
            f = rec.fields()
            src, live = f.get("source", "?"), f.get("liveness", "?")
            run.sources[src] = (live, rec)
            if live != "Up":
                run.down_edges.setdefault(src, []).append(rec)
            run.note(rec, "source %s %s (market_data=%s order_entry=%s cause=%s)" % (src, live, f.get("market_data", "-"), f.get("order_entry", "-"), f.get("cause", "-")))
        elif rec.target == "pgd::engine::state" and rec.message.startswith("the node is not ready to start"):
            f = rec.fields()
            run.not_ready = (rec, f.get("reason", "?"), f.get("source", ""))
            run.note(rec, "held at Resuming: reason=%s %s" % (f.get("reason", "?"), f.get("source", "")))
        elif rec.target == "pgd::alert::alerts":
            f = rec.fields()
            run.note(rec, "%s alert %s: %s" % (f.get("alert.severity", "?"), f.get("alert.key", "?"), clip(rec.head(), 110)))
        elif rec.target == "pgd::node::boot" and rec.level == "ERROR" and rec.message.startswith(EXITS):
            run.exit_line = rec
            run.note(rec, "exit 1: " + clip(rec.message, 200))
        elif rec.target == "pgd::node::signal":
            if rec.message.startswith("panic"):
                run.panic = (rec.n, clip(rec.message, 300))
            run.note(rec, clip(rec.message, 120))
        elif rec.target == "pgd::node::boot" and rec.message.startswith(CLEAN_END):
            run.clean = True
            run.note(rec, CLEAN_END)
        if rec.target == "pgd::node::store" and (" store created" in rec.message or "already initialised" in rec.message):
            run.tool = "--init-store"
        elif rec.target == "pgd::node::store" and ("carried store" in rec.message or "carry directory" in rec.message):
            run.tool = "--migrate-store"
        elif rec.target == "pgd::node::boot" and rec.message.startswith("dry-boot: build ok"):
            run.tool = "--dry-boot"
        if rec.message.startswith("drain timed out"):
            run.drain_timeout = rec
        hit = None
        for test, row in by_target.get(rec.target, ()):
            if LEVELS[rec.level] >= 2 and test(rec.message):
                hit = row
                break
        if hit:
            slot = run.hits.setdefault(hit["id"], [hit, 0, rec, rec])
            slot[1] += 1
            slot[3] = rec
        elif LEVELS[rec.level] >= 3:
            key = (rec.level, rec.target, re.sub(r"\d+", "N", rec.head())[:120])
            slot = run.unmatched.setdefault(key, [0, rec])
            slot[0] += 1
    runs.append(run)
    return [r for r in runs if r.records or r.panic or r.fault]


def derived(run, runs):
    """Findings no single line states."""
    out = []
    mock = any(t.startswith("pgd::connectivity::mock") for t in run.targets) or "Mock" in run.sources or run.mock_instrument
    if mock:
        out.append(("note", "mock-venue", "a source named Mock, an instrument on exchange mock, or lines under pgd::connectivity::mock: this run is against the venue double, not a live venue"))
    if run.fault:
        out.append(("fault", "died-on-signal", "L%d: %s" % run.fault + "  -> a fault below the Rust runtime (a vendor library, or the node's own unsafe floor); no drain ran, orders may rest at the venue"))
    if run.panic:
        out.append(("fault", "panicked", "L%d: %s" % run.panic + "  -> a panic on the engine thread runs no stop edge: no cancel was sent and on_stop did not fire; orders may rest at the venue"))
    ended = run.clean or run.exit_line is not None or run.tool is not None
    if run.tool:
        out.append(("note", "tool-run", "this run is a `%s` invocation, which launches no node and exits by itself" % run.tool))
    if run.clean and "node-duty-unasked" in run.hits:
        out.append(("fault", "clean-exit-after-duty-death", "the exit was clean (code 0) but a connectivity duty thread died first: `pgd_up` reads this as an ordinary stop"))
    is_last = run is runs[-1]
    if not ended and not run.panic and not run.fault and run.banner:
        if is_last:
            out.append(("fault", "no-exit-sequence", "the log ends at L%d (%s) with no `%s` and no exit line: the process is still running, or it was killed (SIGKILL, out-of-memory, host loss). Last state %s. Settle which from the supervisor's exit status, the kernel log and the last `pgd_up` sample" % (run.last.n, run.last.ts, CLEAN_END, run.state or "Ready (never started)")))
        else:
            out.append(("fault", "died-silently", "run %d ends at L%d (%s) with no exit sequence and a new run starts after it: the process was killed or crashed without a line. Last state %s; anything it had open was left at the venue" % (run.index, run.last.n, run.last.ts, run.state or "Ready (never started)")))
    if run.open_at_rest:
        out.append(("fault", "rests-with-open-orders", "the last drain ended with open_orders=%d: the node stopped without confirming those cancelled. Check the venue's own open orders" % run.open_at_rest))
    if run.drain_timeout is not None and run.clean:
        out.append(("degraded", "clean-exit-after-drain-timeout", "exit was clean but the drain timed out at L%d: exit code 0 does not mean flat or cancelled" % run.drain_timeout.n))
    for src, (live, rec) in sorted(run.sources.items()):
        if live != "Up":
            out.append(("degraded", "source-not-up-at-end", "source %s was %s at its last word (L%d, %s)" % (src, live, rec.n, rec.ts)))
        downs = run.down_edges.get(src, [])
        if len(downs) >= 3:
            span = seconds(downs[-1].ts) - seconds(downs[0].ts)
            out.append(("degraded", "source-flapping", "source %s left Up %d times in %.0f s (first L%d, last L%d)" % (src, len(downs), span, downs[0].n, downs[-1].n)))
    if run.state == "Resuming" and not ended:
        why = (" on reason=%s %s (L%d)" % (run.not_ready[1], run.not_ready[2], run.not_ready[0].n)) if run.not_ready else ""
        out.append(("degraded", "held-at-resuming", "the node's last state is Resuming%s: it is waiting to start, not trading" % why))
    if run.state is None and not ended and run.banner and is_last:
        out.append(("note", "never-started", "the node booted and no start edge follows: it rests at Ready until an operator's node.start (or --start)"))
    if run.state == "Ready" and run.stops and not ended:
        out.append(("degraded", "resting-at-ready", "the node's last state is Ready after a stop with cause=%s: it does not trade until an operator's start" % run.stops[-1]))
    if "DEBUG" not in run.levels and "TRACE" not in run.levels:
        out.append(("note", "info-only", SILENT_AT_INFO))
    return out


def print_run(run, runs, stamp, args):
    b = run.banner
    print("== run %d of %d: L%d-L%d  %s -> %s" % (run.index, len(runs), run.first.n if run.first else 0, run.last.n if run.last else 0, run.first.ts if run.first else "-", run.last.ts if run.last else "-"))
    if b:
        print("binary %s  version %s  middleware %s" % (b.get("binary", "?"), b.get("version", "?"), b.get("middleware", "?")))
        ran = SEMVER.match(b.get("middleware", ""))
        if stamp and ran and ran.group(0) != stamp:
            print("VERSION: the signature tables are true of engine-middleware %s and this node ran %s. Message text moves between versions: check any row you lean on with log_catalog.py on a checkout of the node's commit" % (stamp, b.get("middleware")))
    else:
        print("no `%s` line: the log starts mid-run or is not a node's stderr" % BANNER)
    extra = derived(run, runs)
    print("-- timeline (%d entries)" % len(run.timeline))
    shown = run.timeline if len(run.timeline) <= args.max_lines else run.timeline[:args.max_lines // 2] + [(0, "", "... %d entries not shown ..." % (len(run.timeline) - args.max_lines))] + run.timeline[-args.max_lines // 2:]
    for n, ts, text in shown:
        print("  %s" % text if not n else "  L%-7d %s  %s" % (n, ts[11:], text))
    print("-- findings")
    ranked = sorted(run.hits.values(), key=lambda h: (ORDER.get(h[0].get("class", "degraded"), 1), h[2].n))
    listed = 0
    for row, count, first, last in ranked:
        cls = row.get("class", "?")
        if cls in ("benign", "edge") and not args.all:
            continue
        listed += 1
        print("  [%s] %s  x%d  first L%d %s%s" % (cls, row["id"], count, first.n, first.ts[11:], ("  last L%d" % last.n) if count > 1 else ""))
        print("      line:  %s" % clip(first.message, args.width))
        print("      means: %s" % row.get("means", ""))
        print("      cause: %s" % row.get("usual cause", ""))
        print("      next:  %s   (%s)" % (row.get("next check", ""), row["file"]))
    for cls, name, text in extra:
        if cls != "note":
            listed += 1
            print("  [%s] %s" % (cls, name))
            print("      %s" % text)
    if not listed:
        print("  none: no fault or degraded signature matched and nothing was derived")
    quiet = [h for h in ranked if h[0].get("class") in ("benign", "edge")]
    if quiet and not args.all:
        print("  (%d benign or edge signature(s) matched: %s; --all lists them)" % (len(quiet), ", ".join(h[0]["id"] for h in quiet[:8])))
    if run.unmatched:
        print("-- warn and error lines no signature covers (look them up: log_catalog.py --grep)")
        for (level, target, head), (count, rec) in sorted(run.unmatched.items(), key=lambda kv: kv[1][1].n)[:args.max_lines]:
            print("  x%-4d L%-7d %-5s %s: %s" % (count, rec.n, level, target, clip(rec.message, args.width)))
    notes = [e for e in extra if e[0] == "note"]
    if notes:
        print("-- notes")
        for _, name, text in notes:
            print("  %s: %s" % (name, text))
    if not (run.clean or run.exit_line or run.tool):
        print("-- last lines")
        for n, text in run.tail:
            print("  L%-7d %s" % (n, clip(text, args.width)))
    print()


def cmd_triage(args):
    rows, _ = load_signatures()
    stamp, _ = load_stamp()
    if not rows:
        print("node_triage: no signature rows found under %s" % REFS, file=sys.stderr)
        return 2
    for path in args.logs:
        if not os.path.isfile(path):
            print("node_triage: %s is not a file" % path, file=sys.stderr)
            return 2
        runs = triage_file(path, rows, args)
        print("# %s: %d run(s), %d signature rows loaded" % (path, len(runs), len(rows)))
        if not runs:
            print("no tracing line found: is this a node's stderr? logdigest.py summary reads other formats")
            continue
        if len(runs) >= 3:
            gap = seconds(runs[-1].first.ts) - seconds(runs[0].first.ts)
            print("[%s] restart-count: %d starts in %.0f s; a supervisor may be restarting a node that keeps failing: read each run's end" % ("fault" if gap < 900 else "note", len(runs), gap))
        keep = runs if args.run is None else [r for r in runs if r.index == args.run]
        if args.run is None and len(runs) > args.max_runs:
            print("showing the last %d runs; --run N shows one, --max-runs raises the cap" % args.max_runs)
            keep = runs[-args.max_runs:]
        for run in keep:
            print_run(run, runs, stamp, args)
    return 0


def cmd_signatures(args):
    rows, _ = load_signatures()
    stamp, _ = load_stamp()
    rx = re.compile(args.grep, re.I) if args.grep else None
    shown = 0
    for row in sorted(rows, key=lambda r: (r["file"], r["id"])):
        if args.area and not row["id"].startswith(args.area.rstrip("-") + "-"):
            continue
        if args.id and row["id"] != args.id:
            continue
        if rx and not rx.search(" ".join(row.values())):
            continue
        shown += 1
        print("%s  [%s] %s %s" % (row["id"], row.get("class", "?"), row["level"], row["target"]))
        for key in ("match", "fields", "means", "usual cause", "next check", "at"):
            print("    %-11s %s" % (key + ":", row.get(key, "")))
    print("%d row(s); true of engine-middleware %s" % (shown, stamp or "?"))
    return 0 if shown else 1


def cmd_check(args):
    sys.path.insert(0, HERE)
    try:
        import log_catalog
    except ImportError:
        print("node_triage: log_catalog.py is not beside this script", file=sys.stderr)
        return 2
    if not os.path.isdir(os.path.join(args.repo, "crates")):
        print("node_triage: %s has no crates/ directory" % args.repo, file=sys.stderr)
        return 2
    sites = log_catalog.scan(args.repo, False)
    rows, unparsed = load_signatures()
    bad = 0
    for name, n, why in unparsed:
        bad += 1
        print("UNPARSED %s:%d: a signature table row the loader cannot read (%s): a pipe inside a cell, or a missing column" % (name, n, why))
    stamp, stamp_line = load_stamp()
    version = workspace_version(args.repo)
    if stamp is None or stamp != version:
        bad += 1
        print("VERSION: SKILL.md:%s states engine-middleware %s and the checkout's Cargo.toml [workspace.package] version is %s: edit the sentence \"The tables are true of engine-middleware `...`.\" in SKILL.md" % (stamp_line or "?", stamp or "no version", version or "absent"))
    for row in sorted(rows, key=lambda r: r["id"]):
        text = row["match"]
        path = os.path.join(args.repo, row.get("at", "").rpartition(":")[0])
        if text.startswith("key:"):
            stem = text[4:]
            ok = os.path.isfile(path) and stem in open(path, encoding="utf-8").read()
            why = "alert key %r is not in %s" % (stem, row.get("at", "?"))
        else:
            ok = any(text in s["message"] and s["target"] == row["target"] for s in sites)
            why = "no %s call site's message contains %r" % (row["target"], text)
        if not ok:
            bad += 1
            print("DRIFT %s (%s): %s" % (row["id"], row["file"], why))
    print("%d problem(s) over %d signature row(s) (tables true of engine-middleware %s; checkout at %s)" % (bad, len(rows), stamp or "?", version or "?"))
    return 1 if bad else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    t = sub.add_parser("triage", help="run this first")
    t.add_argument("logs", nargs="+")
    t.add_argument("--all", action="store_true", help="list benign and edge signatures too")
    t.add_argument("--run", type=int, help="show only this run")
    t.add_argument("--max-runs", type=int, default=3)
    t.add_argument("--max-lines", type=int, default=40, help="timeline entries and unmatched templates per run")
    t.add_argument("--width", type=int, default=260)
    t.set_defaults(fn=cmd_triage)
    s = sub.add_parser("signatures")
    s.add_argument("--area", help="id prefix: eng, node, cs, okx, apex, dbn, mock")
    s.add_argument("--id")
    s.add_argument("--grep")
    s.set_defaults(fn=cmd_signatures)
    c = sub.add_parser("check")
    c.add_argument("--repo", required=True, help="an engine-middleware checkout")
    c.set_defaults(fn=cmd_check)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 2
    try:
        return args.fn(args)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
