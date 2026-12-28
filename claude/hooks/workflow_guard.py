#!/usr/bin/env python3
"""PreToolUse(Workflow) guard: every `agent()` call in a workflow script names its model.

The global CLAUDE.md asks that no workflow agent inherit the session model:
each `agent()` call sets `model` (and `effort`) for its stage. This reads the
script the Workflow tool is about to run and denies it when a call has no
`model` in its arguments.

Checks (ids for CLAUDE_HOOKS_DISABLE, prefixed `workflow-guard:`):
  model  deny  an `agent(...)` call whose arguments never mention `model`.
               Starts in observe mode: a call that takes its options from a
               variable reads as a miss until the pattern is tuned.
"""

import os
import sys

# A hook loads its sibling modules by file, and takes its own directory off the
# import path: nothing dropped beside the hooks, or put earlier on the path,
# stands in for a module one of them imports.
# Resolved on both sides: ~/.claude/hooks is a link, and Python puts the real directory on the path.
_HERE = os.path.dirname(os.path.realpath(__file__))
if __name__ == "__main__":
    sys.path[:] = [p for p in sys.path if os.path.realpath(p or os.curdir) != _HERE]
import importlib.util  # noqa: E402

for _name in ("_common",):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(_name, os.path.join(_HERE, _name + ".py"))
        sys.modules[_name] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules[_name])

import re  # noqa: E402
from _common import decide, pre_tool_decision, run  # noqa: E402

HOOK = "workflow-guard"
CALL = re.compile(r"(?<![\w.$])agent\s*\(")
MAX_SCRIPT = 1024 * 1024


def script_of(tool_input, cwd):
    path = tool_input.get("scriptPath")
    if path:
        try:
            with open(os.path.join(cwd, os.path.expanduser(str(path))), encoding="utf-8", errors="replace") as fh:
                return fh.read(MAX_SCRIPT)
        except OSError:
            return ""
    return str(tool_input.get("script") or "")


def call_args(text, start):
    """The text between the parenthesis at `start` and its match, strings skipped."""
    depth, i, quote = 0, start, ""
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:i]
        i += 1
    return text[start + 1:]


def calls_without_model(script):
    missing = []
    for m in CALL.finditer(script):
        before = script[max(0, m.start() - 12):m.start()]
        if re.search(r"(function|const|let|var)\s+$", before):
            continue  # a definition or a binding named agent, not a call
        if "model" not in call_args(script, m.end() - 1):
            missing.append(script.count("\n", 0, m.start()) + 1)
    return missing


def main(payload):
    if payload.get("tool_name") not in (None, "Workflow"):
        return
    script = script_of(payload.get("tool_input") or {}, payload.get("cwd") or os.getcwd())
    lines = calls_without_model(script)
    if not lines:
        return
    msg = ("`agent()` on script line%s %s sets no `model`: name the tier for each stage (and `effort`),"
           " never leave it to inherit the session model." % ("s" if len(lines) > 1 else "", ", ".join(map(str, lines[:8]))))
    if decide(HOOK + ":model", "deny", msg, payload):
        pre_tool_decision("deny", "[workflow-guard] " + msg)


if __name__ == "__main__":
    sys.exit(run(HOOK, main))
