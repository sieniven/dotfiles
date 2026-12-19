"""Rules that hold for one subagent, or for subagents only.

A command rule binds every session and every subagent, so a rule
written in one agent's file cannot go there. The guards read this table
instead, keyed on the role name a hook receives inside a subagent. One entry
per role; a test checks that every name here is a role in `agents/`.

Codex turns a guard's "ask" into a deny that the user lifts for that exact
operation with `authorize.py`, so an ask below is an approval request.

Each rule mirrors a sentence in that agent's file: the sentence stays, this
makes it binding.
"""

import re

# "Never `git push`, never merge, never open a PR" / "never run commands that mutate state".
NO_PUSH = {
    "benchmark-implementer", "docs-lookup", "explorer", "host-isolation-implementer", "hot-path-optimizer",
    "implementer", "infrastructure-implementer", "low-level-database-implementer",
    "market-data-pipeline-developer", "observability-implementer", "onchain-execution-developer",
    "quant-trading-developer", "sc-auditor", "solana-onchain-developer", "solidity-evm-developer",
    "sql-database-implementer", "strategy-deployment-implementer", "trading-system-debugger",
    "venue-protocol-implementer", "verifier",
}
# "never commit" / "never change git state".
NO_COMMIT = {"docs-lookup", "engine-middleware-debugger", "explorer", "sc-auditor", "trading-system-debugger", "verifier"}
# "Temp files ... under `~/.cache/claude-scratch/`, never `/tmp` or `/private/`".
SCRATCH_ONLY = {
    "implementer", "low-level-database-implementer", "quant-trading-developer", "quant-trading-researcher",
    "solana-onchain-developer", "solidity-evm-developer", "sql-database-implementer",
}
# "`Write` creates only: a `Write` to a path that already exists is a violation".
WRITE_NEW_ONLY = {"sc-auditor"}
# "Never deploy, broadcast, sign or send a transaction on any network": deny where others are asked.
NO_BROADCAST = {"sc-auditor"}
# Agents whose `.env` is plain configuration they are told to read.
ENV_READ_OK = {"xlayer-devnet"}

DENY, ASK = "deny", "ask"
_HOST = (
    "This changes a host (%s). Host changes are the user's to run: it goes ahead only with"
    " their approval for this one command."
)
_HOST_RULES = [
    (ASK, "agent-host", re.compile(r"^(reboot|shutdown|poweroff|halt)\b|^systemctl\s+(reboot|poweroff|halt|kexec)\b"), _HOST % "a reboot"),
    (ASK, "agent-host", re.compile(r"^sysctl\b.*(\s-w\b|\s--write\b|\s-p\b|\s--load\b|\s--system\b|\s[\w.]+=)"), _HOST % "`sysctl` write"),
    (ASK, "agent-host", re.compile(r"^grubby\b.*\s--(update-kernel|args|remove-args|set-default|add-kernel|remove-kernel)"), _HOST % "`grubby`"),
]
_APPLY = "This applies a change to live infrastructure; you prepare changes, a person applies them, unless the task named this one action and its target."
_NODE = "This starts, stops or changes a node or its host; it runs only when the task named this one action, the strategy and the host."
_DEVNET = "Devnet resources are managed through the Makefile targets (`make stop`), never by hand."

# agent -> [(level, check id, regex on the command with wrappers stripped, message)].
# A rule is also tried on the raw command, so `sudo x` is seen as written.
COMMANDS = {
    "host-isolation-implementer": _HOST_RULES,
    "infrastructure-implementer": [
        (ASK, "agent-policy", re.compile(
            r"^aws\b.*\bcloudformation\s+(execute-change-set|create-stack|update-stack|delete-stack|continue-update-rollback"
            r"|cancel-update-stack|update-termination-protection|set-stack-policy|execute-stack-refactor)\b"), _APPLY),
        (ASK, "agent-policy", re.compile(r"^aws\b.*\bcloudformation\s+deploy\b(?!.*--no-execute-changeset)"), _APPLY),
        (ASK, "agent-policy", re.compile(r"^(terraform|tofu)\b.*\s(apply|destroy)\b|^pulumi\b.*\s(up|destroy)\b|^cdk\b.*\s(deploy|destroy)\b"), _APPLY),
    ],
    "strategy-deployment-implementer": [
        (DENY, "agent-policy", re.compile(r"^just\b.*\scontrol\s.*\bwatch\b"), "`control … watch` loops and does not return; read a bounded copy instead."),
        (ASK, "agent-policy", re.compile(r"^just\b.*\s(store-init|run|start|stop|term|isolate|isolate-undo|reboot|store-mount)(\s|$)"), _NODE),
        (ASK, "agent-policy", re.compile(r"^just\b.*\scontrol\s.*\b(start|stop|trip|clear|drain|cycle)\b"), _NODE),
        (ASK, "agent-policy", re.compile(r"^(sudo|systemctl\s+(start|stop|restart|reload|kill|enable|disable)|kill|pkill|killall)\b"), _NODE),
    ],
    "xlayer-devnet": [
        (DENY, "agent-policy", re.compile(r"^polycli\b"), "Use the adventure scripts under `~/dev/xlayer/adventure/`, never `polycli` directly."),
        (DENY, "agent-policy", re.compile(r"^docker\s+((container|volume|network)\s+)?(rm|stop|kill|prune)\b"), _DEVNET),
    ],
}

AGENTS = NO_PUSH | NO_COMMIT | SCRATCH_ONLY | WRITE_NEW_ONLY | NO_BROADCAST | ENV_READ_OK | set(COMMANDS)


def agent_of(payload):
    """The role a hook fired in, or "" in the root session. The payload's name
    for it is read under each key a Codex build has used; with none present
    the per-role rules do not fire."""
    payload = payload or {}
    for key in ("agent_type", "agent_role", "agent_name", "subagent_type"):
        if payload.get(key):
            return str(payload[key])
    return ""


def command_rules(agent, raw, stripped):
    """The (level, check, message) rules `agent` breaks with this simple command."""
    hits = []
    for level, check, rx, msg in COMMANDS.get(agent, ()):
        if rx.search(stripped) or rx.search(raw):
            hits.append((level, check, msg))
    return hits
