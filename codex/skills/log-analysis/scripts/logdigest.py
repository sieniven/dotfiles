#!/usr/bin/env python3
"""Digest a log file into something small enough to reason about.

Every subcommand reads, never writes, and bounds its own output, so it is safe
to run on a multi-gigabyte file. Python 3.8+ standard library only.

  summary    span, levels, targets, the commonest message templates, the
             first error, silences and bursts: run this first
  templates  message templates with counts, first and last line; with
             --baseline, only what the other log does not have
  window     the records around a time or a line number
  grep       records matching a regex, with their line numbers
  follow     every record that names an id, in order
  gaps       the longest silences between consecutive records

Understands tracing's fmt lines (Rust), Python logging's usual layouts, JSON
lines, and docker compose or journald prefixes in front of any of them. ANSI
colour is stripped. A line it cannot parse is kept as a continuation of the
record above it, so a traceback stays with its error.

Times are UTC. A stamp with no zone is read as UTC and the summary says so.
--from/--to/--around take an ISO stamp (2026-11-25T12:57:34Z) or HH:MM[:SS],
which is read on the log's first day.
"""
import argparse
import datetime
import gzip
import json
import os
import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LEVELS = {"TRACE": 0, "DEBUG": 1, "INFO": 2, "NOTICE": 2, "WARN": 3, "WARNING": 3, "ERROR": 4, "ERR": 4, "CRITICAL": 5, "FATAL": 5, "PANIC": 5}
NAMES = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]
STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,](\d{1,9}))?\s*(Z|[+-]\d{2}:?\d{2})?")
COMPOSE = re.compile(r"^[\w.-]+\s+\|\s")
JOURNAL = re.compile(r"^[A-Z][a-z]{2}\s+\d+\s[\d:]{8}\s\S+\s[^\s:]+:\s")
LEVEL_WORD = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|ERR|CRITICAL|FATAL)\b")
TARGET = re.compile(r"^\s*(?:[\w.-]+\{[^}]*\}:\s*)*([A-Za-z_][\w.:-]*):\s")
PY_TARGET = re.compile(r"^\s*[-|\]\[ ]*([A-Za-z_][\w.]*)\s*(?:[-|:\]]\s+|\s-\s)")
FIELD = re.compile(r"\s([A-Za-z_][\w.]*)=")
PANIC = re.compile(r"panicked at|Traceback \(most recent call last\)|^(SIG[A-Z]+|fatal runtime error)")
MASKS = [
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<uuid>"),
    (re.compile(r"\b0x[0-9a-f]+\b", re.I), "<hex>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ][\d:.,]+Z?\b"), "<ts>"),
    (re.compile(r'"[^"]*"'), "<s>"),
    (re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w])"), "<n>"),
]
DEFAULT_MAX = 60


class Record:
    __slots__ = ("line", "ts", "naive", "level", "target", "message", "extra")

    def __init__(self, line, ts, naive, level, target, message):
        self.line, self.ts, self.naive, self.level, self.target, self.message, self.extra = line, ts, naive, level, target, message, 0


def to_epoch(date, clock, frac, zone):
    y, mo, d = (int(x) for x in date.split("-"))
    h, mi, s = (int(x) for x in clock.split(":"))
    base = datetime.datetime(y, mo, d, h, mi, s, tzinfo=datetime.timezone.utc).timestamp()
    if frac:
        base += int(frac) / (10 ** len(frac))
    if zone and zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        digits = zone[1:].replace(":", "")
        base -= sign * (int(digits[:2]) * 3600 + int(digits[2:4]) * 60)
    return base


def fmt_ts(ts):
    if ts is None:
        return "-"
    whole = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    return whole.strftime("%Y-%m-%dT%H:%M:%S.") + ("%03d" % int((ts % 1) * 1000)) + "Z"


def fmt_span(seconds):
    if seconds is None:
        return "-"
    if seconds < 1:
        return "%dms" % int(seconds * 1000)
    if seconds < 120:
        return "%.1fs" % seconds
    if seconds < 7200:
        return "%.1fmin" % (seconds / 60)
    return "%.1fh" % (seconds / 3600)


def parse_json(text):
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    fields = obj.get("fields") if isinstance(obj.get("fields"), dict) else {}
    stamp = next((obj[k] for k in ("timestamp", "ts", "time", "@timestamp", "asctime") if k in obj), None)
    level = str(next((obj[k] for k in ("level", "severity", "levelname", "lvl") if k in obj), "")).upper()
    target = str(next((obj[k] for k in ("target", "logger", "name", "module") if k in obj), ""))
    message = next((src[k] for src in (obj, fields) for k in ("message", "msg", "event") if k in src), "")
    rest = " ".join("%s=%s" % (k, v) for k, v in fields.items() if k != "message")
    ts, naive = None, False
    if isinstance(stamp, (int, float)):
        ts = float(stamp) / (1000.0 if stamp > 1e11 else 1.0)
    elif isinstance(stamp, str):
        m = STAMP.search(stamp)
        if m:
            ts, naive = to_epoch(*m.groups()), m.group(4) is None
    return ts, naive, LEVELS.get(level), target, (str(message) + (" " + rest if rest else "")).strip()


def parse_line(raw):
    """(ts, naive, level, target, message) or None for a continuation line."""
    text = ANSI.sub("", raw.rstrip("\n"))
    text = COMPOSE.sub("", text, count=1)
    text = JOURNAL.sub("", text, count=1)
    stripped = text.lstrip()
    if stripped.startswith("{"):
        got = parse_json(stripped)
        if got and (got[0] is not None or got[2] is not None):
            return got
    m = STAMP.search(text[:80])
    if not m or m.start() > 12:
        return None
    ts, naive = to_epoch(*m.groups()), m.group(4) is None
    rest = text[m.end():]
    lm = LEVEL_WORD.search(rest[:60])
    if not lm:
        return ts, naive, None, "", rest.strip(" -|[]")
    level = LEVELS[lm.group(1)]
    after = rest[lm.end():]
    before = rest[:lm.start()].strip(" -|[]:")
    tm = TARGET.match(after)
    if tm:
        return ts, naive, level, tm.group(1), after[tm.end():].strip()
    pm = PY_TARGET.match(after)
    if pm and len(pm.group(1)) > 1:
        return ts, naive, level, pm.group(1), after[pm.end():].strip()
    target = before if re.match(r"^[A-Za-z_][\w.:-]*$", before or "") else ""
    return ts, naive, level, target, after.strip(" -|[]:")


def opened(path):
    if path == "-":
        return sys.stdin
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def records(path):
    """Yield Records; a continuation line bumps the previous record's .extra."""
    last = None
    with opened(path) as fh:
        for n, raw in enumerate(fh, 1):
            got = parse_line(raw)
            if got is None:
                if last is None:
                    last = Record(n, None, False, None, "", ANSI.sub("", raw.strip()))
                else:
                    last.extra += 1
                    if PANIC.search(raw) and (last.level or 0) < 4:
                        yield last
                        last = Record(n, last.ts, last.naive, 5, "(unstructured)", ANSI.sub("", raw.strip()))
                continue
            if last is not None:
                yield last
            last = Record(n, *got)
    if last is not None:
        yield last


def split_message(message):
    """The text before the first key=value field, and the field names."""
    m = FIELD.search(" " + message)
    if not m:
        return message, []
    head = message[:max(m.start() - 1, 0)].strip() if m.start() > 0 else ""
    return head, FIELD.findall(" " + message)


def template(message):
    head, fields = split_message(message)
    text = head if head else message
    for rx, token in MASKS:
        text = rx.sub(token, text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 140:
        text = text[:137] + "..."
    return text + ((" [" + ",".join(dict.fromkeys(fields)) + "]") if fields else "")


def level_name(level):
    return NAMES[level] if level is not None else "-"


def parse_when(text, first_ts):
    m = STAMP.search(text)
    if m:
        return to_epoch(*m.groups())
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?$", text)
    if m and first_ts is not None:
        day = int(first_ts // 86400) * 86400
        return day + int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0) + (float("0." + m.group(4)) if m.group(4) else 0.0)
    raise SystemExit("logdigest: cannot read the time %r; give an ISO stamp or HH:MM[:SS]" % text)


def parse_seconds(text):
    m = re.match(r"^(\d+(?:\.\d+)?)(ms|s|m|h)?$", text)
    if not m:
        raise SystemExit("logdigest: cannot read the duration %r; use 500ms, 30s, 5m or 2h" % text)
    return float(m.group(1)) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600, None: 1}[m.group(2)]


def min_level(text):
    if text is None:
        return None
    level = LEVELS.get(text.upper())
    if level is None:
        raise SystemExit("logdigest: %r is not a level; use trace, debug, info, warn or error" % text)
    return level


def selected(args, path):
    """Records of one file that pass the common filters."""
    lo = hi = None
    first_ts = None
    floor = min_level(args.min_level)
    rx = re.compile(args.grep, re.I) if getattr(args, "grep", None) else None
    for rec in records(path):
        if first_ts is None and rec.ts is not None:
            first_ts = rec.ts
            lo = parse_when(args.since, first_ts) if args.since else None
            hi = parse_when(args.until, first_ts) if args.until else None
        if rec.ts is not None:
            if lo is not None and rec.ts < lo:
                continue
            if hi is not None and rec.ts > hi:
                break
        elif lo is not None or hi is not None:
            continue
        if floor is not None and (rec.level is None or rec.level < floor):
            continue
        if args.target and args.target not in rec.target:
            continue
        if rx and not rx.search(rec.message):
            continue
        yield rec


def show(rec, width):
    text = "%7d  %s %-5s %s%s%s" % (rec.line, fmt_ts(rec.ts), level_name(rec.level), (rec.target + ": ") if rec.target else "", rec.message, ("  (+%d lines)" % rec.extra) if rec.extra else "")
    return text if len(text) <= width else text[:width - 3] + "..."


def capped(lines, limit, what):
    lines = list(lines)
    for line in lines[:limit]:
        print(line)
    if len(lines) > limit:
        print("... %d more %s not shown; narrow with --from/--to, --min-level, --target or --grep, or raise --max-lines" % (len(lines) - limit, what))


def cmd_summary(args):
    for path in args.files:
        total = parsed = extra = naive = 0
        first = last = prev = None
        levels, targets, temps = {}, {}, {}
        first_bad = None
        gaps, minute = [], {}
        floor = min_level(args.min_level) if args.min_level else 3
        for rec in selected(args, path):
            total += 1
            extra += rec.extra
            if rec.ts is None:
                continue
            parsed += 1
            naive += rec.naive
            first = rec.ts if first is None else first
            if prev is not None and rec.ts - prev[0] > 0:
                gaps.append((rec.ts - prev[0], prev[1], rec.line, prev[0]))
                if len(gaps) > 4096:
                    gaps = sorted(gaps, reverse=True)[:64]
            prev = (rec.ts, rec.line)
            last = rec.ts
            name = level_name(rec.level)
            levels[name] = levels.get(name, 0) + 1
            if rec.level is not None and rec.level >= 3:
                row = targets.setdefault(rec.target or "-", [0, 0])
                row[0 if rec.level >= 4 else 1] += 1
                minute[int(rec.ts // 60)] = minute.get(int(rec.ts // 60), 0) + 1
            if rec.level is not None and rec.level >= floor:
                key = (name, rec.target, template(rec.message))
                slot = temps.setdefault(key, [0, rec.line, rec.ts, rec.line, rec.ts])
                slot[0] += 1
                slot[3], slot[4] = rec.line, rec.ts
            if first_bad is None and rec.level is not None and rec.level >= 4:
                first_bad = rec
        size = os.path.getsize(path) if path != "-" and os.path.exists(path) else 0
        print("== %s" % path)
        print("size %s, %d records (%d continuation lines), %d with a timestamp%s" % (("%.1f MiB" % (size / 1048576.0)) if size else "?", total, extra, parsed, "; stamps carry no zone and are read as UTC" if naive else ""))
        if not parsed:
            print("no timestamped record: not a format this tool reads; fall back to grep and head")
            continue
        print("span %s -> %s (%s)" % (fmt_ts(first), fmt_ts(last), fmt_span(last - first)))
        print("levels " + "  ".join("%s %d" % (n, levels[n]) for n in NAMES + ["-"] if n in levels))
        if first_bad is not None:
            print("first error:")
            print(show(first_bad, args.width))
        print("warn and error by target (errors/warns):")
        capped(("  %6d/%-6d %s" % (e, w, t) for t, (e, w) in sorted(targets.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))), args.top, "targets")
        print("templates at %s and above (count, first line, last line, first seen):" % NAMES[floor])
        ranked = sorted(temps.items(), key=lambda kv: (-LEVELS[kv[0][0]], kv[1][1]))
        capped(("  %6d  L%-7d L%-7d %s  %-5s %s%s" % (v[0], v[1], v[3], fmt_ts(v[2]), k[0], (k[1] + ": ") if k[1] else "", k[2]) for k, v in ranked), args.max_lines, "templates")
        if gaps:
            big = sorted(gaps, reverse=True)[:5]
            median = sorted(g[0] for g in gaps)[len(gaps) // 2]
            print("longest silences (median gap %s):" % fmt_span(median))
            for gap, a, b, at in big:
                print("  %-8s after L%d at %s (next record L%d)" % (fmt_span(gap), a, fmt_ts(at), b))
        if minute:
            busiest = sorted(minute.items(), key=lambda kv: -kv[1])[:5]
            print("busiest minutes for warn and error: " + ", ".join("%s x%d" % (fmt_ts(m * 60)[:16] + "Z", n) for m, n in busiest))
    return 0


def cmd_templates(args):
    base = set()
    if args.baseline:
        blank = argparse.Namespace(min_level=args.min_level, since=None, until=None, target=args.target, grep=None)
        for rec in selected(blank, args.baseline):
            base.add((level_name(rec.level), rec.target, template(rec.message)))
    temps = {}
    for path in args.files:
        for rec in selected(args, path):
            key = (level_name(rec.level), rec.target, template(rec.message))
            slot = temps.setdefault(key, [0, rec.line, rec.ts, rec.line])
            slot[0] += 1
            slot[3] = rec.line
    rows = [(k, v) for k, v in temps.items() if k not in base]
    if args.baseline:
        print("%d template(s) here that %s does not have (of %d here, %d there):" % (len(rows), args.baseline, len(temps), len(base)))
    order = (lambda kv: kv[1][1]) if args.by == "first" else (lambda kv: -kv[1][0])
    capped(("%6d  L%-7d L%-7d %s  %-5s %s%s" % (v[0], v[1], v[3], fmt_ts(v[2]), k[0], (k[1] + ": ") if k[1] else "", k[2]) for k, v in sorted(rows, key=order)), args.max_lines, "templates")
    return 0


def cmd_window(args):
    path = args.files[0]
    before, after = parse_seconds(args.before), parse_seconds(args.after)
    centre = None
    if args.line:
        for rec in records(path):
            if rec.line >= args.line and rec.ts is not None:
                centre = rec.ts
                break
        if centre is None:
            raise SystemExit("logdigest: no timestamped record at or after line %d" % args.line)
    else:
        first = next((r.ts for r in records(path) if r.ts is not None), None)
        centre = parse_when(args.around, first)
    args.since, args.until = fmt_ts(centre - before), fmt_ts(centre + after)
    print("window %s -> %s" % (args.since, args.until))
    capped((show(r, args.width) for r in selected(args, path)), args.max_lines, "records")
    return 0


def cmd_grep(args):
    for path in args.files:
        if len(args.files) > 1:
            print("== %s" % path)
        capped((show(r, args.width) for r in selected(args, path)), args.max_lines, "records")
    return 0


def cmd_follow(args):
    args.grep = r"(?<![\w-])" + re.escape(args.id) + r"(?![\w-])"
    rows = []
    for path in args.files:
        for rec in selected(args, path):
            rows.append((rec.ts or 0.0, path, rec))
    rows.sort(key=lambda r: (r[0], r[2].line))
    many = len(args.files) > 1
    capped((("%s " % os.path.basename(p) if many else "") + show(r, args.width) for _, p, r in rows), args.max_lines, "records")
    if not rows:
        print("no record names %r; check the spelling, the level the log ran at, and whether the id is quoted or prefixed in this log" % args.id)
    return 0


def cmd_gaps(args):
    floor = parse_seconds(args.min_gap)
    for path in args.files:
        prev, found = None, []
        for rec in selected(args, path):
            if rec.ts is None:
                continue
            if prev is not None and rec.ts - prev.ts >= floor:
                found.append((rec.ts - prev.ts, prev, rec))
            prev = rec
        found.sort(key=lambda g: -g[0])
        print("== %s: %d silence(s) of %s or longer" % (path, len(found), args.min_gap))
        for gap, a, b in found[:args.max_lines]:
            print("%-8s" % fmt_span(gap))
            print("  " + show(a, args.width))
            print("  " + show(b, args.width))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("files", nargs="+", help="log files (.gz read directly; - for stdin)")
    common.add_argument("--from", dest="since", help="skip records before this time")
    common.add_argument("--to", dest="until", help="stop at the first record after this time")
    common.add_argument("--min-level", help="trace, debug, info, warn or error")
    common.add_argument("--target", help="substring of the target or logger name")
    common.add_argument("--grep", help="regex over the message, case ignored")
    common.add_argument("--max-lines", type=int, default=DEFAULT_MAX, help="rows printed per list (default %d)" % DEFAULT_MAX)
    common.add_argument("--width", type=int, default=400, help="characters per printed record (default 400)")
    s = sub.add_parser("summary", parents=[common], help="run this first")
    s.add_argument("--top", type=int, default=15, help="targets listed (default 15)")
    s.set_defaults(fn=cmd_summary)
    t = sub.add_parser("templates", parents=[common])
    t.add_argument("--baseline", help="a log of a good run: print only templates it does not have")
    t.add_argument("--by", choices=("count", "first"), default="first", help="order by first appearance (default) or by count")
    t.set_defaults(fn=cmd_templates)
    w = sub.add_parser("window", parents=[common])
    w.add_argument("--around", help="centre time")
    w.add_argument("--line", type=int, help="centre on the record at this line number")
    w.add_argument("--before", default="30s")
    w.add_argument("--after", default="30s")
    w.set_defaults(fn=cmd_window)
    g = sub.add_parser("grep", parents=[common])
    g.set_defaults(fn=cmd_grep)
    f = sub.add_parser("follow", parents=[common])
    f.add_argument("--id", required=True, help="an order id, account, symbol or any token to follow")
    f.set_defaults(fn=cmd_follow)
    q = sub.add_parser("gaps", parents=[common])
    q.add_argument("--min-gap", default="5s")
    q.set_defaults(fn=cmd_gaps)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 2
    if args.cmd == "window" and not (args.around or args.line):
        p.error("window needs --around TIME or --line N")
    for path in args.files + ([args.baseline] if getattr(args, "baseline", None) else []):
        if path != "-" and not os.path.isfile(path):
            print("logdigest: %s is not a file" % path, file=sys.stderr)
            return 2
    try:
        return args.fn(args)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
