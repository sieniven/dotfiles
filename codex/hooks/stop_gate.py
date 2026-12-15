#!/usr/bin/env python3
"""Stop: format once, then refuse to finish on unverified code or debug leftovers.

Runs when Codex is about to end its turn:

  format   rustfmt / ruff format / gofmt every file edited this session that was
           formatted (or new) before the first edit (see format_tracker.py).
  debug    blocks once if code edited this turn still contains debug
           leftovers: dbg!, todo!, unimplemented!, breakpoint(), pdb,
           console.log, debugger.
  verify   blocks once if code was edited this turn and no build/test/lint
           command succeeded after the last edit, unless the final reply
           already says the change is unverified. Where a check ran and
           failed, the reply may instead say that it is failing.

Blocking returns {"decision": "block"} so Codex continues and either runs
the check or states plainly that it did not. With `stop_hook_active` set
(Codex is already continuing because of this hook) it never blocks again:
whatever is still open then is logged as `let-through`.

Extra verification commands: CODEX_VERIFY_PATTERNS (a regex), e.g. the
machine's named-test runner.
"""

import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import decide, emit, log_decision, mode, run  # noqa: E402
from format_tracker import formatter, load, save  # noqa: E402
from activity import load as load_activity  # noqa: E402

HOOK = "stop-gate"
CODE_EXT = (
    ".rs", ".py", ".go", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".c", ".cc", ".cpp", ".h", ".hpp",
    ".sol", ".java", ".kt", ".swift", ".zig", ".sh",
)
VERIFY = re.compile(
    r"\b(cargo\s+(\+\S+\s+)?(check|clippy|build|nextest|test|bench)|just\s+\S*(lint|check|test|build|boot)\S*"
    r"|pytest|python3?\b[^;&|\n]*?\s-m\s+(pytest|unittest|mypy)|ruff\s+check|mypy|pyright|go\s+(test|vet|build)"
    r"|npm\s+(test|run\s+\S*(test|lint|build|typecheck)\S*)|pnpm\s+\S*(test|lint|build)|tsc\b|make\s+\S*(test|check|lint|build)\S*"
    r"|forge\s+(test|build)|tox|nox|bazel\s+(test|build)|shellcheck|bash\s+-n"
    r"|git\s+(-C\s+\S+\s+)?hook\s+run\s+pre-commit|(just|make|task|npm\s+run|pnpm(\s+run)?|yarn(\s+run)?)\s+pre-commit\b)"
)
VERIFY_AGENTS = {"implementer", "verifier", "quant-trading-developer", "blockchain-unit-test", "quant-trading-code-reviewer"}
ACK = re.compile(
    r"(?i)\b(unverified|not\s+(yet\s+)?(run|tested|verified|built)|didn'?t\s+(run|test|build)|did\s+not\s+(run|test|build)"
    r"|haven'?t\s+(run|tested|built)|have\s+not\s+(run|tested|built)|could\s?n[o']t\s+(run|test|build)|no\s+tests?\s+(were\s+)?run)\b"
)
# Accepted in place of ACK when a check ran after the last edit and failed.
FAIL_ACK = re.compile(
    r"(?i)\b(fail(s|ed|ing|ure|ures)?|still\s+(red|broken)|not\s+passing|broken"
    r"|(does|did|do)(\s?n[o']t|\s+not)\s+(pass|build|compile))\b"
)
DEBUG = [
    (".rs", re.compile(r"\b(dbg!\(|todo!\(|unimplemented!\()")),
    (".py", re.compile(r"^\s*(breakpoint\(\)|import\s+i?pdb\b|(i?pdb\.)?set_trace\()")),
    ((".ts", ".tsx", ".js", ".jsx", ".mjs"), re.compile(r"(^\s*console\.log\(|^\s*debugger;)")),
]
TEST_PATH = re.compile(r"(^|/)(tests?|benches|examples)/|(_test|_tests|\.test|\.spec)\.\w+$|(^|/)test_[^/]*$")


def is_verify(cmd, extra_rx):
    if VERIFY.search(cmd) or (extra_rx and extra_rx.search(cmd)):
        return True
    # A test-runner script or binary as the command itself (run-tests.sh,
    # nextest, ...), or a repo's pre-commit hook run directly or through the
    # pre-commit framework: .git/hooks/pre-commit, `pre-commit run`.
    for seg in re.split(r"[;&|\n]+", cmd):
        words = [w for w in seg.split() if "=" not in w]
        if words[:1] in (["sh"], ["bash"], ["zsh"]):
            words = words[1:]
        if not words:
            continue
        name = os.path.basename(words[0])
        if re.search(r"(?i)(test|check|lint)", name):
            return True
        if name == "pre-commit" and ("/" in words[0] or words[1:2] == ["run"]):
            return True
    return False


def run_formatters(session_id, cwd):
    data = load(session_id)
    changed = []
    for path, state in sorted(data.items()):
        if state not in ("clean", "new") or not os.path.exists(path):
            continue
        fmt = formatter(path)
        if not fmt:
            continue
        try:
            with open(path, "rb") as fh:
                old = fh.read()
            subprocess.run(fmt[1], cwd=os.path.dirname(path), capture_output=True, timeout=30)
            with open(path, "rb") as fh:
                if fh.read() != old:
                    changed.append(path)
        except (OSError, subprocess.SubprocessError):
            continue
        data[path] = "clean"
    save(session_id, data)
    return changed


def debug_leftovers(events, cwd):
    found = []
    for name, inp in events:
        if name not in ("Edit", "Write", "MultiEdit"):
            continue
        path = os.path.realpath(os.path.join(cwd, inp.get("file_path") or ""))
        if TEST_PATH.search(path) or not os.path.exists(path):
            continue
        added = (inp.get("new_string") or "") + (inp.get("content") or "") + "".join(
            e.get("new_string") or "" for e in inp.get("edits") or [])
        for ext, rx in DEBUG:
            if not path.endswith(ext) or not any(rx.search(l) for l in added.splitlines()):
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                for n, line in enumerate(fh, 1):
                    if line.lstrip().startswith(("#", "//", "*", "/*")):
                        continue
                    if rx.search(line) and line.strip() in added:
                        found.append("`%s:%d` %s" % (os.path.relpath(path, cwd), n, line.strip()[:80]))
    return sorted(set(found))


def checks_after_last_edit(events):
    """(files edited, outcomes): the code files edited this turn and, for each
    verify command after the last edit, (command, exit code)."""
    last_edit, edited = None, []
    for i, (name, inp) in enumerate(events):
        if name in ("Edit", "Write", "MultiEdit") and (inp.get("file_path") or "").endswith(CODE_EXT):
            last_edit = i
            edited.append(os.path.basename(inp["file_path"]))
    if last_edit is None:
        return [], []
    extra = os.environ.get("CODEX_VERIFY_PATTERNS")
    extra_rx = re.compile(extra) if extra else None
    outcomes = [
        (inp.get("command") or "", inp.get("exit_code"))
        for name, inp in events[last_edit + 1:]
        if name == "Bash" and is_verify(inp.get("command") or "", extra_rx)
    ]
    return sorted(set(edited)), outcomes


def unverified_edits(events):
    """Code files edited this turn that no successful check covers."""
    edited, outcomes = checks_after_last_edit(events)
    return [] if any(code == 0 for _, code in outcomes) else edited


def failed_checks(events):
    """The checks that ran after the last edit and exited non-zero."""
    return [" ".join(cmd.split())[:80] for cmd, code in checks_after_last_edit(events)[1] if code not in (0, None)]


def main(payload):
    cwd = payload.get("cwd") or os.getcwd()
    sid = payload.get("session_id")
    active = payload.get("stop_hook_active")
    messages, problems = [], []

    if mode(HOOK + ":format") != "off":
        changed = run_formatters(sid, cwd)
        if changed:
            messages.append("[stop-gate] formatted %d edited file(s): %s" % (
                len(changed), ", ".join(os.path.basename(p) for p in changed)))

    activity = load_activity(payload)
    events = activity.get("events", [])
    last_text = payload.get("last_assistant_message") or activity.get("last_reply", "") or ""
    if mode(HOOK + ":debug") != "off":
        leftovers = debug_leftovers(events, cwd)
        if leftovers:
            problems.append((HOOK + ":debug", "Debug leftovers in code edited this turn: %s. Remove them, or say in your reply why they stay." % "; ".join(leftovers[:8])))
    if mode(HOOK + ":verify") != "off" and not ACK.search(last_text):
        files, failed = unverified_edits(events), failed_checks(events)
        if files and failed and not FAIL_ACK.search(last_text):
            problems.append((HOOK + ":verify", (
                "You changed code this turn (%s) and every check run after the last edit failed (`%s`). "
                "Fix it and run the check again, or say plainly in your reply that it is failing and why."
                % (", ".join(files[:6]), failed[-1]))))
        elif files and not failed:
            problems.append((HOOK + ":verify", (
                "You changed code this turn (%s) and nothing built, tested or linted it after the last edit. "
                "Run the narrowest check that covers the change (through the machine's test runner where one is "
                "prescribed), or state plainly in your reply that it is unverified and why." % ", ".join(files[:6]))))
    if messages and not active:
        problems.append((HOOK + ":format", "Formatting changed code after the last check. Run the narrowest verification again or report it unverified."))

    reasons = []
    if active:
        # Already sent back once: never hold the turn again, but record what
        # was still open so the gate's let-throughs can be counted.
        for check, msg in problems:
            if mode(check) == "enforce":
                log_decision(check, "let-through", msg, payload)
    else:
        reasons = [msg for check, msg in problems if decide(check, "block", msg, payload)]

    out = {}
    if messages:
        out["systemMessage"] = " ".join(messages)
    if reasons:
        out["decision"] = "block"
        out["reason"] = "[stop-gate] " + " ".join(reasons)
    if out:
        emit(out)


if __name__ == "__main__":
    sys.exit(run(HOOK, main))
