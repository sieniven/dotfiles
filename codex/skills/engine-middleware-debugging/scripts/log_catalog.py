#!/usr/bin/env python3
"""Catalogue every log and alert call site in an engine-middleware checkout.

Prints one row per call site: level, target, message template, structured
fields, path:line. Python 3.8+ standard library only; reads, never writes.
"""
import argparse
import json
import os
import re
import sys

LOG = re.compile(r"\b(?:tracing::)?(trace|debug|info|warn|error)!\s*\(")
FAIL = re.compile(r"\bfail!\s*\(")
LOCAL_CONST = re.compile(r'\bconst\s+([A-Z0-9_]+)\s*:\s*&(?:\'static\s+)?str\s*=\s*"([^"]+)"')
ALERT = re.compile(r"\.\s*(page|warn|info|resolved)\s*\(\s*(?=[\"A-Za-z_&:\n ])")
ALERT_MACRO = re.compile(r"\b(?:pgd_macros::)?(alert|page)!\s*\(")
CONST = re.compile(r'pub\s+const\s+([A-Z0-9_]+)\s*:\s*&str\s*=\s*"([^"]+)"')


def strip_comments(src):
    """Blank out comments and keep strings, preserving offsets and newlines."""
    out, i, n = list(src), 0, len(src)
    while i < n:
        c = src[i]
        if c == '"':
            i += 1
            while i < n and src[i] != '"':
                i += 2 if src[i] == "\\" else 1
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        elif c == "'" and i + 2 < n and (src[i + 2] == "'" or src[i + 1] == "\\"):
            j = src.find("'", i + 2)
            i = i + 1 if j < 0 or j - i > 6 else j + 1
        else:
            i += 1
    return "".join(out)


def call_args(src, start):
    """Top-level arguments of the call whose '(' is at start-1."""
    depth, i, n, args, cur = 1, start, len(src), [], start
    while i < n and depth:
        c = src[i]
        if c == '"':
            i += 1
            while i < n and src[i] != '"':
                i += 2 if src[i] == "\\" else 1
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append(src[cur:i])
        elif c == "," and depth == 1:
            args.append(src[cur:i])
            cur = i + 1
        i += 1
    return [a.strip() for a in args if a.strip()]


def literal(arg):
    """The text of a leading string literal, concat!(..) and line joins folded."""
    arg = arg.strip()
    if arg.startswith("concat!"):
        return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', arg))
    m = re.match(r'"((?:[^"\\]|\\.)*)"', arg, re.S)
    if not m:
        return None
    return re.sub(r"\\\n\s*", "", m.group(1))


def targets(root):
    table = {}
    for base in ("crates", "examples"):
        top = os.path.join(root, base)
        if not os.path.isdir(top):
            continue
        for crate in sorted(os.listdir(top)):
            path = os.path.join(top, crate, "src", "trace.rs")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as fh:
                    table[os.path.join(base, crate)] = dict(CONST.findall(fh.read()))
    return table


def resolve(expr, crate, table, local=None):
    lit = literal(expr)
    if lit is not None:
        return lit
    name = expr.split("::")[-1].strip()
    if local and "::" not in expr and name in local:
        return local[name]
    own = table.get(crate, {})
    if name in own:
        return own[name]
    hits = {t[name] for t in table.values() if name in t}
    return hits.pop() if len(hits) == 1 else expr


def scan(root, with_tests):
    table = targets(root)
    rows = []
    for base in ("crates", "examples"):
        top = os.path.join(root, base)
        if not os.path.isdir(top):
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = sorted(d for d in dirnames if d not in ("target", ".git"))
            rel_dir = os.path.relpath(dirpath, root)
            parts = rel_dir.split(os.sep)
            if len(parts) < 3 or (parts[2] != "src" and not with_tests):
                continue
            crate = os.path.join(parts[0], parts[1])
            for name in sorted(filenames):
                if not name.endswith(".rs"):
                    continue
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as fh:
                    src = strip_comments(fh.read())
                rel = os.path.relpath(path, root)
                local = dict(LOCAL_CONST.findall(src))
                cut = len(src)
                if not with_tests:
                    m = re.search(r"#\[cfg\(test\)\]\s*(?:pub\s+)?mod\s+\w+\s*\{", src)
                    cut = m.start() if m else cut
                for m in LOG.finditer(src):
                    if m.start() >= cut:
                        continue
                    args = call_args(src, m.end())
                    target, fields, msg = "", [], None
                    for a in args:
                        if a.startswith("target:"):
                            target = resolve(a[len("target:"):].strip(), crate, table, local)
                        elif msg is None and literal(a) is not None:
                            msg = literal(a)
                        elif msg is None:
                            fields.append(re.split(r"\s*=", a.lstrip("%?"), maxsplit=1)[0].strip())
                    rows.append({"kind": "log", "level": m.group(1), "target": target, "message": msg or "", "fields": fields, "at": "%s:%d" % (rel, src.count("\n", 0, m.start()) + 1)})
                for m in FAIL.finditer(src):
                    if m.start() >= cut or "macro_rules" in src[max(0, m.start() - 14):m.start()]:
                        continue
                    args = call_args(src, m.end())
                    msg = next((literal(a) for a in args[1:] if literal(a) is not None), "")
                    rows.append({"kind": "exit", "level": "error", "target": table.get(crate, {}).get("BOOT", "fail!"), "message": msg, "fields": ["error"], "at": "%s:%d" % (rel, src.count("\n", 0, m.start()) + 1)})
                for m in ALERT.finditer(src):
                    if m.start() >= cut:
                        continue
                    args = call_args(src, m.end())
                    if len(args) < 2 or "format_args!" not in args[1]:
                        continue
                    inner = call_args(args[1], args[1].index("(") + 1)
                    rows.append({"kind": "alert", "level": m.group(1), "target": literal(args[0]) or args[0], "message": (literal(inner[0]) if inner else "") or "", "fields": [], "at": "%s:%d" % (rel, src.count("\n", 0, m.start()) + 1)})
                for m in ALERT_MACRO.finditer(src):
                    if m.start() >= cut or rel.startswith(os.path.join("crates", "macros")):
                        continue
                    args = call_args(src, m.end())
                    sev = "page" if m.group(1) == "page" else (args[1] if len(args) > 1 else "?")
                    rest = args[1:] if m.group(1) == "page" else args[2:]
                    rows.append({"kind": "alert", "level": sev, "target": "<call site>", "message": (literal(rest[0]) if rest else "") or "", "fields": [], "at": "%s:%d" % (rel, src.count("\n", 0, m.start()) + 1)})
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("root", nargs="?", default=".", help="engine-middleware checkout (default: .)")
    p.add_argument("--level", help="comma list: trace,debug,info,warn,error,page,resolved")
    p.add_argument("--target", help="substring of the target, e.g. engine::oms")
    p.add_argument("--grep", help="regex over the message template")
    p.add_argument("--kind", choices=("log", "alert", "exit"))
    p.add_argument("--with-tests", action="store_true", help="include tests/, benches/ and #[cfg(test)] modules")
    p.add_argument("--format", choices=("tsv", "json", "count"), default="tsv")
    a = p.parse_args(argv)
    if not os.path.isdir(os.path.join(a.root, "crates")):
        print("log_catalog.py: %s has no crates/ directory" % a.root, file=sys.stderr)
        return 2
    rows = scan(a.root, a.with_tests)
    if a.level:
        want = set(a.level.split(","))
        rows = [r for r in rows if r["level"] in want]
    if a.target:
        rows = [r for r in rows if a.target in r["target"]]
    if a.kind:
        rows = [r for r in rows if r["kind"] == a.kind]
    if a.grep:
        rx = re.compile(a.grep, re.I)
        rows = [r for r in rows if rx.search(r["message"])]
    if a.format == "json":
        json.dump(rows, sys.stdout, indent=1)
    elif a.format == "count":
        tally = {}
        for r in rows:
            key = (r["target"], r["kind"] + ":" + r["level"])
            tally[key] = tally.get(key, 0) + 1
        for (target, level), n in sorted(tally.items()):
            print("%5d  %-14s %s" % (n, level, target))
    else:
        for r in rows:
            print("\t".join([r["kind"], r["level"], r["target"], r["message"], ",".join(r["fields"]), r["at"]]))
    print("%d call site(s)" % len(rows), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
