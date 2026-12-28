#!/usr/bin/env python3
"""Stop: format once, then refuse to finish on unverified code or debug leftovers.

Runs when Claude is about to end its turn:

  format   rustfmt / ruff format / gofmt every file edited this session that was
           formatted (or new) before the first edit (see format_tracker.py).
  debug    blocks once if code edited this turn still contains debug
           leftovers: dbg!, todo!, unimplemented!, breakpoint(), pdb,
           console.log, debugger.
  verify   blocks once if code was edited this turn and no build/test/lint
           command (or verifying subagent) succeeded after the last edit,
           unless the final reply already says the change is unverified. A
           check that ran and failed does not count; the reply may instead
           say that it is failing.
  needs    a subagent report asked for another agent on a `NEEDS: <agent> —
           <scope>` line and that agent did not run afterwards, unless the
           final reply names the agent as still owed. Starts in observe mode
           (logged, never blocking) until CLAUDE_HOOKS_ENFORCE names it.
  background  a subagent started in the background this turn has not reported
           back, and the final reply does not say it is still running: if you
           delegate, you collect. Starts in observe mode.

Blocking returns {"decision": "block"} so Claude continues and either runs
the check or states plainly that it did not. With `stop_hook_active` set
(Claude is already continuing because of this hook) it never blocks again:
whatever is still open then is logged as `let-through`.

Extra verification commands: CLAUDE_VERIFY_PATTERNS (a regex), e.g. the
machine's named-test runner.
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

for _name in ("_common", "format_tracker", "session_handoff"):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(_name, os.path.join(_HERE, _name + ".py"))
        sys.modules[_name] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules[_name])

import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
from _common import decide, emit, log_decision, mode, run  # noqa: E402
from format_tracker import formatter, load, save  # noqa: E402
from session_handoff import is_prompt  # noqa: E402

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
VERIFY_AGENTS = {
    "implementer", "verifier", "quant-trading-developer", "blockchain-unit-test", "quant-trading-code-reviewer",
    "quant-trading-research-reviewer", "quant-trading-backtest-reviewer",
}
ACK = re.compile(
    r"(?i)\b(unverified|not\s+(yet\s+)?(run|tested|verified|built)|didn'?t\s+(run|test|build)|did\s+not\s+(run|test|build)"
    r"|haven'?t\s+(run|tested|built)|have\s+not\s+(run|tested|built)|could\s?n[o']t\s+(run|test|build)|no\s+tests?\s+(were\s+)?run)\b"
)
# Accepted in place of ACK when a check ran after the last edit and failed.
FAIL_ACK = re.compile(
    r"(?i)\b(fail(s|ed|ing|ure|ures)?|still\s+(red|broken)|not\s+passing|broken"
    r"|(does|did|do)(\s?n[o']t|\s+not)\s+(pass|build|compile))\b"
)
# `NEEDS: <agent> — <scope>` at the start of a line; `NEEDS-EVIDENCE:` is not one.
NEEDS = re.compile(r"(?m)^[\s>*_`-]*NEEDS\**\s*:\**\s*`?([a-z][a-z0-9-]+)`?[ \t]*(?:[\u2014\u2013-]+[ \t]*(.*))?$")
DEBUG = [
    (".rs", re.compile(r"\b(dbg!\(|todo!\(|unimplemented!\()")),
    (".py", re.compile(r"^\s*(breakpoint\(\)|import\s+i?pdb\b|(i?pdb\.)?set_trace\()")),
    ((".ts", ".tsx", ".js", ".jsx", ".mjs"), re.compile(r"(^\s*console\.log\(|^\s*debugger;)")),
]
AGENT_ID = re.compile(r"agentId:\s*([A-Za-z0-9_-]{6,})")
STILL_RUNNING = re.compile(r"(?i)\b(still\s+running|in\s+the\s+background|background\s+agents?|not\s+(yet\s+)?(back|finished|returned|reported))\b")
TEST_PATH = re.compile(r"(^|/)(tests?|benches|examples)/|(_test|_tests|\.test|\.spec)\.\w+$|(^|/)test_[^/]*$")


def blocks_of(content):
    """A message's content as a list of block dicts, whatever shape it came in."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def result_text(content):
    return "\n".join(str(b.get("text") or "") for b in blocks_of(content) if b.get("type") == "text")


def turn_activity(transcript_path):
    """Tool calls since the last real user prompt, in order.

    Returns (events, notices, last_text). An event is (tool name, input,
    result); `result["error"]` is True for a failed call, False for a
    successful one and None while no result has been seen (a background
    command, or a tool that does not report one), and `result["text"]` is
    what the tool returned. A notice is (number of events before it, text) for
    a background agent's report delivered as a task notification.
    """
    events, notices, last_text, pending = [], [], "", {}
    if not transcript_path or not os.path.exists(transcript_path):
        return events, notices, last_text
    with open(transcript_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("isSidechain") or o.get("type") not in ("user", "assistant"):
                continue
            message = o.get("message")
            blocks = blocks_of(message.get("content") if isinstance(message, dict) else None)
            if o["type"] == "user":
                texts = [str(b.get("text") or "") for b in blocks if b.get("type") == "text"]
                if not o.get("isMeta") and any(is_prompt(t) for t in texts):
                    events, notices, last_text, pending = [], [], "", {}
                    continue
                for b in blocks:
                    text = str(b.get("text") or "")
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                        res = pending.pop(b["tool_use_id"])
                        res["error"], res["text"] = b.get("is_error"), result_text(b.get("content"))
                    elif b.get("type") == "text" and text.lstrip().startswith("<task-notification"):
                        notices.append((len(events), text))
                continue
            for b in blocks:
                text = str(b.get("text") or "")
                if b.get("type") == "text" and text.strip():
                    last_text = text
                elif b.get("type") == "tool_use":
                    res = {"error": None, "text": ""}
                    inp = b.get("input")
                    events.append((b.get("name"), inp if isinstance(inp, dict) else {}, res))
                    if isinstance(b.get("id"), str):
                        pending[b["id"]] = res
    return events, notices, last_text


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
    for name, inp, _ in events:
        if name not in ("Edit", "Write", "MultiEdit"):
            continue
        path = os.path.realpath(os.path.join(cwd, str(inp.get("file_path") or "")))
        if TEST_PATH.search(path) or not os.path.exists(path):
            continue
        added = str(inp.get("new_string") or "") + str(inp.get("content") or "") + "".join(
            str(e.get("new_string") or "") for e in inp.get("edits") or [] if isinstance(e, dict))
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


def unverified_edits(events):
    """(files, failed): code edited this turn that no successful check covers.

    `failed` holds the checks that ran after the last edit and failed; with
    none, nothing ran at all. Empty `files` means a check succeeded. A check
    whose outcome was not seen counts as run: the transcript shows a failure
    only where the tool reported one.
    """
    last_edit, edited = None, []
    for i, (name, inp, _) in enumerate(events):
        if name in ("Edit", "Write", "MultiEdit") and str(inp.get("file_path") or "").endswith(CODE_EXT):
            last_edit = i
            edited.append(os.path.basename(str(inp["file_path"])))
    if last_edit is None:
        return [], []
    extra = os.environ.get("CLAUDE_VERIFY_PATTERNS")
    extra_rx = re.compile(extra) if extra else None
    failed = []
    for name, inp, res in events[last_edit + 1:]:
        command = str(inp.get("command") or "")
        if name == "Bash" and is_verify(command, extra_rx):
            if res["error"] is not True:
                return [], []
            failed.append(" ".join(command.split())[:80])
        if name in ("Agent", "Task") and (inp.get("subagent_type") or "") in VERIFY_AGENTS and res["error"] is not True:
            return [], []
    return sorted(set(edited)), failed


def agent_exists(name, cwd):
    return any(
        os.path.exists(os.path.join(d, name + ".md"))
        for d in (os.path.join(cwd, ".claude", "agents"), os.path.join(os.path.expanduser("~"), ".claude", "agents"))
    )


def owed_reviews(events, notices, cwd):
    """(agent, scope) for each `NEEDS:` line in this turn's subagent reports
    whose agent did not run after the report came back."""
    asks = []
    for i, (name, _, res) in enumerate(events):
        if name in ("Agent", "Task"):
            asks += [(i + 1, m.group(1), (m.group(2) or "").strip()) for m in NEEDS.finditer(res["text"])]
    for at, text in notices:
        asks += [(at, m.group(1), (m.group(2) or "").strip()) for m in NEEDS.finditer(text)]
    owed = []
    for after, agent, scope in asks:
        if any(a == agent for a, _ in owed) or not agent_exists(agent, cwd):
            continue
        if not any(n in ("Agent", "Task") and (inp.get("subagent_type") or "") == agent for n, inp, _ in events[after:]):
            owed.append((agent, scope))
    return owed


def uncollected_agents(events, notices):
    """Subagent types started in the background this turn whose report has not arrived.

    A start is matched to its task notification by the agent id the start
    returned; a start that printed no id is not counted.
    """
    seen = "\n".join(text for _, text in notices)
    waiting = []
    for name, inp, res in events:
        if name not in ("Agent", "Task") or not inp.get("run_in_background"):
            continue
        m = AGENT_ID.search(res["text"])
        if m and m.group(1) not in seen:
            waiting.append(str(inp.get("subagent_type") or "agent"))
    return waiting


def main(payload):
    cwd = payload.get("cwd") or os.getcwd()
    sid = payload.get("session_id")
    messages, problems = [], []

    if mode(HOOK + ":format") != "off":
        changed = run_formatters(sid, cwd)
        if changed:
            messages.append("[stop-gate] formatted %d edited file(s): %s" % (
                len(changed), ", ".join(os.path.basename(p) for p in changed)))

    events, notices, last_text = turn_activity(payload.get("transcript_path"))
    last_text = last_text or ""
    if mode(HOOK + ":debug") != "off":
        leftovers = debug_leftovers(events, cwd)
        if leftovers:
            problems.append((HOOK + ":debug", "Debug leftovers in code edited this turn: %s. Remove them, or say in your reply why they stay." % "; ".join(leftovers[:8])))
    if mode(HOOK + ":verify") != "off" and not ACK.search(last_text):
        files, failed = unverified_edits(events)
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
    if mode(HOOK + ":needs") != "off":
        for agent, scope in owed_reviews(events, notices, cwd):
            if agent in last_text:
                continue
            problems.append((HOOK + ":needs", (
                "A subagent report asked for `NEEDS: %s%s` and `%s` did not run afterwards. Run it on that scope "
                "before accepting the work, or say in your reply that the %s review is still owed."
                % (agent, " \u2014 " + scope[:120] if scope else "", agent, agent))))

    if mode(HOOK + ":background") != "off" and not STILL_RUNNING.search(last_text):
        waiting = uncollected_agents(events, notices)
        if waiting:
            problems.append((HOOK + ":background", (
                "Background agents have not reported back (%s). If you delegate, you collect: wait for them and"
                " integrate the results, or say in your reply that they are still running." % ", ".join(waiting[:6]))))

    reasons = []
    if payload.get("stop_hook_active"):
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
