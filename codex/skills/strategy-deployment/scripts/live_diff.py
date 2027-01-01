#!/usr/bin/env python3
"""Compare a running strategy-market-maker node with a document, before a restart.

    live_diff.py CAPTURE DOCUMENT [--quote-wide FILE]

CAPTURE is one file of the node's own replies to `strategy.config`,
`strategy.status` and `strategy.quote_wide`, and its `pgd_risk_kill_switch`
series as `kill`, each a line `@@<name>` and then the text, gzipped and in
base64; references/remote-upgrade.md has the command that makes it. Lines around
the sections (a session's banner) are ignored. DOCUMENT is the node document the
next launch will read, FILE its quote-wide.json.

Symbols only: a change in `engine:`, `node:` or elsewhere under `strategy:` is
not seen here. It prints, a symbol at a time:

    differs    a value the document sets otherwise, or one set live that it has
               no key for: the restart changes it
    unstated   a live value the document has no key for: its default, which
               stays, or a key the document dropped, which changes
    switch     a symbol whose on/off state the restart changes
    tripped    a kill switch that is on, which the restart clears
    override   the wide override, which the restart drops
    windows    quote-wide windows unlike FILE's: the restart keeps the live ones,
               but for a node with no state file, which the line says
    kept       a raise of the day's loss limit: kept until the symbol's day ends
    tuned      a section set over the control server since the boot, its values
               compared like any other

Exit 0 when nothing but `kept` and `tuned` was printed, 1 when a line needs
reading, 2 when an input could not be read. Nothing here reaches a host.
"""

import argparse
import base64
import gzip
import json
import re
import sys
from decimal import Decimal, InvalidOperation

import yaml

NOTES = ("kept", "tuned")
NAMES = ("config", "status", "quote_wide")
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
ABSENT = object()
# Where a section of `strategy.config`'s `tuned` sits in the symbol's element.
SECTIONS = {
    "pricing": ("pricing",),
    "ladder": ("maker", "rwa", "ladder"),
    "requote": ("maker", "rwa", "requote"),
    "guards": ("maker", "rwa", "guards"),
    "obligation": ("maker", "rwa", "obligation"),
}


class Loader(yaml.SafeLoader):
    """Every plain scalar as its text, so `16:00` is no number and `1.10` keeps its digits."""


Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in rules if tag.endswith((":null", ":merge"))]
    for first, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def tagged(loader, suffix, node):
    """`!env NAME` and its like: the tag kept beside what it holds."""
    if isinstance(node, yaml.MappingNode):
        return {"!" + suffix: loader.construct_mapping(node, deep=True)}
    if isinstance(node, yaml.SequenceNode):
        return {"!" + suffix: loader.construct_sequence(node, deep=True)}
    return "!%s %s" % (suffix, loader.construct_scalar(node))


Loader.add_multi_constructor("!", tagged)


def read_capture(path):
    """name -> the rows of its reply, one a symbol; `kill` -> the instruments tripped."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    rows = {}
    for name in NAMES + ("kill",):
        found = re.search(r"^@@%s\s+([A-Za-z0-9+/=\s]+?)\s*(?=^@@|\Z)" % name, text, re.M)
        if not found:
            raise ValueError("%s: no @@%s section, or no @@ line after it" % (path, name))
        try:
            packed = gzip.decompress(base64.b64decode("".join(found.group(1).split()))).decode()
            if name == "kill":
                series = re.findall(r"^pgd_risk_kill_switch\{(.*)\} (\S+)$", packed, re.M)
                if not series:
                    raise ValueError("no pgd_risk_kill_switch series")
                rows[name] = [labels for labels, value in series if float(value) != 0]
                continue
            reply = json.loads(packed)
            rows[name] = {row["symbol"]: row for row in reply["result"]["reply"][name]}
        except (KeyError, TypeError, ValueError, OSError, EOFError) as err:
            raise ValueError("%s: the @@%s section is not a reply: %r" % (path, name, err))
    for name in ("status", "quote_wide"):
        missing = sorted(set(rows["config"]) - set(rows[name]))
        if missing:
            raise ValueError("%s: the @@%s section has no row for %s" % (path, name, ", ".join(missing)))
    if any("active" not in row for row in rows["status"].values()):
        raise ValueError("%s: a symbol of the @@status section does not say whether it is active" % path)
    return rows


def read_document(path):
    """name -> the symbol's element, of `strategy.symbols`."""
    with open(path, encoding="utf-8") as fh:
        document = yaml.load(fh, Loader)
    try:
        return {symbol["name"]: symbol for symbol in document["strategy"]["symbols"]}
    except (KeyError, TypeError):
        raise ValueError("%s: no `strategy.symbols` list of named symbols" % path)


def plain(value):
    """A scalar as it compares: `"1.50"`, `1.5` and `1.500` are one value."""
    if value is None or isinstance(value, bool):
        return value
    text = str(value)
    if text in ("true", "True", "TRUE", "false", "False", "FALSE"):
        return text.lower() == "true"
    if NUMBER.match(text):
        try:
            return Decimal(text)
        except InvalidOperation:
            pass
    return text


def walk(live, wanted, path=""):
    """Each (path, live, wanted) that differs; ABSENT where a side has no key."""
    if isinstance(live, dict) and isinstance(wanted, dict):
        for key in list(live) + [k for k in wanted if k not in live]:
            yield from walk(live.get(key, ABSENT), wanted.get(key, ABSENT), "%s.%s" % (path, key) if path else key)
    elif isinstance(live, list) and isinstance(wanted, list) and len(live) == len(wanted):
        for at, pair in enumerate(zip(live, wanted)):
            yield from walk(pair[0], pair[1], "%s[%d]" % (path, at))
    elif live in (ABSENT, None) and wanted in (ABSENT, None):
        return
    elif isinstance(live, (dict, list)) or isinstance(wanted, (dict, list)):
        yield path, live, wanted
    elif live is ABSENT or wanted is ABSENT or plain(live) != plain(wanted):
        yield path, live, wanted


def at(element, keys):
    for key in keys:
        element = element.get(key, ABSENT) if isinstance(element, dict) else ABSENT
    return element


def set_live(row, live):
    """path -> what the document it booted on has, for each value set since."""
    found = {}
    for section in row.get("tuned") or []:
        keys = SECTIONS.get(section, (section,))
        booted = (row.get("document") or {}).get(section, ABSENT)
        found.update((path, value) for path, _, value in walk(at(live, keys), booted, ".".join(keys)))
    return found


def show(value):
    if value is ABSENT:
        return "(no key)"
    return json.dumps(value, sort_keys=True)


def compare(rows, document, windows):
    """(symbol, kind, text) for each line to print."""
    for name in sorted(set(rows["config"]) ^ set(document)):
        yield name, "differs", "only in the %s" % ("document" if name in document else "running node")
    for name in rows["config"]:
        if name not in document:
            continue
        row, wanted = rows["config"][name], dict(document[name])
        live = dict(row["config"])
        live.pop("active_at_boot", None)
        on_at_boot = plain(wanted.pop("active_at_boot", True)) is not False
        since_boot = set_live(row, live)
        for path, is_live, is_wanted in walk(live, wanted):
            moved = any(a == b or a.startswith((b + ".", b + "[")) for p in since_boot for a, b in ((p, path), (path, p)))
            kind = "unstated" if is_wanted is ABSENT and not moved else "differs"
            yield name, kind, "%s: live %s, document %s" % (path, show(is_live), show(is_wanted))
        for section in row.get("tuned") or []:
            yield name, "tuned", section
        status = rows["status"][name]
        if status["active"] != on_at_boot:
            yield name, "switch", "%s now, %s after a restart" % tuple("on" if x else "off" for x in (status["active"], on_at_boot))
        if any(g.get("guard") == "wide_override" and g.get("on") for g in status.get("guards") or []):
            yield name, "override", "on now, off after a restart"
        allowance = plain(status.get("day_allowance") or "0")
        if allowance:
            yield name, "kept", "day_allowance %s, drawdown_limit %s" % (allowance, status.get("drawdown_limit"))
        held = rows["quote_wide"][name].get("quote_wide_utc") or {}
        if any(held.values()) and rows["quote_wide"][name].get("persisted") is False:
            yield name, "windows", "the live ones are in no state file: the restart drops them"
        if windows is not None:
            filed = windows.get(name, {}).get("quote_wide_utc") or {}
            for day in list(filed) + [d for d in held if d not in filed]:
                a, b = held.get(day) or [], filed.get(day) or []
                if sorted(a) != sorted(b):
                    yield name, "windows", "%s: only live %s, only in the file %s" % (
                        day, show([w for w in a if w not in b]), show([w for w in b if w not in a]))


def main(argv):
    parser = argparse.ArgumentParser(prog="live_diff.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("capture")
    parser.add_argument("document")
    parser.add_argument("--quote-wide", metavar="FILE")
    args = parser.parse_args(argv)
    try:
        rows, document, windows = read_capture(args.capture), read_document(args.document), None
        if args.quote_wide:
            with open(args.quote_wide, encoding="utf-8") as fh:
                windows = json.load(fh)
    except (OSError, ValueError, yaml.YAMLError) as err:
        print("live_diff.py: %s" % err, file=sys.stderr)
        return 2
    found = list(compare(rows, document, windows))
    for labels in rows["kill"]:
        print("tripped: %s" % labels)
    for name in sorted(set(rows["config"]) | set(document)):
        lines = [(kind, text) for symbol, kind, text in found if symbol == name]
        print("%s:%s" % (name, "" if lines else " as the document"))
        for kind, text in lines:
            print("    %-9s %s" % (kind, text))
    return 1 if rows["kill"] or any(kind not in NOTES for _, kind, _ in found) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
