#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit, and Read for `secret-read`) guard: config protection.

Agents often "fix" a failing check by weakening the check. This hook turns
edits to lint/format configuration, crate-wide lint allows, credentials and
production/risk configuration into a permission prompt, so the user decides.
Creating a new file is allowed everywhere but beside the hooks; elsewhere only
changes to existing files ask.

Checks (ids for CLAUDE_HOOKS_DISABLE, prefixed `edit-guard:`):
  lint-config  linter/formatter config files, lint tables in pyproject/Cargo.toml,
               new crate-level `#![allow(...)]`
  secrets      .env files, keys and certificates
  prod-config  production / live / risk-limit config files, plus any globs in
               CLAUDE_PROTECTED_PATHS (comma-separated fnmatch patterns)
  harness      ~/.claude/settings.json, the hooks' directory and the machine's
               ~/.claude/local/hooks, resolved through symlinks so a hooks/
               directory linked into a dotfiles checkout is guarded under either
               path, with the settings.json beside it there (the source of the
               installed copy). A new file in a hooks directory asks too. A
               worktree or another clone of that checkout is not the harness
  tests        an existing test, or a fixture, golden or expected-output file,
               whose existing lines the edit removes or rewrites, or that gains
               a skip or ignore marker. Adding lines is never flagged. Starts in
               observe mode (logged, never asked) until CLAUDE_HOOKS_ENFORCE
               names it
  secret-read  deny a Read of a `.env`, private key or keypair file: its contents
               would land in the transcript
  agent-policy per-agent rules from agent_policy.py: ask before an agent told to
               keep scratch out of `/tmp` writes there; deny a `Write` over an
               existing file by an agent that may only create files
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

for _name in ("_common", "agent_policy"):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(_name, os.path.join(_HERE, _name + ".py"))
        sys.modules[_name] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules[_name])

import fnmatch  # noqa: E402
import re  # noqa: E402
import agent_policy  # noqa: E402
from _common import decide, in_harness, is_secret_read, pre_tool_decision, run, subagent_ask_denied  # noqa: E402

HOOK = "edit-guard"

LINT_CONFIGS = [
    "rustfmt.toml", ".rustfmt.toml", "clippy.toml", ".clippy.toml", "deny.toml",
    "ruff.toml", ".ruff.toml", ".flake8", "mypy.ini", ".mypy.ini", ".pylintrc", "pylintrc",
    ".pre-commit-config.yaml", ".editorconfig", ".golangci.yml", ".golangci.yaml",
    ".eslintrc", ".eslintrc.*", "eslint.config.*", ".prettierrc", ".prettierrc.*",
    "prettier.config.*", "biome.json", "biome.jsonc", ".shellcheckrc", ".markdownlint.json",
]
LINT_TABLE = re.compile(
    r"\[(tool\.(ruff|mypy|black|pylint|isort|flake8)[^\]]*|(workspace\.)?lints[^\]]*)\]"
    r"|^\s*(extend-)?(select|ignore|per-file-ignores|disable_error_code)\s*=",
    re.M,
)
CRATE_ALLOW = re.compile(r"#!\[allow\(")
SECRET_FILES = [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa", "id_ed25519", "credentials*.json", "secrets.*"]
SECRET_OK = [".env.example", ".env.sample", ".env.template"]
CONFIG_EXT = (".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".conf", ".env")
PROD_NAME = re.compile(r"(?i)(^|[._\-/])(prod|production|live|mainnet|risk|limits?)([._\-/]|$)")
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__)/|(_test|_tests|\.test|\.spec)\.\w+$|(^|/)test_[^/]*\.\w+$|(^|/)conftest\.py$"
)
CHECK_DATA = re.compile(
    r"(^|/)(fixtures?|goldens?|snapshots?|__snapshots__|testdata|expected)/|(^|/)expected\.\w+$|\.(golden|snap)$"
)
SKIP_MARK = re.compile(
    r"#\[ignore|@pytest\.mark\.(skip|xfail)|@unittest\.(skip|expectedFailure)|\b(it|test|describe)\.(skip|todo)\("
    r"|\bx(it|describe)\(|\bt\.Skip(f|Now)?\(|pytest\.skip\("
)
# Where scratch must not go for the agents in agent_policy.SCRATCH_ONLY.
TMP_DIRS = tuple(
    d.strip() for d in os.environ.get("CLAUDE_AGENT_TMP_DIRS", "/tmp/,/private/,/var/tmp/").split(",") if d.strip()
)
ASSERTION = re.compile(r"\bassert\w*!?\s*[\(\s]|\bself\.assert\w+\(|\bexpect\w*\(|\brequire\.\w+\(|\bt\.(Fatal|Error)f?\(|\bshould\b")


def changed_text(tool_input):
    """Old and new text of the edit, for content-sensitive checks."""
    old, new = [], []
    if "old_string" in tool_input or "new_string" in tool_input:
        old.append(tool_input.get("old_string") or "")
        new.append(tool_input.get("new_string") or "")
    for e in tool_input.get("edits") or []:
        if isinstance(e, dict):
            old.append(e.get("old_string") or "")
            new.append(e.get("new_string") or "")
    if "content" in tool_input:
        new.append(tool_input.get("content") or "")
    return "\n".join(old), "\n".join(new)


def file_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(2 * 1024 * 1024)
    except OSError:
        return ""


def weakened(old, new):
    """How an edit weakens an existing check, or "" when it only adds to it."""
    if len(SKIP_MARK.findall(new)) > len(SKIP_MARK.findall(old)):
        return "adds a skip or ignore marker"
    kept = {l.strip() for l in new.splitlines()}
    removed = [l for l in old.splitlines() if l.strip() and l.strip() not in kept]
    if any(ASSERTION.search(l) for l in removed):
        return "removes or rewrites an assertion"
    return "changes existing lines" if removed else ""


def main(payload):
    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not path:
        return
    cwd = payload.get("cwd") or os.getcwd()
    plain = os.path.abspath(os.path.join(cwd, os.path.expanduser(path)))
    full = os.path.realpath(plain)
    name = os.path.basename(full)
    agent = agent_policy.agent_of(payload)
    findings = []

    def flag(check, msg, level="ask"):
        findings.append(("%s:%s" % (HOOK, check), msg, level))

    def answer():
        acting = [(msg, level) for check, msg, level in findings if decide(check, level, msg, payload)]
        if not acting:
            return
        deny = any(level == "deny" for _, level in acting) or subagent_ask_denied(payload)
        pre_tool_decision("deny" if deny else "ask", "[edit-guard] " + " ".join(msg for msg, _ in acting))

    if payload.get("tool_name") == "Read":
        if is_secret_read(full) and agent not in agent_policy.ENV_READ_OK:
            flag("secret-read", "`%s` holds secrets and reading it puts them in the transcript. Read the variable names"
                                " from `.env.example`, or ask the user for the value you need." % name, "deny")
        return answer()

    if agent in agent_policy.SCRATCH_ONLY and any(p.startswith(TMP_DIRS) for p in (plain, full)):
        flag("agent-policy", "`%s` keeps scratch files under `~/.cache/claude-scratch/`, not `/tmp` or `/private/`." % agent)
    if agent in agent_policy.WRITE_NEW_ONLY and payload.get("tool_name") == "Write" and os.path.exists(full):
        flag("agent-policy", "`%s` only creates files: `%s` already exists and the source under review stays as found." % (agent, name), "deny")
    # Before the creation exit: a new file beside the hooks is a change to the harness too.
    if in_harness(full):
        flag("harness", "This changes the Claude Code harness (its settings, a guard hook, or a new file beside the hooks).")
    if not os.path.exists(full):
        return answer()  # first-time creation is otherwise fine
    old, new = changed_text(tool_input)
    if payload.get("tool_name") == "Write":
        old = file_text(full)

    if any(fnmatch.fnmatch(name, p) for p in LINT_CONFIGS):
        flag("lint-config", "`%s` is linter/formatter config. Fix the code rather than loosening the check, unless the user asked for a config change." % name)
    elif name in ("pyproject.toml", "Cargo.toml", "setup.cfg", "tox.ini") and (
        LINT_TABLE.search(old) or LINT_TABLE.search(new)
    ):
        flag("lint-config", "This edit touches lint settings in `%s`. Fix the code rather than loosening the check, unless the user asked for it." % name)
    if name.endswith(".rs") and len(CRATE_ALLOW.findall(new)) > len(CRATE_ALLOW.findall(old)):
        flag("lint-config", "Adds a crate-level `#![allow(...)]` in `%s`. Prefer fixing the lint or a narrowly scoped `#[allow]` with a reason." % name)

    if not any(fnmatch.fnmatch(name, p) for p in SECRET_OK) and any(fnmatch.fnmatch(name, p) for p in SECRET_FILES):
        flag("secrets", "`%s` holds environment or credential material." % name)

    extra = [g.strip() for g in os.environ.get("CLAUDE_PROTECTED_PATHS", "").split(",") if g.strip()]
    if (full.endswith(CONFIG_EXT) and PROD_NAME.search(os.path.relpath(full, cwd) if full.startswith(cwd) else name)) or any(
        fnmatch.fnmatch(full, os.path.expanduser(g)) for g in extra
    ):
        flag("prod-config", "`%s` looks like production, live, or risk-limit config. Never change risk parameters or production config without the user's explicit go-ahead." % name)

    root = os.path.realpath(cwd)
    rel = os.path.relpath(full, root) if full.startswith(root + os.sep) else full
    is_test, is_data = TEST_FILE.search(rel), CHECK_DATA.search(rel)
    if is_test or is_data:
        how = weakened(old, new)
        if how:
            flag("tests", "`%s` is an existing %s and this edit %s. Change the code under test, not the check; if the check itself is wrong, say so before editing it." % (
                name, "test" if is_test else "fixture or expected output", how))

    answer()


if __name__ == "__main__":
    sys.exit(run(HOOK, main))
