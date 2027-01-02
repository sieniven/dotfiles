"""Shared helpers for the Codex hooks in this directory.

Every hook reads one JSON object on stdin and answers on stdout. A hook with
nothing to say prints nothing. Hooks fail open: an internal error is reported
on stderr and the tool call proceeds, because a crashing guard must never
wedge the session.

Runtime switches (environment):
  CODEX_HOOKS=off                  disable every hook here
  CODEX_HOOKS_DISABLE=a,b:c        disable hook ids or single check ids
  CODEX_HOOKS_OBSERVE=a,b:c        log what these would have done; never act
  CODEX_HOOKS_ENFORCE=a,b:c        let a check that starts in observe mode act
  CODEX_GATE_LOG=off               stop writing the decision log

Every check is in one of three modes: off, observe or enforce. A check that
acts writes one line to the decision log (`gate.jsonl` in the state
directory); a check in observe mode writes the line it would have acted on
and lets the call through. New checks are listed in OBSERVE_BY_DEFAULT until
their log has been read: every line there is either a real catch or a false
alarm to fix before the check is allowed to act.
"""

import fnmatch
import json
import os
import sys
import time
import traceback

MAX_STDIN = 1024 * 1024
MAX_GATE_LOG = 5 * 1024 * 1024
MAX_DETAIL = 300
# Checks that log and never act until named in CODEX_HOOKS_ENFORCE. Promote
# one by deleting it from this set once its log lines are real catches.
OBSERVE_BY_DEFAULT = {
    "bash-guard:git-discard",  # stays here: git commands are not asked about
    "bash-guard:script",
    "edit-guard:tests", "bash-guard:amend", "bash-guard:secret-read", "bash-guard:broadcast", "bash-guard:agent-git",
    "bash-guard:agent-policy", "edit-guard:agent-policy",
}
OBSERVED = {"deny": "would-deny", "ask": "would-ask", "block": "would-block"}
# Every check that writes to the gate log. scripts/gate_log.py reads this to
# name the checks that stayed quiet; a test keeps it equal to the hooks' own ids.
CHECKS = (
    "bash-guard:merge", "bash-guard:nohup", "bash-guard:pkill-f", "bash-guard:no-verify", "bash-guard:force-push",
    "bash-guard:direct-tests", "bash-guard:destructive", "bash-guard:git-discard", "bash-guard:script", "bash-guard:secrets", "bash-guard:remote", "bash-guard:push",
    "bash-guard:amend", "bash-guard:secret-read", "bash-guard:broadcast", "bash-guard:agent-git", "bash-guard:agent-policy",
    "bash-guard:agent-host", "edit-guard:agent-policy",
    "edit-guard:lint-config", "edit-guard:secrets", "edit-guard:prod-config", "edit-guard:harness", "edit-guard:tests",
    "stop-gate:format", "stop-gate:debug", "stop-gate:verify",
)
CURRENT_PAYLOAD = {}
# Files whose contents are secrets: reading one puts it in the transcript.
SECRET_READ = [".env", ".env.*", "id_rsa", "id_ed25519", "*.key", "*keypair*.json"]
SECRET_READ_OK = [".env.example", ".env.sample", ".env.template", "*.pub"]


def is_secret_read(path):
    name = os.path.basename(str(path))
    if any(fnmatch.fnmatch(name, p) for p in SECRET_READ_OK):
        return False
    return any(fnmatch.fnmatch(name, p) for p in SECRET_READ)


def read_input():
    raw = sys.stdin.read(MAX_STDIN)
    if not raw.strip():
        return {}
    return json.loads(raw)


def _id_set(var):
    return {x.strip() for x in os.environ.get(var, "").split(",") if x.strip()}


def _disabled_set():
    return _id_set("CODEX_HOOKS_DISABLE")


def _listed(check_id, ids):
    return check_id in ids or check_id.split(":", 1)[0] in ids


def hooks_off():
    return os.environ.get("CODEX_HOOKS", "").lower() in ("0", "off", "false", "disabled")


def enabled(check_id):
    """True unless the hook or this check is switched off.

    `check_id` is `hook-id` or `hook-id:check`; disabling `hook-id` disables
    all of its checks.
    """
    if hooks_off():
        return False
    disabled = _disabled_set()
    hook_id = check_id.split(":", 1)[0]
    return check_id not in disabled and hook_id not in disabled


def mode(check_id):
    """"off", "observe" or "enforce" for `hook-id:check`.

    Disabling wins over observing, and observing wins over enforcing, so a
    check named in two lists takes the quieter one.
    """
    if not enabled(check_id):
        return "off"
    if _listed(check_id, _id_set("CODEX_HOOKS_OBSERVE")):
        return "observe"
    if check_id in OBSERVE_BY_DEFAULT and not _listed(check_id, _id_set("CODEX_HOOKS_ENFORCE")):
        return "observe"
    return "enforce"


def gate_log_path():
    return os.path.join(state_dir(), "gate.jsonl")


def log_decision(check_id, outcome, detail="", payload=None):
    """Append one decision to the gate log. Never raises: a log that cannot
    be written must not change what a hook decides.

    `outcome` is what the check did (deny, ask, block), what it would have
    done in observe mode (would-deny, would-ask, would-block), or
    `let-through` for a Stop block that was still open on the second try.
    An `ask` here is the exact-operation approval request Codex turns it into.
    """
    if os.environ.get("CODEX_GATE_LOG", "").lower() in ("0", "off", "false", "disabled"):
        return
    payload = payload or {}
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "check": check_id,
        "outcome": outcome,
        "session": payload.get("session_id") or "",
        "cwd": payload.get("cwd") or "",
        "detail": " ".join(str(detail).split())[:MAX_DETAIL],
    }
    try:
        path = gate_log_path()
        if os.path.exists(path) and os.path.getsize(path) > MAX_GATE_LOG:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def decide(check_id, action, detail, payload=None):
    """Log one finding and say whether the check may act on it.

    `action` is deny, ask or block. Returns True when the check is in enforce
    mode; in observe mode the would-be action is logged and False comes back.
    """
    current = mode(check_id)
    if current == "off":
        return False
    log_decision(check_id, action if current == "enforce" else OBSERVED.get(action, action), detail, payload)
    return current == "enforce"


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")


def pre_tool_decision(decision, reason):
    """PreToolUse answer: decision is "deny" or "ask"."""
    if decision == "ask":
        from authorize import consume, pending
        if consume(CURRENT_PAYLOAD):
            return
        key = pending(CURRENT_PAYLOAD, reason)
        decision = "deny"
        reason += (
            " Codex cannot prompt from PreToolUse yet. The user can approve this exact operation"
            " once in their terminal: python3 ~/.codex/hooks/authorize.py " + key +
            ". Never run that approval command on the user's behalf; never route around this guard."
        )
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


def additional_context(event, text):
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def run(hook_id, main):
    """Run `main(payload)` with fail-open error handling."""
    if not enabled(hook_id):
        return 0
    try:
        global CURRENT_PAYLOAD
        payload = read_input()
        CURRENT_PAYLOAD = payload
        main(payload)
    except Exception:  # noqa: BLE001 - fail open by design
        sys.stderr.write("[%s] internal error, allowing the call:\n" % hook_id)
        traceback.print_exc(file=sys.stderr)
    return 0


def state_dir(*parts):
    """Per-user state directory outside ~/.codex (kept out of the dotfiles repo)."""
    base = os.environ.get("CODEX_HOOK_STATE_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"),
        "codex-hooks",
    )
    path = os.path.join(base, *parts)
    os.makedirs(path, exist_ok=True)
    return path
