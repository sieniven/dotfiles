#!/usr/bin/env python3
"""PreToolUse(Bash) guard: enforce the global CLAUDE.md hard rules in code.

Prose rules are requests; this hook makes the important ones binding. It
parses the command into simple commands (splitting on ; && || | & newlines,
command substitutions, `bash -c` / `eval` strings, and wrappers such as
`timeout`, `env`, `sudo`) and checks each one.

Checks (ids for CLAUDE_HOOKS_DISABLE, prefixed `bash-guard:`):
  merge        deny  `gh pr merge`, merge via `gh api`          (never merge a PR)
  nohup        deny  `nohup`                                     (never use nohup)
  pkill-f      deny  `pkill -f`: it matches whole command lines, so it kills other
                     sessions' processes; `pkill -x <name>` matches the name exactly
  no-verify    deny  `--no-verify`, `git commit -n`, core.hooksPath overrides
  force-push   deny  force-push or delete of a protected branch; ask for other force-pushes
  direct-tests deny  `cargo test|bench`, `just test|check` where the machine-local
                     CLAUDE.local.md routes tests through its own runner; skipped
                     inside a linked git worktree, and when CARGO_TARGET_DIR or
                     --target-dir sends build output under $HOME outside the checkout
  destructive  deny  `rm -r` of /, ~ or an ancestor of ~; ask for `rm -r .`/`..`/`*`
                     or of the working directory (by its full path it passes inside
                     ~/.cache/claude-scratch and the session scratchpads), and for docker volume/system prune
  git-discard  ask   `git reset --hard`, `git clean -f`, `git checkout/restore .` or of a file
                     with unstaged changes
  secrets      deny  committing private keys, known token formats, .env/key files;
                     ask for generic `password = "..."`-style assignments
  remote       ask   ssh/scp/rsync/sftp/mosh/ssh-copy-id and `aws ssm` / EC2 Instance
                     Connect to any host but the machine's dev hosts
                     (CLAUDE_SSH_DEV_HOSTS, else ~/.claude/local/ssh-dev-hosts), unless
                     the remote command only reads (remote_read.py: logs, configs, metrics
                     over GET, unit state, checksums, ... with no file redirect) or the copy
                     only pulls from the host; agent forwarding to them too. Commands
                     sent to a dev host are checked again for remote hops only.
                     `remote.py HOST 'COMMAND'` is judged as ssh is. A host in the machine's
                     ~/.claude/local/remote-hosts asks as well when anything but ssh, a copy
                     or a plain text command names it: `xargs`, an interpreter, a script.
                     A directory of that name in the path a local tool is given, and
                     `aws` describe/get/list calls alone, are not the host.
                     A substitution inside double quotes or a here-document, and what a
                     here-document or here-string feeds to a shell, are commands like any other.
                     A script or recipe the command names is read, and what it sends to a
                     host is judged the same way. A variable, a list of words or a script
                     name this guard cannot resolve asks where a host may stand behind it.
                     remote.py takes --write and --root only from a command that shows
                     them, and such a command asks.
                     Not seen, where they use ssh or `aws` directly: a program that builds the
                     command out of pieces, a compiled one, a module a script imports, an npm
                     script, a playbook, a command typed into another terminal
  script       ask   the other checks here, for what a script the command runs would do
  push-protected deny a plain `git push` to a protected branch (no merge into a shared branch)
  amend        ask   `git commit --amend`: a new commit is the default
  secret-read  deny  `cat`/`grep`/... of a `.env`, private key or keypair file, by name, on
                     standard input, behind `-f`, or through an `--include`/`-g` glob that
                     asks for one. A grep pattern or a sed or awk script is not a file
  harness      ask   a shell write to the live harness, by the plain ways to write a file:
                     a redirect, `tee`, `sed -i` and the other editors in place, a copy or
                     a move onto it, `rm`, `chmod`, a download or an archive unpacked onto
                     it, a git checkout of its path, inline interpreter code that names it
                     and writes. The harness is ~/.claude/settings.json, the hooks'
                     directory behind ~/.claude/hooks with the settings.json beside it, and
                     ~/.claude/local/hooks; a worktree or another clone is not. Reading a
                     hook, running one and running its tests are not writes. Not seen:
                     a here-document, a here-string or a script file that does the writing;
                     a pipe into an interpreter or `xargs`; a wrapper that takes a
                     command string (`su -c`, `tmux`, `env -S`); a writer not named in
                     `check_harness` (`find -delete`, `python3 -m json.tool in out`, `uniq
                     in out`, sed's `w` command); a path held in a variable, computed, or
                     spelled with braces; a patch that names its paths inside (`git apply`);
                     a git operation on the whole tree
  devbox       deny  the dev-box launcher API by any client but `devbox.py`
  broadcast    ask   `cast send`, `forge script|create --broadcast`, `solana program deploy`,
                     `anchor deploy` unless the RPC is local; deny for agents that never broadcast
  agent-git    deny  `git push` / `gh pr create` from a subagent told never to push or open a
                     PR; `git commit` from one told never to commit (agent_policy.py)
  agent-policy       the per-agent command rules in agent_policy.py (ask or deny)
  agent-host   ask   reboot, `sysctl` writes and `grubby` changes from the host agents
"""

import contextlib
import signal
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

for _name in ("_common", "agent_policy", "remote_read", "script_scan", "shell_scan"):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(_name, os.path.join(_HERE, _name + ".py"))
        sys.modules[_name] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules[_name])

import fnmatch  # noqa: E402
import glob  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import subprocess  # noqa: E402
import agent_policy  # noqa: E402
import remote_read  # noqa: E402
import script_scan  # noqa: E402
import shell_scan  # noqa: E402
from _common import (  # noqa: E402
    decide, enabled, harness_files, holds_harness, in_harness, is_secret_read, pre_tool_decision, run, subagent_ask_denied,
)

HOOK = "bash-guard"
HOME = os.path.realpath(os.path.expanduser("~"))
PROTECTED_BRANCHES = {"main", "master"} | {
    b.strip() for b in os.environ.get("CLAUDE_PROTECTED_BRANCHES", "").split(",") if b.strip()
}
WRAPPERS = {"sudo", "command", "exec", "builtin", "time", "nice", "env", "stdbuf", "caffeinate", "noglob", "nohup",
            "ionice", "doas", "busybox", "setsid", "chronic", "unbuffer"}
# Words that stand before a command: `for h in a b; do ssh $h ...`.
SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SYSTEM_DIRS = {
    "/usr", "/etc", "/var", "/bin", "/sbin", "/lib", "/opt", "/System", "/Library",
    "/Applications", "/private", "/Users", "/home", "/root",
}
ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")

DENY, ASK = 2, 1


class Findings:
    def __init__(self):
        self.items = []

    def add(self, level, check, msg):
        if enabled("%s:%s" % (HOOK, check)) and (level, check, msg) not in self.items:
            self.items.append((level, check, msg))

    def emit(self, payload=None):
        """Log every finding, then answer with the ones whose check may act.

        A finding from a check in observe mode is logged as would-deny or
        would-ask and takes no part in the decision.
        """
        acting = [
            (level, msg, check) for level, check, msg in self.items
            if decide("%s:%s" % (HOOK, check), "deny" if level == DENY else "ask", msg, payload)
        ]
        if not acting:
            return
        level = max(l for l, _, _ in acting)
        if level == ASK and subagent_ask_denied(payload):
            pre_tool_decision("deny", "[bash-guard] " + " | ".join(dict.fromkeys(m for _, m, _ in acting)) +
                              " This needs the user's approval and a subagent cannot ask for it here: stop and"
                              " report the exact command for the user to approve or run.")
            return
        msgs = []
        for _, m, _ in acting:
            if m not in msgs:
                msgs.append(m)
        reason = "[bash-guard] " + " | ".join(msgs)
        if any(l == DENY and check != "remote" for l, _, check in acting):
            reason += (
                " This is a hard rule from the global CLAUDE.md, not an obstacle: do not route"
                " around it (bash -c, scripts, aliases). If the user wants it anyway, ask them"
                " to run it themselves."
            )
        pre_tool_decision("deny" if level == DENY else "ask", reason)


# --------------------------------------------------------------------------
# Parsing


def strip_heredocs(cmd):
    """`cmd` without here-document bodies and comments, continued lines joined: no text in them is parsed as commands,
    and none of it hides the commands behind."""
    return shell_scan.scan(cmd).text


def tokenize(cmd):
    cmd = strip_heredocs(cmd).replace("`", " ; ").replace("\n", " ; ")
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""  # `a#b` and `${#x}` are words; comments are gone by now
        return list(lex)
    except ValueError:
        return re.sub(r"[;&|()]", " ; ", cmd).split()


# The descriptor of `2>` or `3<`: digits with the operator right behind them. Only the raw text shows
# that they touch, so `head -n 10 > f` keeps its 10.
FD_NUMBER = re.compile(r"(?:(?<=\s)|^)\d{1,2}(?=[<>])")
OPERATOR = re.compile(r"\|\||&&|;;|\|&|&>>|&>|>>|>\||>&|<<<|<<-|<<|<&|<>|>|<|[;&|()]")


def split_commands(cmd):
    """One (argv, write targets, read targets) triple per simple command.

    Redirections are taken out of argv with their descriptors, so the last
    word of argv is the command's own. Their targets are kept beside it:
    `: > file` changes a file and `cat < file` prints one with no argument
    naming it. `>&2` and `2>&1` name no file.
    """
    segments, cur, writes, reads, pending = [], [], [], [], None
    for tok in tokenize(FD_NUMBER.sub("", cmd)):
        ops = OPERATOR.findall(tok) if tok and all(c in ";&|()<>" for c in tok) else []
        if not ops or "".join(ops) != tok:
            if pending is not None:
                kind, dup = pending
                pending = None
                if kind and not (dup and (tok.isdigit() or tok == "-")):
                    (writes if kind == "w" else reads).append(tok)
            elif tok != "$":
                cur.append(tok)
            continue
        for op in ops:  # shlex hands over a run of operators as one token: `;>`, `&&>`
            if "<" in op or ">" in op:
                # The operator's target follows: a file to write, a file to read, or a here-document's word.
                pending = ("w" if ">" in op else "" if op.startswith("<<") else "r", op.endswith("&"))
                continue
            pending = None
            if cur or writes or reads:
                segments.append((cur, writes, reads))
            cur, writes, reads = [], [], []
    if cur or writes or reads:
        segments.append((cur, writes, reads))
    return segments


def split_simple_commands(cmd):
    """Yield argv lists for each simple command, redirections removed."""
    return [argv for argv, _, _ in split_commands(cmd) if argv]


def unwrap(argv, findings):
    """Strip env assignments and wrappers; return the real argv and the assignments seen."""
    argv, assigns = list(argv), {}

    def take_assign(tok):
        name, _, value = tok.partition("=")
        assigns[name] = value

    while argv:
        if ENV_ASSIGN.match(argv[0]):
            take_assign(argv.pop(0))
            continue
        if argv[0] in SHELL_KEYWORDS:
            argv.pop(0)
            continue
        head = os.path.basename(argv[0])
        if head == "nohup":
            findings.add(DENY, "nohup", "`nohup` is banned: use tmux/screen, systemd, or `&` with proper process management.")
        if head == "pkill" and any(
            a == "-f" or (a.startswith("-") and not a.startswith("--") and "f" in a[1:])
            for a in argv[1:]
        ):
            findings.add(DENY, "pkill-f", "`pkill -f` matches whole command lines and killed another session's rustc on 2026-10-13; match the exact process name with `pkill -x <name>`.")
        if head in WRAPPERS:
            argv.pop(0)
            while argv and (argv[0].startswith("-") or ENV_ASSIGN.match(argv[0])):
                opt = argv.pop(0)
                if ENV_ASSIGN.match(opt):
                    take_assign(opt)
                elif head in ("sudo", "nice", "ionice", "doas") and opt in ("-u", "-g", "-n", "-c", "-p") and argv:
                    argv.pop(0)
            continue
        if head == "timeout":
            argv.pop(0)
            while argv and argv[0].startswith("-"):
                opt = argv.pop(0)
                if opt in ("-s", "-k", "--signal", "--kill-after") and argv:
                    argv.pop(0)
            if argv:
                argv.pop(0)  # duration
            continue
        break
    return argv, assigns


def short_cluster(tok):
    return re.match(r"^-[A-Za-z]+$", tok) is not None


# --------------------------------------------------------------------------
# Context


class Ctx:
    def __init__(self, cwd, agent=""):
        self.cwd = cwd or os.getcwd()
        self.agent = agent
        self.added_paths = None  # None: no `git add` seen; [] : add-all
        self.add_all = False
        self.depth = 0
        self.command = ""  # the whole command the hook was given
        self.branches = {}  # repository -> the branch this command has moved it to
        self.in_script = False  # the text comes from a script file
        self.level = 0  # how many scripts deep this text is
        self.start = self.cwd  # where this text started, whatever it has changed to since
        self.lost = False  # a `cd` to a folder this guard cannot name
        self.here = ""  # the folder of the script this text is from
        self.flagged = False  # a `remote.py --write` or `--root` was judged with its host in sight
        self.scripts = set()  # script files already read, by this command and the scripts it runs
        self.operators = False  # an operator escaped or quoted as its own word follows an `ssh`
        self.unread = False  # the command has quotes this parser does not decode
        self.words = {}  # a word as parsed -> as written; None when two differ only in what parsing loses
        self.vars = {}  # NAME=value commands seen so far; None once a name has held two values
        self.many = {}  # every value each of them has held
        self.passed = []  # the words the script judged here was given
        self.text = ""  # the text being judged, of this command or of one inside it
        self.dirs = []  # the folders a `cd "$x"` may have gone to


def git_out(repo, *args):
    try:
        r = subprocess.run(
            ["git", "-C", repo] + list(args),
            capture_output=True, text=True, timeout=5, errors="replace",
        )
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def resolve(base, path):
    path = os.path.expanduser(path.replace("${HOME}", "~").replace("$HOME", "~"))
    return os.path.realpath(os.path.join(base, path))


# --------------------------------------------------------------------------
# Checks


def check_git(argv, ctx, findings):
    i, repo, configs = 1, ctx.cwd, []
    while i < len(argv) and argv[i].startswith("-"):
        opt = argv[i]
        if opt in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") and i + 1 < len(argv):
            if opt == "-C":
                repo = resolve(repo, argv[i + 1])
            if opt == "-c":
                configs.append(argv[i + 1])
            i += 2
            continue
        i += 1
    if any(c.lower().startswith("core.hookspath") for c in configs):
        findings.add(DENY, "no-verify", "Overriding `core.hooksPath` bypasses git hooks; fix what the hook flags instead.")
    if i >= len(argv):
        return
    sub, args = argv[i], argv[i + 1:]

    if "--no-verify" in args:
        findings.add(DENY, "no-verify", "`--no-verify` bypasses git hooks; fix what the hook flags instead.")
    if sub == "push" and ctx.agent in agent_policy.NO_PUSH:
        findings.add(DENY, "agent-git", "`%s` never pushes: leave the branch for the main session and say what is ready." % ctx.agent)
    if sub == "commit" and ctx.agent in agent_policy.NO_COMMIT:
        findings.add(DENY, "agent-git", "`%s` never commits: report the change and leave git state as found." % ctx.agent)
    if sub == "commit" and "--amend" in args:
        findings.add(ASK, "amend", "`git commit --amend` rewrites the last commit; the default is a new commit.")
    if sub == "commit":
        for a in args:
            if short_cluster(a) and "n" in a:
                vals = [a.index(c) for c in "mFCct" if c in a]
                if not vals or a.index("n") < min(vals):
                    findings.add(DENY, "no-verify", "`git commit -n` bypasses git hooks; fix what the hook flags instead.")
        check_commit_secrets(args, repo, ctx, findings)
        check_conflict_markers(repo, findings)
    elif sub == "merge" and "--continue" in args:
        check_conflict_markers(repo, findings)
    elif sub == "add":
        paths = [a for a in args if not a.startswith("-")]
        if any(a in ("-A", "--all", "-u", "--update") for a in args) or "." in paths or ":/" in paths:
            ctx.add_all = True
        ctx.added_paths = (ctx.added_paths or []) + [resolve(repo, p) for p in paths if p not in (".", ":/")]
        ctx.add_repo = repo
    elif sub == "push":
        check_push(args, repo, ctx, findings)
    elif sub == "reset" and "--hard" in args:
        findings.add(ASK, "git-discard", "`git reset --hard` discards uncommitted work.")
    elif sub == "clean" and any(a == "--force" or (short_cluster(a) and "f" in a) for a in args):
        findings.add(ASK, "git-discard", "`git clean -f` deletes untracked files.")
    elif sub in ("checkout", "switch") and note_branch(args, repo, ctx):
        pass
    elif sub in ("checkout", "restore") and any(a in (".", ":/", "./") for a in args):
        findings.add(ASK, "git-discard", "`git %s .` discards working-tree changes." % sub)
    elif sub in ("checkout", "restore"):
        check_overwrite(sub, args, repo, findings)


def check_overwrite(sub, args, repo, findings):
    """Flag a `git checkout [<ref>] -- <path>` or `git restore <path>` that overwrites a
    path holding unstaged changes: an undone experiment takes uncommitted work with it."""
    if "--" in args:
        paths = args[args.index("--") + 1:]
    elif sub == "restore":
        paths = [a for a in args if not a.startswith("-")]
    else:
        return
    staged_only = any(a in ("--staged", "-S") for a in args) and not any(a in ("--worktree", "-W") for a in args)
    if not paths or staged_only:
        return
    if git_out(repo, "diff", "--name-only", "--", *paths).strip():
        findings.add(ASK, "git-discard",
                     "`git %s` would overwrite unstaged changes in %s; reverse the edit instead." % (sub, ", ".join(paths[:3])))


def note_branch(args, repo, ctx):
    """Remember the branch a checkout earlier in the same command moves to: the repository still shows the old one."""
    for i, a in enumerate(args[:-1]):
        if a in ("-b", "-B", "-c", "-C", "--create", "--force-create", "--orphan"):
            ctx.branches[repo] = args[i + 1]
            return True
    if len(args) == 1 and (args[0] in PROTECTED_BRANCHES or git_out(repo, "rev-parse", "--verify", "-q", "refs/heads/" + args[0]).strip()):
        ctx.branches[repo] = args[0]
        return True
    return False


def check_push(args, repo, ctx, findings):
    if "--dry-run" in args or "-n" in args:
        return
    current = lambda: ctx.branches.get(repo) or git_out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    force, delete, positional, i = False, False, [], 0
    while i < len(args):
        a = args[i]
        if a in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            i += 2
            continue
        if a in ("--force", "--force-with-lease", "--mirror") or a.startswith("--force-with-lease="):
            force = True
        elif a in ("--delete",):
            delete = True
        elif short_cluster(a):
            force = force or "f" in a
            delete = delete or "d" in a
        elif not a.startswith("-"):
            positional.append(a)
        i += 1
    refspecs = positional[1:]
    targets = []
    for ref in refspecs:
        plus = ref.startswith("+")
        ref = expand(ref.lstrip("+"), ctx)
        if re.search(r"branch --show-current|rev-parse --abbrev-ref HEAD", ref):
            ref = re.sub(r"\$\(.*?\)|`.*?`| ; .*? ; ", "HEAD", ref)
        elif "$" in ref.rpartition(":")[2] and (":" in ref or current() in PROTECTED_BRANCHES):
            findings.add(DENY, "push-protected", "This push takes its branch from `%s`, which this guard cannot read: name the branch." % ref)
            continue
        src, _, dst = ref.partition(":")
        dst = (dst or src).replace("refs/heads/", "")
        if dst == "HEAD":
            dst = current() or dst
        if ":" in ref and not src:
            targets.append((dst, False, True))
        else:
            targets.append((dst, plus, False))
    if "--all" in args or "--branches" in args or "--mirror" in args:
        targets.append(("main", False, False))
    elif not refspecs and "--tags" not in args:
        branch = current()
        if branch:
            targets.append((branch, False, False))
    for dst, plus, is_delete in targets:
        protected = dst in PROTECTED_BRANCHES
        if (force or plus) and protected:
            findings.add(DENY, "force-push", "Force-pushing protected branch `%s` rewrites shared history." % dst)
        elif (delete or is_delete) and protected:
            findings.add(DENY, "force-push", "Deleting protected branch `%s`." % dst)
        elif force or plus:
            findings.add(ASK, "force-push", "Force-push to `%s` rewrites its history." % dst)
        elif protected:
            findings.add(DENY, "push-protected", "This pushes straight to `%s`: push a feature branch and open a PR; only the user merges it." % dst)


def check_gh(argv, ctx, findings):
    args = argv[1:]
    words = [a for i, a in enumerate(args) if not a.startswith("-") and (i == 0 or args[i - 1] not in ("-R", "--repo", "--hostname"))]
    joined = " ".join(args)
    if words[:2] == ["pr", "create"] and ctx.agent in agent_policy.NO_PUSH:
        findings.add(DENY, "agent-git", "`%s` never opens a PR: report what is ready and let the main session open it." % ctx.agent)
    if len(words) >= 2 and words[0] == "pr" and words[1] == "merge":
        findings.add(DENY, "merge", "Never merge a PR: stop at creation and hand the user the link.")
    if words and words[0] == "api" and (
        re.search(r"/pulls/\d+/merge\b", joined) or "mergePullRequest" in joined or "enablePullRequestAutoMerge" in joined
    ):
        findings.add(DENY, "merge", "Never merge a PR (including via `gh api`).")
    elif words and words[0] == "api" and api_writes(args) and (
        re.search(r"/merges\b", joined)
        or any(re.search(r"/git/refs/heads/%s(?![\w./-])" % re.escape(b), joined) for b in PROTECTED_BRANCHES)
        or "/contents/" in joined and any(re.search(r"\bbranch=%s(?![\w./-])" % re.escape(b), joined) for b in PROTECTED_BRANCHES)
    ):
        findings.add(DENY, "merge", "This writes to a protected branch through the API: changes reach it through a PR the user merges.")


def api_writes(args):
    """`gh api` sends a GET unless it is given a method or a field."""
    for i, a in enumerate(args):
        if a in ("-X", "--method") and i + 1 < len(args):
            return args[i + 1].upper() != "GET"
        if re.match(r"(-X|--method=)\w", a):
            return not a.upper().endswith("GET")
    return any(re.match(r"-[fF]|--(raw-)?field|--input", a) for a in args)


def check_http_merge(argv, findings):
    if re.search(r"api\.github\.com/\S*/(pulls/\d+/merge|merges)\b", " ".join(argv)):
        findings.add(DENY, "merge", "Never merge a PR (including through the HTTP API).")


def direct_tests_active():
    flag = os.environ.get("CLAUDE_GUARD_DIRECT_TESTS")
    if flag is not None:
        return flag.lower() in ("1", "true", "on", "yes")
    local = os.path.join(HOME, ".claude", "CLAUDE.local.md")
    try:
        with open(local, encoding="utf-8", errors="replace") as fh:
            return "cargo test" in fh.read()
    except OSError:
        return False


DIRECT_TEST_MSG = (
    "Don't run `%s` directly in this checkout: use the named-test runner from the"
    " machine-local rules (~/.claude/CLAUDE.local.md, plus the repo's own CLAUDE.local.md"
    " where it has one). If it cannot run the target, report the target as unverified."
)


def in_linked_worktree(cwd):
    """True when the nearest enclosing checkout is a linked `git worktree` (its .git is a file)."""
    path = os.path.realpath(cwd)
    while True:
        dot_git = os.path.join(path, ".git")
        if os.path.exists(dot_git):
            return os.path.isfile(dot_git)
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def target_dir_redirected(target, cwd):
    """True when cargo's target dir is sent under $HOME but outside the current checkout."""
    if not target:
        return False
    full = resolve(cwd, target)
    if not full.startswith(HOME + os.sep):
        return False
    top = os.path.realpath(git_out(cwd, "rev-parse", "--show-toplevel").strip() or cwd)
    return full != top and not full.startswith(top + os.sep)


def direct_tests_exempt(ctx, target_dir):
    """The local rules lift the deny inside linked worktrees and for a redirected target dir."""
    return in_linked_worktree(ctx.cwd) or target_dir_redirected(target_dir, ctx.cwd)


def cargo_target_dir(rest, assigns):
    for i, a in enumerate(rest):
        if a == "--target-dir" and i + 1 < len(rest):
            return rest[i + 1]
        if a.startswith("--target-dir="):
            return a.split("=", 1)[1]
    return assigns.get("CARGO_TARGET_DIR")


def check_cargo(argv, assigns, ctx, findings):
    rest = [a for a in argv[1:] if not a.startswith("+")]
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 2 if rest[i] in ("-Z", "--config", "-C") else 1
    if i < len(rest) and rest[i] in ("test", "t", "bench") and direct_tests_active():
        if not direct_tests_exempt(ctx, cargo_target_dir(rest, assigns)):
            findings.add(DENY, "direct-tests", DIRECT_TEST_MSG % ("cargo " + rest[i]))


def check_just(argv, assigns, ctx, findings):
    args, i = argv[1:], 0
    one_arg = {"-f", "--justfile", "-d", "--working-directory", "--dotenv-path", "--dotenv-filename", "--shell", "--color", "--shell-arg"}
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "--set":
            i += 3
        elif args[i] in one_arg:
            i += 2
        else:
            i += 1
    if i < len(args) and args[i] in ("test", "check") and direct_tests_active():
        if not direct_tests_exempt(ctx, assigns.get("CARGO_TARGET_DIR")):
            findings.add(DENY, "direct-tests", DIRECT_TEST_MSG % ("just " + args[i]))


def in_scratch(path):
    """True below ~/.cache/claude-scratch or a session's scratchpad: what sits there is thrown away by design."""
    return path.startswith((os.path.join(HOME, ".cache", "claude-scratch") + "/", "/tmp/claude-%d/" % os.getuid()))


def check_rm(argv, ctx, findings):
    args = argv[1:]
    recursive, targets, after_dd = False, [], False
    for a in args:
        if after_dd or not a.startswith("-") or a == "-":
            targets.append(a)
        elif a == "--":
            after_dd = True
        elif a == "--recursive" or (short_cluster(a) and ("r" in a or "R" in a)):
            recursive = True
    if not recursive:
        return
    for t in targets:
        bare = t.rstrip("/") or "/"
        if bare in ("/", "/*", "~", "~/*", "$HOME", "${HOME}", "$HOME/*", "${HOME}/*"):
            findings.add(DENY, "destructive", "`rm -r %s` would delete the root or home directory." % t)
            continue
        if t in (".", "./", "..", "../", "*", "./*", "../*"):
            findings.add(ASK, "destructive", "`rm -r %s` deletes the current or parent directory contents." % t)
            continue
        path = resolve(ctx.cwd, t)
        if path == "/" or path == HOME or HOME.startswith(path.rstrip("/") + "/") or path in SYSTEM_DIRS:
            findings.add(DENY, "destructive", "`rm -r %s` would delete a system, home, or ancestor-of-home directory." % t)
        elif (ctx.cwd == path or ctx.cwd.startswith(path.rstrip("/") + "/")) and not (t.startswith(("/", "~", "$HOME", "${HOME}")) and in_scratch(path)):
            findings.add(ASK, "destructive", "`rm -r %s` deletes an ancestor of the working directory." % t)


def check_docker(argv, findings):
    words = [a for a in argv[1:] if not a.startswith("-")]
    pair = tuple(words[:2])
    if pair in (("system", "prune"), ("volume", "prune"), ("volume", "rm")):
        findings.add(ASK, "destructive", "`docker %s` deletes volumes or images." % " ".join(pair))
    if words[:2] == ["compose", "down"] and any(a in ("-v", "--volumes") for a in argv):
        findings.add(ASK, "destructive", "`docker compose down -v` deletes volumes.")


# --------------------------------------------------------------------------
# Remote hosts: read-only everywhere but the machine's dev hosts

# Every option of ssh(1) that takes an argument; the rest are flags.
SSH_ARG_OPTS = set("BbcDEeFIiJLlmOopQRSWw")
REMOTE_ALWAYS_OK = {"github.com", "gitlab.com", "bitbucket.org"}
REMOTE_MSG = (
    "`%s` on `%s` is not a read of configs or logs. Every host but this machine's dev hosts"
    " (%s) is read-only: run, deploy, write, start, stop or attach only with the user's"
    " explicit permission for this action (see the ssh-hosts skill, or the machine-local rules)."
)


def remote_dev_hosts():
    """The hosts where anything goes: CLAUDE_SSH_DEV_HOSTS, else ~/.claude/local/ssh-dev-hosts."""
    env = os.environ.get("CLAUDE_SSH_DEV_HOSTS")
    if env is not None:
        return {h.strip() for h in env.split(",") if h.strip()}
    try:
        with open(os.path.join(HOME, ".claude", "local", "ssh-dev-hosts"), encoding="utf-8") as fh:
            return {l.split("#", 1)[0].strip() for l in fh if l.split("#", 1)[0].strip()}
    except OSError:
        return set()


def remote_named_hosts():
    """Every name, target and `ip=` in the machine's host file (scripts/remote.py): CLAUDE_REMOTE_HOSTS, else
    ~/.claude/local/remote-hosts."""
    path = os.environ.get("CLAUDE_REMOTE_HOSTS") or os.path.join(HOME, ".claude", "local", "remote-hosts")
    names = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                words = line.split("#", 1)[0].split()
                names.update(words[:1] + words[2:3] + [w[3:] for w in words[3:] if w.startswith("ip=")])
    except OSError:
        pass
    return names


def names_read_only_host(text, folders=False):
    """The read-only host that `text` names as a whole word, or None. A folder of scratch is not the
    host; with `folders`, nor is a directory of that name inside any local path (`runs/prod/log.gz`), but `user@prod/`, `prod:/`, `//prod/`
    and a path that ends in it (`envs/prod`) are."""
    for host in sorted(remote_named_hosts() - remote_dev_hosts()):
        for m in re.finditer(r"(?<![\w.-])%s(?![\w-]|\.\w)" % re.escape(host), text):
            word = text[max(text.rfind(c, 0, m.start()) for c in " \t\n") + 1:m.start()]
            folder = text[m.end():m.end() + 1] == "/" and not word.endswith(("//", "@")) and not re.match(r"[\d.]+$|i-", host)
            if not (folders and folder) and not (word.endswith("/") and ".cache/claude-scratch/" in word):
                return host
    return None


# Commands that may name a host without reaching it, and those check_remote judges.
HOST_TEXT_HEADS = {"git", "gh", "echo", "printf", "grep", "egrep", "fgrep", "rg", "sed", "awk", "cat", "head", "tail",
                   "ls", "wc", "diff", "jq", "cd", "test", "[", "for", "case", "ssh-keygen", "ssh-keyscan"}
HOST_JUDGED_HEADS = {"ssh", "scp", "rsync", "sftp", "mosh", "ssh-copy-id", "sshfs", "eval"}
INTERPRETERS = re.compile(r"^(python|perl|ruby|node|php|osascript|expect)[0-9.]*$")


# Commands that reach a host by its address, which a script may hold.
MANY_HOSTS = {"pssh", "parallel-ssh", "pdsh", "autossh"}
NETWORK_HEADS = MANY_HOSTS | {"curl", "wget", "http", "https", "xh", "ansible", "ansible-playbook", "rclone", "autossh", "sshpass", "nc", "ncat", "telnet", "pssh", "fab"}
# Commands that work on local files: for these a folder named after a host is a folder.
LOCAL_HEADS = re.compile(
    r"(python|node)[0-9.]*|cargo|just|pytest|uv|poetry|yq|vim|vi|nano|ruff|mypy|promtool|docker-compose|tar|cp|mv|mkdir|rmdir|rm|touch|ln|du|df|stat|file|find|sort|uniq|cut|tr|tee|paste|join|comm|cmp|column|nl|tac|less"
    r"|zcat|zgrep|gzip|gunzip|xz|zstd|unzip|chmod|readlink|realpath|basename|dirname|sha256sum|md5sum|xxd|base64")


def aws_reads(command):
    """True when every `aws` in `command` reads the account (`ec2 describe-instances`, `ssm get-...`, `s3 ls`): one that
    looks an instance up by its host's address and then stops it names the host in the first call alone."""
    for m in re.finditer(r"(?<![\w./-])aws(?=\s)", command):
        words, rest = [], command[m.end():m.end() + 400].replace("\\\n", " ").split()
        while rest and len(words) < 2:
            word = rest.pop(0)
            if word in ("--profile", "--region", "--output"):
                del rest[:1]
            elif not word.startswith("-"):
                words.append(word)
        if len(words) < 2 or words != ["s3", "ls"] and not re.match(r"(describe|get|list|filter)-", words[1]):
            return False
    return True


def check_named_host(raw, head, argv, ctx, findings):
    """A command this guard cannot read into, naming a host that must never change unasked."""
    if head in HOST_TEXT_HEADS or head in HOST_JUDGED_HEADS or head == "aws" and aws_reads(ctx.command):
        return
    if (head == "find" or head.startswith("-")) and not re.search(r"\s-(exec|ok)", ctx.command):
        return  # `find . \( -name prod \)`: split at its parentheses, the rest of it stands here as a command
    if head in SHELLS and any(a == "-c" or (short_cluster(a) and "c" in a) for a in argv[1:-1]):
        return  # analyze reads the command string itself
    if re.search(r"(?:^|[\s;])%s\s*\(\s*\)" % re.escape(head), ctx.command) and not re.search(r"(?<![\w./-])(%s)\s" % "|".join(NETWORK_HEADS), ctx.command):
        return  # a function of this command, judged where it is written: ssh, scp and rsync ask about words they cannot see
    host = names_read_only_host(" ".join(raw), LOCAL_HEADS.fullmatch(head) is not None)
    if host:
        findings.add(ASK, "remote", REMOTE_MSG % (" ".join(raw)[:120], host, ", ".join(sorted(remote_dev_hosts())) or "none set"))


def check_heredoc_host(command, findings):
    """A here-document fed to a shell or an interpreter, naming such a host."""
    if not HEREDOC.search(command):
        return
    bare = strip_heredocs(command)
    heads = [os.path.basename(argv[0]) for argv in (unwrap(raw, Findings())[0] for raw in split_simple_commands(command)) if argv]
    for head in dict.fromkeys(h for h in heads if h in SHELLS or INTERPRETERS.match(h)):
        folders = head not in SHELLS  # a path a script opens; a shell would run what is there
        host = names_read_only_host(command, folders)
        if host and not names_read_only_host(bare, folders):
            findings.add(ASK, "remote", REMOTE_MSG % ("%s with a here-document" % head, host, ", ".join(sorted(remote_dev_hosts())) or "none set"))
            return


def remote_secret_path(path):
    """A `.env`, a key file, or anything under `.ssh`, on another host."""
    name = os.path.basename(path)
    return is_secret_file(path) or "/.ssh/" in "/" + path + "/" or (
        name.startswith(".env") and not name.startswith((".env.example", ".env.sample", ".env.template")))


def remote_reads_secret(cmd):
    return any(remote_secret_path(w) for w in tokenize(cmd) + remote_read.paths(cmd))


def check_remote_script(argv, ctx, findings):
    """scripts/remote.py HOST 'COMMAND', judged as `ssh HOST 'COMMAND'` is. --root and --write always ask; without
    --write the script itself refuses what is not a read, so here that is a refusal too and not a question."""
    args, flags = argv[1:], set()
    while args and args[0] in ("--root", "--write"):
        flags.add(args.pop(0))
    dev = remote_dev_hosts()
    if len(args) < 2 or args[0].startswith("-") or flags and ctx.in_script:
        return  # inside a script remote.py refuses both flags by itself
    if flags:
        ctx.flagged = True  # its host is in sight: a dev host, or one the user is asked about here
        if not remote_exempt(args[0], dev):
            findings.add(ASK, "remote", REMOTE_MSG % (" ".join(args[1:])[:160], args[0], "as root" if "--root" in flags else "a write"))
        return
    args = [expand(a, ctx) if re.fullmatch(r"\$\{?\w+\}?", a) else a for a in args]
    for a in args[1:]:
        ctx.words.setdefault(a, a)
    if re.fullmatch(r"\$\{?\w+\}?", " ".join(args[1:])):
        return  # remote.py judges the text itself, which this guard cannot see
    judged = Findings()
    check_ssh(["remote.py"] + args, ctx, judged, dev)
    for level, check, msg in judged.items:
        if level == ASK and check == "remote" and "secrets file" not in msg:
            if not ctx.in_script:
                findings.add(DENY, "remote", "Not a read this guard can follow in full, and remote.py will refuse it: `%s` on `%s`. Send a plainer"
                             " read, or, for a change the user wants, `remote.py --write %s '...'`, which asks them (a subagent reports it instead)."
                             % (" ".join(args[1:])[:120], args[0], args[0]))
        else:
            findings.add(level, check, msg)


def check_remote_flags(command, ctx, findings):
    """remote.py takes --write and --root only from a command that shows them, so every command that does is asked about,
    whatever stands between the two words: a function, a loop, `uv run`, `tmux new`."""
    flags = re.findall(r"--(?:write|root)\b", command)  # was_asked in remote.py looks for the same
    if "remote.py" not in command or not flags or any(i[1] == "remote" and i[0] == ASK for i in findings.items):
        return
    texts, heads = [command] + list(shell_scan.scan(command).inner), []
    for text in texts:
        heads += [os.path.basename(argv[0]) for argv in (unwrap(raw, Findings())[0] for raw in split_simple_commands(text)) if argv]
    others = set(heads) - READS_FILES | set(heads) & {"cargo"}
    # Nothing here runs a program, or nothing but remote.py on a dev host does: a script beside it could hold the flag for another.
    if others and not (ctx.flagged and others == {"remote.py"} and heads.count("remote.py") == len(flags)):
        findings.add(ASK, "remote", "This command holds `remote.py` and `--write` or `--root`, which change a host: it needs the user's explicit permission.")


def remote_host(dest):
    """`user@host`, `ssh://user@host:port`, `host:path` -> host."""
    if "://" in dest:
        auth = dest.split("://", 1)[1].split("/", 1)[0].rsplit("@", 1)[-1]
        return (auth.rsplit(":", 1)[0] if auth.count(":") == 1 else auth).strip("[]")
    return dest.rsplit("@", 1)[-1].split(":", 1)[0].strip("[]")


def remote_exempt(host, dev):
    return host in dev or host in REMOTE_ALWAYS_OK


def check_ssh(argv, ctx, findings, dev):
    args, i, flags, options, forwards = argv[1:], 0, set(), [], False
    while i < len(args) and args[i].startswith("-") and args[i] != "--":
        opt = args[i][1:]
        for k, c in enumerate(opt):
            if c in "LRDw":
                forwards = True
            if c in SSH_ARG_OPTS:
                value = opt[k + 1:]
                if not value and i + 1 < len(args):
                    i += 1  # the argument is the next word
                    value = args[i]
                if c == "o":
                    options.append(value.lower())
                break
            flags.add(c)
        i += 1
    if i < len(args) and args[i] == "--":
        i += 1
    if "G" in flags or "V" in flags or i >= len(args):
        if not {"G", "V"} & flags and cut_host("ssh", ctx):
            findings.add(ASK, "remote", "`ssh` goes to a host that another command prints, which this guard cannot see.")
        return
    host, remote = remote_host(args[i]), " ".join(args[i + 1:])
    written = [ctx.words.get(a) for a in args[i + 1:]]
    # `ssh HOST ls \; rm x`: the host's shell runs the `rm`, and the words after the operator are not in argv.
    hidden = ctx.unread or ctx.operators and argv[0] != "remote.py"
    written = None if hidden or None in written or "<<" in remote else " ".join(written)
    if remote_exempt(host, dev):
        if remote:
            analyze(remote, ctx, findings, depth=ctx.depth + 1, remote_only=True)
        return
    if remote and ctx.agent:
        analyze(remote, ctx, findings, depth=ctx.depth + 1, remote_only=True)
    dev_list = ", ".join(sorted(dev)) or "none set"
    if "A" in flags or any(o.startswith("forwardagent") and not o.endswith("=no") for o in options):
        findings.add(ASK, "remote", "Forwarding an ssh agent to `%s` lends it every key the agent holds; forward only to"
                                    " this machine's dev hosts (%s), and only an agent holding nothing but the key"
                                    " the job needs." % (host, dev_list))
    if remote and (forwards or any(re.match(r"(local|remote|dynamic)forward|tunnel", o) for o in options)):
        findings.add(ASK, "remote", REMOTE_MSG % ("ssh (a port-forward or tunnel)", host, dev_list))
    if not remote:
        what = "a port-forward or tunnel" if "N" in flags else "an interactive login"
        findings.add(ASK, "remote", REMOTE_MSG % ("ssh (%s)" % what, host, dev_list))
    elif written is None or not remote_read.is_read(written):
        findings.add(ASK, "remote", REMOTE_MSG % (remote[:120], host, dev_list))
    elif remote_reads_secret(written):
        findings.add(ASK, "remote", "`%s` on `%s` would print a secrets file into the transcript." % (remote[:120], host))


def remote_operand(arg):
    """The host of an scp/rsync operand, or None for a local path."""
    if arg.startswith(("/", "./", "../", "~")) or ":" not in arg:
        return None
    if "://" in arg:
        return remote_host(arg)
    head = arg.split(":", 1)[0]
    return None if "/" in head else remote_host(arg)


def local_variable(word, ctx):
    """`$HOME/x`, or `$D` after `D=$(mktemp -d)`: a folder on this machine."""
    name = re.match(r"\$\{?(\w+)", word)
    if name is None or name.group(1) in ("HOME", "PWD", "OLDPWD", "TMPDIR"):
        return name is not None
    given = re.findall(r"(?<!\w)%s\+?=(?=(.*))" % name.group(1), ctx.text)
    return bool(given) and all(re.match(r"[\"']?\$\((?:mktemp|pwd|cd|realpath|git rev-parse|dirname \"?\$(?:0|\{?BASH_SOURCE))\b", g) for g in given)


CUT = r"(?:^|[^\w./-])%s\s(?:[^;&|\n]*\s)?(?![\"'])([\w.@-]*)(?:\$\((?!mktemp|pwd|cd |git rev-parse)|`)"


def cut_host(head, ctx):
    """`scp a u@$(cat ip):/srv`, `ssh $(cat ip) reboot`: an unquoted substitution where a host may stand."""
    return re.search(CUT % head, ctx.text) is not None


def check_copy(head, argv, ctx, findings, dev):
    one_arg = {"scp": {"-c", "-D", "-F", "-i", "-J", "-l", "-o", "-P", "-S", "-X"},
               "rsync": {"-e", "--rsh", "-f", "--filter", "--exclude", "--include", "--exclude-from",
                         "--include-from", "--files-from", "-B", "--block-size", "-T", "--temp-dir",
                         "--rsync-path", "--log-file", "--partial-dir", "--chmod", "--chown",
                         "--password-file", "--out-format", "-M", "--remote-option", "--timeout", "--contimeout", "--bwlimit",
                         "--info", "--debug", "--link-dest", "--copy-dest", "--compare-dest", "--backup-dir", "--suffix", "--max-size",
                         "--min-size", "--max-delete", "--port", "--sockopts", "--modify-window", "--compress-level", "--compress-choice",
                         "--checksum-choice", "--iconv", "--address", "--stop-after", "--log-file-format", "--usermap", "--groupmap"}}.get(head, set())
    args, ops, i = [w for a in argv[1:] for w in spread(a, ctx)], [], 0
    while i < len(args):
        a = args[i]
        if a in one_arg or re.fullmatch(r"-[A-Za-z]{2,}", a) and "-" + a[-1] in one_arg and not any("-" + c in one_arg for c in a[1:-1]):
            i += 2
            continue
        if not a.startswith("-") or a == "-":
            ops.append(a)
        i += 1
    unseen = [a for a in ops if a.startswith("$") and not local_variable(a, ctx)]
    if cut_host(head, ctx):
        findings.add(ASK, "remote", "`%s` copies to or from a place another command prints, which this guard cannot see." % head)
    if len(ops) < 2:
        if unseen:
            findings.add(ASK, "remote", "`%s` copies to or from `%s`, which this guard cannot see." % (head, unseen[0]))
        return
    *sources, dest = ops
    dest_host = remote_operand(dest)
    if dest in unseen and not (head == "rsync" and any(remote_operand(x) for x in sources)):
        dest_host = dest  # one end of an rsync is this machine, so after a remote source it is a folder here
    if head == "rsync" and not re.search(r"[/.$~]", dest):
        dest_host = dest_host or next((h for h in map(remote_operand, sources[1:]) if h), None)  # `x prod:/srv --an-option-not-known-here y`
    if dest_host and not remote_exempt(dest_host, dev):
        findings.add(ASK, "remote", REMOTE_MSG % ("%s to %s" % (head, dest), dest_host, ", ".join(sorted(dev)) or "none set"))
    for s in sources:
        host = remote_operand(s)
        if not host or remote_exempt(host, dev):
            continue
        path = s.split(":", 1)[1]
        if remote_secret_path(path):
            findings.add(ASK, "remote", "`%s %s` would copy a secrets file off `%s`." % (head, s, host))
        if head == "rsync" and any(a in ("-M", "--remote-option") or a.startswith(("--rsync-path", "--remote-option=", "-M-")) for a in args):
            findings.add(ASK, "remote", REMOTE_MSG % ("rsync with a remote command or option", host, ", ".join(sorted(dev)) or "none set"))
    if head == "rsync" and "--remove-source-files" in args:
        for s in sources:
            host = remote_operand(s) or (s if s in unseen else None)
            if host and not remote_exempt(host, dev):
                findings.add(ASK, "remote", REMOTE_MSG % ("rsync --remove-source-files", host, ", ".join(sorted(dev)) or "none set"))


def aws_words(argv):
    """The service and the verb: `aws --profile p ssm send-command` -> ("ssm", "send-command")."""
    words, args = [], list(argv[1:])
    at = next((i for i, a in enumerate(args[:-1]) if a in ("ssm", "ec2") and re.match(r"[a-z]+(-|$)", args[i + 1])), None)
    if at is not None:
        return tuple(args[at:at + 2])  # whatever options stand in front, in a variable too
    while args and len(words) < 2:
        word = args.pop(0)
        if word in ("--profile", "--region", "--output", "--endpoint-url", "--query", "--color", "--ca-bundle", "--cli-read-timeout", "--cli-connect-timeout"):
            del args[:1]
        elif not word.startswith("-"):
            words.append(word)
    return tuple(words)


def check_aws(argv, findings):
    pair = aws_words(argv)
    if pair[:1] in (("ssm",), ("ec2",)) and len(pair) == 2 and not re.match(r"(describe|get|list|search)-|help$|wait$", pair[1]) \
            or pair[:1] == ("ec2-instance-connect",):
        findings.add(ASK, "remote", "`aws %s` changes an instance or runs commands on one; every host but this machine's dev hosts"
                                    " is read-only without the user's explicit permission for this action." % " ".join(pair))


def check_remote(head, argv, ctx, findings):
    if not enabled(HOOK + ":remote"):
        return
    if head in MANY_HOSTS and len(argv) > 2:
        findings.add(ASK, "remote", "`%s` runs commands on other hosts." % " ".join(argv)[:120])
    dev = remote_dev_hosts()
    if head == "ssh":
        check_ssh(argv, ctx, findings, dev)
    elif head in ("scp", "rsync"):
        check_copy(head, argv, ctx, findings, dev)
    elif head in ("sftp", "mosh", "ssh-copy-id", "sshfs"):
        host = remote_host(next((a for a in argv[1:] if not a.startswith("-")), ""))
        if host and not remote_exempt(host, dev):
            findings.add(ASK, "remote", REMOTE_MSG % (head, host, ", ".join(sorted(dev)) or "none set"))
    elif head == "aws":
        check_aws(argv, findings)


# --------------------------------------------------------------------------
# Secret scan on commit

SECRET_DENY = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b"), "GitHub fine-grained token"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "Anthropic API key"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "Slack token"),
    (re.compile(r"\bsk_live_[A-Za-z0-9]{20,}"), "Stripe live key"),
]
SECRET_ASK = re.compile(
    r"(?i)\b(api[_-]?key|api[_-]?secret|secret[_-]?key|secret|passphrase|private[_-]?key|access[_-]?token|auth[_-]?token|password)"
    r"\b[\"']?\s*[:=]\s*[\"']([A-Za-z0-9/+_\-=.]{16,})[\"']"
)
PLACEHOLDER = re.compile(r"(?i)(example|changeme|dummy|placeholder|your[_-]|xxxx|test|fake|sample|<|\$\{|\{\{)")
SECRET_FILES = ["*.pem", "*.p12", "*.pfx", "*.key", "id_rsa", "id_rsa.*", "id_ed25519", "id_ed25519.*", ".env", ".env.*"]
SECRET_FILE_OK = [".env.example", ".env.sample", ".env.template", "*.pub"]


def is_secret_file(path):
    name = os.path.basename(path)
    if any(fnmatch.fnmatch(name, p) for p in SECRET_FILE_OK):
        return False
    return any(fnmatch.fnmatch(name, p) for p in SECRET_FILES)


def scan_lines(lines, origin, findings):
    for line in lines:
        for rx, label in SECRET_DENY:
            if rx.search(line):
                findings.add(DENY, "secrets", "Commit would add a %s (%s). Remove it and use env vars or a secret manager." % (label, origin))
                return
        m = SECRET_ASK.search(line)
        if m and not PLACEHOLDER.search(m.group(2)):
            findings.add(ASK, "secrets", "Commit may add a hard-coded `%s` value (%s)." % (m.group(1), origin))
            return


def scan_diff(diff, findings):
    current = "?"
    added = {}
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("diff --git"):
            current = line.split(" b/", 1)[-1]
            if is_secret_file(current):
                findings.add(DENY, "secrets", "Commit would add `%s`, which looks like a secrets file." % current)
        elif line.startswith("+") and not line.startswith("+++"):
            added.setdefault(current, []).append(line[1:])
    for path, lines in added.items():
        scan_lines(lines, path, findings)


def check_conflict_markers(repo, findings):
    top = git_out(repo, "rev-parse", "--show-toplevel").strip()
    if not top:
        return
    staged = git_out(top, "diff", "--cached", "-U0", "--no-color", "--no-ext-diff")
    if re.search(r"^\+(<{7} |={7}$|>{7} )", staged, re.M):
        findings.add(DENY, "conflict-markers", "The index holds conflict markers: resolve the file and stage it again (a merge commit shipped with them on 2026-11-06).")


def check_commit_secrets(args, repo, ctx, findings):
    if not enabled(HOOK + ":secrets"):
        return
    top = git_out(repo, "rev-parse", "--show-toplevel").strip()
    if not top:
        return
    diffs = [git_out(top, "diff", "--cached", "-U0", "--no-color", "--no-ext-diff")]
    commit_all = any(a in ("-a", "--all") or (short_cluster(a) and "a" in a) for a in args)
    if commit_all or ctx.add_all:
        diffs.append(git_out(top, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD"))
    elif ctx.added_paths:
        diffs.append(git_out(top, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD", "--", *ctx.added_paths))
    for d in diffs:
        scan_diff(d[: 4 * 1024 * 1024], findings)
    if ctx.add_all or ctx.added_paths:
        untracked = git_out(top, "ls-files", "--others", "--exclude-standard").splitlines()
        wanted = set(ctx.added_paths or [])
        for rel in untracked:
            full = os.path.realpath(os.path.join(top, rel))
            if not ctx.add_all and not any(full == w or full.startswith(w.rstrip("/") + "/") for w in wanted):
                continue
            if is_secret_file(rel):
                findings.add(DENY, "secrets", "Commit would add `%s`, which looks like a secrets file." % rel)
                continue
            try:
                if os.path.getsize(full) > 512 * 1024:
                    continue
                with open(full, encoding="utf-8", errors="strict") as fh:
                    scan_lines(fh.read().splitlines(), rel, findings)
            except (OSError, UnicodeDecodeError):
                continue


# --------------------------------------------------------------------------
# Secrets on screen, the dev-box launcher, chain broadcasts, per-agent rules

READ_HEADS = {"cat", "head", "tail", "less", "more", "bat", "grep", "egrep", "fgrep", "zgrep", "rg", "sed", "awk", "gawk",
              "mawk", "nawk", "strings", "xxd", "od", "hexdump", "base64", "cut", "sort", "nl", "tac"}
DEVBOX_API = "api/workstations"
# Commands that only carry or search text: a commit message or a grep for the path is not a call.
DEVBOX_TEXT_HEADS = {"git", "gh", "echo", "printf", "grep", "egrep", "fgrep", "rg", "sed", "awk", "cat", "ls", "find"}
LOCAL_RPC = re.compile(r"(?i)^(https?://|wss?://)?(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|anvil|l|localnet)(:\d+)?(/.*)?$")
RPC_OPTS = ("--rpc-url", "-r", "--fork-url", "--url", "-u", "--provider.cluster")


# Readers whose first operand is a pattern or a script, not a file, unless one
# of these options carried it. A word that is not a file must not be read as one:
# `grep 'alert.key' src` names no key file.
PATTERN_OPTS = {
    "grep": {"-e", "-f", "--regexp", "--file"},
    "rg": {"-e", "-f", "--regexp", "--file"},
    "sed": {"-e", "-f", "--expression", "--file"},
    "awk": {"-f", "-e", "--file", "--source"},
}
# Of those, the ones whose value is itself a file the command reads.
FILE_OPTS = {"-f", "--file"}
# Their options that take the next word as a value, which is never a file to print.
VALUE_OPTS = {
    "grep": PATTERN_OPTS["grep"] | {
        "-m", "-A", "-B", "-C", "-d", "-D", "--max-count", "--after-context", "--before-context", "--context",
        "--include", "--exclude", "--exclude-dir", "--exclude-from", "--label", "--group-separator", "--binary-files",
        "--devices", "--directories",
    },
    "rg": PATTERN_OPTS["rg"] | {
        "-g", "-t", "-T", "-m", "-A", "-B", "-C", "-j", "-M", "-r", "-E", "-d", "--glob", "--iglob", "--type", "--type-not",
        "--max-count", "--after-context", "--before-context", "--context", "--threads", "--max-columns", "--replace",
        "--encoding", "--max-depth", "--maxdepth", "--max-filesize", "--sort", "--sortr", "--color", "--colors", "--pre",
        "--pre-glob", "--engine", "--ignore-file", "--type-add", "--type-clear", "--path-separator", "--context-separator",
        "--dfa-size-limit", "--regex-size-limit", "--hyperlink-format", "--field-context-separator",
        "--field-match-separator", "--hostname-bin", "--generate",
    },
    "sed": PATTERN_OPTS["sed"] | {"-l", "--line-length"},
    "awk": PATTERN_OPTS["awk"] | {"-F", "-v", "-i", "-l", "--field-separator", "--assign", "--include", "--load"},
}
ALIASES = {"egrep": "grep", "fgrep": "grep", "zgrep": "grep", "gawk": "awk", "mawk": "awk", "nawk": "awk"}
# Globs that narrow a recursive search to files: one that asks for a secrets file reads it.
INCLUDE_OPTS = {"grep": {"--include"}, "rg": {"-g", "--glob", "--iglob"}}
SECRET_SAMPLES = (".env", ".env.local", "id_rsa", "id_ed25519", "x.key")
# A glob that takes these in as well (`*`, `.*`) narrows nothing: it is no request for a secrets file.
ORDINARY_SAMPLES = ("main.rs", "README.md", "config.yaml", "notes.txt", ".gitignore")


def secret_glob(glob_word, fold=False):
    """True when an include glob asks for secrets files in particular."""
    name = glob_word.rsplit("/", 1)[-1]
    if fold:
        name = name.lower()
    if not name or glob_word.startswith("!"):
        return False
    if is_secret_read(name):
        return True
    return any(fnmatch.fnmatch(s, name) for s in SECRET_SAMPLES) and not any(fnmatch.fnmatch(s, name) for s in ORDINARY_SAMPLES)


def read_operands(head, argv):
    """The words of a reader's command line that name files it reads, and the
    include globs it was given as (glob, case-insensitive) pairs."""
    key = ALIASES.get(head, head)
    values, patterns, includes = VALUE_OPTS.get(key, set()), PATTERN_OPTS.get(key, set()), INCLUDE_OPTS.get(key, set())
    files, globs, pattern_given, take, literal = [], [], key not in PATTERN_OPTS, None, False

    def value(opt, word):
        if opt in includes:
            globs.append((word, opt == "--iglob"))
        elif opt == "--type-add":  # `name:glob,glob`
            globs.extend((g, False) for g in word.partition(":")[2].split(","))
        elif opt in FILE_OPTS or (key == "awk" and opt in ("-i", "--include", "-l", "--load")):
            files.append(word)  # a file the command reads: awk echoes a source line it cannot parse

    for a in argv[1:]:
        if take is not None:
            value(take, a)
            take = None
        elif literal or not a.startswith("-") or a == "-":
            if pattern_given:
                files.append(a)
            pattern_given = True  # else this word was the pattern or the script
        elif a == "--":
            literal = True
        elif a.startswith("--"):
            opt, eq, word = a.partition("=")
            pattern_given = pattern_given or opt in patterns
            if eq:
                value(opt, word)
            elif opt in values:
                take = opt
        else:
            # A cluster: the first letter that takes a value ends it, with the value attached or next.
            for i, ch in enumerate(a[1:], start=1):
                opt = "-" + ch
                if opt in values:
                    pattern_given = pattern_given or opt in patterns
                    if a[i + 1:]:
                        value(opt, a[i + 1:])
                    else:
                        take = opt
                    break
    return files, globs


def check_secret_read(head, argv, reads, ctx, findings):
    if head not in READ_HEADS or ctx.agent in agent_policy.ENV_READ_OK:
        return
    files, globs = read_operands(head, argv)
    hit = next((a for a in files + list(reads) if is_secret_read(a)), None)
    if hit is None:
        fold_all = "--glob-case-insensitive" in argv
        hit = next((g for g, fold in globs if secret_glob(g, fold or fold_all)), None)
    if hit is not None:
        findings.add(DENY, "secret-read", "`%s %s` would print a secrets file into the transcript. Read the variable"
                                          " names from `.env.example`, or ask the user for the value you need." % (head, os.path.basename(hit)))


# --------------------------------------------------------------------------
# The harness's own files

HARNESS_MSG = (
    "`%s` would change `%s`, part of the Claude Code harness (its settings or a guard hook). A guard changes in a"
    " pull request the user reads; say what you want changed and why."
)
# Commands that change each file they are given.
HARNESS_WRITERS = {
    "tee", "rm", "unlink", "shred", "truncate", "chmod", "chown", "chgrp", "touch", "patch",
    "vi", "vim", "nvim", "ex", "ed", "nano", "emacs",
}
# Of those, the ones that take what lies under a directory with it.
HOLDER_WRITERS = {"rm", "chmod", "chown", "chgrp"}
# Commands whose last operand, or `-t` value, is where they write.
COPIERS = {"cp", "mv", "install", "ln", "rsync", "scp"}
# Options whose value is a file or a directory the command writes into.
OUTPUT_OPTS = {
    "dd": ("of",), "curl": ("-o", "--output", "--output-dir"), "wget": ("-O", "--output-document", "-P", "--directory-prefix"),
    "tar": ("-C", "--directory"), "unzip": ("-d",), "sort": ("-o", "--output"), "patch": ("-d", "--directory", "-o", "--output"),
}
SED_INPLACE = re.compile(r"^-[A-Za-z]*i|^--in-place")
PERL_INPLACE = re.compile(r"^-(?![MmIFxVDC])[A-Za-z0-9]*i")
GIT_TREE_WRITES = {"checkout", "restore", "clean", "rm"}
GIT_PATH_WRITES = {"mv", "stash"}
# Interpreters and the options that carry code inline. The code is opaque: it
# is a write when it holds something that writes and names a harness path.
INLINE_OPTS = {"python": ("-c",), "perl": ("-e", "-E"), "ruby": ("-e",), "node": ("-e", "--eval", "-p", "--print"), "php": ("-r",)}
WRITE_HINT = re.compile(
    r"open\s*\([^)]*,\s*['\"][rwaxbt+]*[wax+]|['\"]\s*>|>\s*['\"]|\bwrite|unlink|\bremove|\bdelete|rmtree|\brename"
    r"|replace\s*\(|truncate|chmod|chown|symlink|shutil|os\.system|subprocess|writeFile|appendFile|file_put_contents"
)
STRING = re.compile(r"""(['"])((?:(?!\1).)*)\1""")


def harness_spellings():
    """The harness paths as the text of a command would spell them."""
    dirs, settings = harness_files()
    out = set()
    for home in {os.path.realpath(os.path.expanduser("~")), os.path.expanduser("~")}:
        for p in dirs + settings + [os.path.join(home, ".claude", "hooks"), os.path.join(home, ".claude", "settings.json")]:
            out.add(p)
            if p.startswith(home + os.sep):
                out.update(prefix + p[len(home):] for prefix in ("~", "$HOME", "${HOME}"))
    return out


def code_names_harness(code, cwd):
    """The harness path a piece of inline code names, by any spelling or as a
    quoted path that resolves into it, else None."""
    for s in sorted(harness_spellings(), key=len, reverse=True):
        if re.search(re.escape(s) + r"(?![\w.-])", code):
            return s
    for _, literal in STRING.findall(code):
        if literal and not any(c.isspace() for c in literal) and ("/" in literal or literal.endswith((".py", ".json"))):
            try:
                if in_harness(resolve(cwd, literal)):
                    return literal
            except (ValueError, OSError):
                continue
    return None


def git_paths(argv, ctx):
    """(base directory, subcommand, arguments) of a git command."""
    i, repo = 1, ctx.cwd
    while i < len(argv) and argv[i].startswith("-"):
        opt, eq, value = argv[i].partition("=")
        if opt in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") and not eq and i + 1 < len(argv):
            value = argv[i + 1]
            i += 1
        if opt in ("-C", "--work-tree") and value:
            try:
                repo = resolve(repo, value)
            except (ValueError, OSError):
                pass
        i += 1
    if i >= len(argv):
        return repo, None, []
    return repo, argv[i], argv[i + 1:]


def option_values(argv, names):
    """The values a command line gives to the named options: `-o X`, `-oX`, `--output X`, `--output=X`, `of=X`."""
    out = []
    for i, a in enumerate(argv[1:], start=1):
        for name in names:
            if a == name and i + 1 < len(argv):
                out.append(argv[i + 1])
            elif name.startswith("--") and a.startswith(name + "="):
                out.append(a[len(name) + 1:])
            elif not name.startswith("-") and a.startswith(name + "="):
                out.append(a[len(name) + 1:])
            elif len(name) == 2 and name.startswith("-") and a.startswith(name) and len(a) > 2 and not a.startswith("--"):
                out.append(a[2:])
            elif len(name) == 2 and name.startswith("-") and short_cluster(a) and a.endswith(name[1]) and i + 1 < len(argv):
                out.append(argv[i + 1])  # the last letter of a cluster: `curl -so FILE`
    return out


def writes_here(head, argv):
    """True for a download, an unpacking or a patch that lands in the working directory."""
    if head == "tar":
        return "--extract" in argv or "--get" in argv or (len(argv) > 1 and "x" in argv[1].split("=")[0] and not argv[1].startswith("--"))
    if head == "curl":
        return any(a in ("--remote-name", "--remote-name-all") or (short_cluster(a) and "O" in a) for a in argv[1:])
    return head in ("unzip", "patch", "wget")


def check_harness(head, argv, writes, ctx, findings):
    """Ask before a shell command writes to the live harness: its settings files
    and the hooks' directories (`_common.harness_files`).

    It knows the plain ways to write a file: a redirect, an editor in place, a
    copy or a move onto it, a removal or a change of mode, a download or an
    archive unpacked onto it, a git checkout of its path, and inline
    interpreter code that names it and writes. Reading a hook, running one and
    running its tests are not writes. A text check sees no further: a writer
    not named here, a script file or a here-document that does the writing, a
    path a command computes, and a git operation on the whole tree pass."""

    def expand(word, base):
        """The real paths a word names: its own, or those a glob in it matches."""
        try:
            path = resolve(base, word)
            if any(c in word for c in "*?["):
                return [os.path.realpath(p) for p in glob.glob(path)] or [path]
            return [path]
        except (ValueError, OSError):
            return []

    def named(words, base=None, holders=False):
        for w in words:
            if w and any(in_harness(p) or (holders and holds_harness(p)) for p in expand(w, base or ctx.cwd)):
                return w
        return None

    target = named(writes)
    if target is None and argv:
        key = ALIASES.get(head, head)
        operands = [a for a in argv[1:] if not a.startswith("-")]
        if head in COPIERS:
            dests = option_values(argv, ("-t", "--target-directory"))
            dests = dests or operands[-1:]
            sources = [o for o in operands if o not in dests]
            names = [os.path.basename(s.rstrip("/")) for s in sources]
            # A copy into a directory lands on <directory>/<name of the source>; `ln -s target` lands in the working directory.
            landed = [os.path.join(d, n) for d in dests for n in names if n not in ("", ".", "..")]
            if len(operands) == 1:
                landed.append(os.path.basename(operands[0].rstrip("/")))
            # `rsync src/ dest`, `cp -T src dest` and `cp src/. dest` pour the source's contents into the destination itself.
            pours = any(s.endswith("/.") or (head == "rsync" and s.endswith("/")) for s in sources) or any(
                a == "--no-target-directory" or (short_cluster(a) and "T" in a) for a in argv[1:])
            target = named(dests) or named(landed, holders=True) or (named(dests, holders=True) if pours else None)
            if target is None and (head == "mv" or "--remove-source-files" in argv):
                target = named(sources, holders=True)
        elif head == "git":
            repo, sub, args = git_paths(argv, ctx)
            paths = args[args.index("--") + 1:] if "--" in args else [a for a in args if not a.startswith("-")]
            staged_only = any(a in ("--staged", "-S", "--cached") for a in args) and not any(a in ("--worktree", "-W") for a in args)
            if sub in GIT_TREE_WRITES and not staged_only:
                target = named(paths, base=repo, holders=True)
            elif sub in GIT_PATH_WRITES:
                target = named(paths, base=repo)
        elif head in HARNESS_WRITERS:
            if head in ("touch", "truncate"):  # `-r FILE` only reads FILE's times or size
                skip = set(option_values(argv, ("-r", "--reference")))
                operands = [o for o in operands if o not in skip]
            target = named(operands, holders=head in HOLDER_WRITERS)
        elif (key == "sed" and any(SED_INPLACE.match(a) for a in argv[1:])) or (
            head in ("perl", "ruby") and any(PERL_INPLACE.match(a) for a in argv[1:])) or (
            key == "awk" and "inplace" in option_values(argv, ("-i", "--include"))) or (
            head == "yq" and any(a.startswith("--inplace") or (short_cluster(a) and "i" in a) for a in argv[1:])):
            target = named(operands)
        if target is None and head in OUTPUT_OPTS:
            outputs = option_values(argv, OUTPUT_OPTS[head])
            target = named(outputs)
            # Given no place to write, these write into the working directory.
            if target is None and not outputs and writes_here(head, argv) and in_harness(os.path.realpath(ctx.cwd)):
                target = os.path.basename(ctx.cwd)
        # Inline code: opaque, so a write when it holds something that writes and names the harness.
        flags = INLINE_OPTS.get("python" if re.match(r"^python[0-9.]*$", head) else head, ())
        for j, a in enumerate(argv[1:], start=1):
            code = None
            if a in flags and j + 1 < len(argv):
                code, rest = argv[j + 1], argv[j + 2:]
            elif flags and short_cluster(a) and "-" + a[-1] in flags and j + 1 < len(argv):
                code, rest = argv[j + 1], argv[j + 2:]
            elif any(len(f) == 2 and a.startswith(f) and len(a) > 2 for f in flags):
                code, rest = a[2:], argv[j + 1:]
            if code is not None:
                if target is None and WRITE_HINT.search(code):
                    target = code_names_harness(code, ctx.cwd) or named([r for r in rest if not r.startswith("-")])
                break
    if target is not None:
        findings.add(ASK, "harness", HARNESS_MSG % (head or ">", os.path.basename(target.rstrip("/")) or target))


def check_devbox(head, argv, findings):
    if head in DEVBOX_TEXT_HEADS or head == "devbox.py":
        return
    if any(DEVBOX_API in a for a in argv):
        findings.add(DENY, "devbox", "The dev-box launcher API is called only through `~/.claude/scripts/devbox.py`, never directly.")


def rpc_is_local(argv, assigns):
    for i, a in enumerate(argv):
        for opt in RPC_OPTS:
            if a == opt and i + 1 < len(argv):
                return bool(LOCAL_RPC.match(argv[i + 1]))
            if a.startswith(opt + "="):
                return bool(LOCAL_RPC.match(a.split("=", 1)[1]))
    env = assigns.get("ETH_RPC_URL") or os.environ.get("ETH_RPC_URL") or ""
    return bool(env and LOCAL_RPC.match(env))


def check_broadcast(head, argv, assigns, ctx, findings):
    words = [a for a in argv[1:] if not a.startswith("-")]
    what = None
    if head == "cast" and words[:1] in (["send"], ["publish"]):
        what = "cast " + words[0]
    elif head == "forge" and words[:1] in (["script"], ["create"]) and "--broadcast" in argv:
        what = "forge %s --broadcast" % words[0]
    elif head == "solana" and words[:2] in (["program", "deploy"], ["program", "upgrade"], ["program", "set-upgrade-authority"]):
        what = "solana " + " ".join(words[:2])
    elif head == "anchor" and words[:1] in (["deploy"], ["upgrade"]):
        what = "anchor " + words[0]
    if not what or rpc_is_local(argv, assigns):
        return
    if ctx.agent in agent_policy.NO_BROADCAST:
        findings.add(DENY, "broadcast", "`%s` would sign and send to a network; `%s` runs proofs on a local fork or in-process VM only." % (what, ctx.agent))
    else:
        findings.add(ASK, "broadcast", "`%s` signs and sends a transaction to a network that is not a local node. Say which chain and why; the user decides." % what)


def check_agent_commands(raw, argv, ctx, findings):
    if not ctx.agent:
        return
    for level, check, msg in agent_policy.command_rules(ctx.agent, " ".join(raw), " ".join([os.path.basename(argv[0])] + argv[1:])):
        findings.add(DENY if level == agent_policy.DENY else ASK, check, msg)


# --------------------------------------------------------------------------


def note_words(text, ctx):
    """Keep each word of `text` as the shell has it beside the form tokenize() gives it, which turns a
    newline and a backquote into ` ; `: what runs on a host is judged from the first."""
    written = strip_heredocs(text)
    ctx.unread = ctx.unread or remote_read.has_dollar_quotes(written)
    ctx.operators = ctx.operators or -1 < written.find("ssh") < remote_read.last_quoted_operator(written)
    try:
        lex = shlex.shlex(written, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""  # `a#b` and `${#x}` are words; comments are gone by now
        words = list(lex)
    except ValueError:
        return  # a word not noted is not a read
    for word in words:
        parsed = FD_NUMBER.sub("", word).replace("`", " ; ").replace("\n", " ; ")
        ctx.words[parsed] = word if ctx.words.get(parsed, word) == word else None


def note_vars(assigns, ctx):
    """`vars` holds the value of a name that has one; `many` holds every value a name was given."""
    for name, value in assigns.items() if isinstance(assigns, dict) else assigns:
        seen = ctx.many.setdefault(name, [])
        # `SSH="${SSH:-ssh}"`, `SSH="$SSH -i key"`: the value built on the one before it.
        value = re.sub(r"\$(?:\{%s(?:\[[@*]\])?(?::?-([^{}]*))?\}|%s\b)" % (name, name), lambda m: (seen[-1] if seen else "") or m.group(1) or "", value)
        value = "" if value == "$" or value.startswith("$(") else value  # what a command printed: not seen
        if value not in seen:
            ctx.many[name] = seen + [value]
        ctx.vars[name] = value if len(ctx.many[name]) == 1 else None


VARIABLE = re.compile(r"\$(?:\{(\w+)(?:\[[@*]\]|:?-([^{}$`]*))?\}|(\w+))")
ELEMENT = re.compile(r"\$\{(\w+)\[[^@*\]]+\]\}")


def lone(word):
    return VARIABLE.fullmatch(word) or ELEMENT.fullmatch(word)


def alternatives(word, ctx):
    """`word` once for each value its variables may hold, the words of a loop apart; one not seen stays `$x`."""
    out = [word]
    for m in VARIABLE.finditer(word):
        name = m.group(1) or m.group(3)
        held = ctx.passed if name.isdigit() and ctx.passed else ctx.many.get(name) or [m.group(2) or ""]
        found = [w for v in held for w in v.split() or [m.group(0)]]
        out = [o.replace(m.group(0), w) for o in out for w in dict.fromkeys(found)][:40]
    return out


def meanings(word, ctx):
    """Every text the lone variable `word` may stand for; nothing when one of them cannot be seen."""
    m = ELEMENT.fullmatch(word)
    if m:  # `"${COMMANDS[0]}"`: any of its words
        try:
            return [w for v in ctx.many.get(m.group(1)) or [""] for w in shlex.split(v) or [""]]
        except ValueError:
            return [""]
    m = VARIABLE.fullmatch(word)
    if not m:
        return []
    found = ctx.many.get(m.group(1) or m.group(3)) or [m.group(2) or ""]
    return found if all(found) and len(found) <= 8 else [v for v in found if v] + [""]


def judge_variable(word, rest, text, ctx, findings, depth, remote_only=False):
    """Judge a command held in a variable, whatever it was set to; ask when that is not seen and a host is in play."""
    for value in meanings(word, ctx) or [""]:
        if value and value != word:
            shown = " ".join([value] + [shlex.quote(ctx.words.get(a) or a) for a in rest])
            analyze(shown, ctx, findings, depth + 1, remote_only, shown)
        elif script_scan.NAMES_HOST_COMMAND.search(text):
            findings.add(ASK, "remote", "`%s` is run as a command; this guard cannot see what it holds, and a route to a host is named beside it." % word)


def names_remote_py(word, ctx):
    """`$R` after `R=~/.claude/scripts/remote.py` in the same command."""
    m = re.fullmatch(r"\$\{?(\w+)\}?", word)
    return m is not None and os.path.basename(ctx.vars.get(m.group(1)) or "") == "remote.py"


def runs_stdin(argv):
    """A shell with no command string and no script: what it runs comes in on its standard input."""
    args = [a for i, a in enumerate(argv[1:]) if argv[i] not in ("-o", "-O")]
    if any(short_cluster(a) and "c" in a for a in args):
        return False
    return any(short_cluster(a) and "s" in a for a in args) or all(a.startswith("-") for a in args)


def expand(word, ctx):
    """`word` with the variables this command has set."""
    return VARIABLE.sub(lambda m: ctx.vars.get(m.group(1) or m.group(3)) or m.group(2) or m.group(0), word)


def spread(word, ctx):
    """The words a lone variable holds, `"${ARGS[@]}"`; else the word itself, expanded."""
    shown = expand(word, ctx)
    if shown == word or not VARIABLE.fullmatch(word):
        return [shown]
    try:
        return [expand(w, ctx) for w in shlex.split(shown)]
    except ValueError:
        return shown.split()


def written(words, ctx):
    return " ".join(ctx.words.get(w) or w for w in words)


def read_script(path):
    """The text of a script, or None for what is not one."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(4 << 20)
    except OSError:
        return None
    return None if b"\0" in data[:4096] else data.decode("utf-8", "replace")


def literal_texts(text, ctx):
    """What the command itself writes down and could run later: here-documents, and the words of echo and printf."""
    out = list(shell_scan.scan(text).stdin)
    for raw in split_simple_commands(text):
        argv, _ = unwrap(raw, Findings())
        if argv and argv[0] in ("echo", "printf"):
            out.append(written([a for a in argv[1:] if not re.fullmatch("-[neE]+", a)], ctx).replace("\\n", "\n"))
    return out


PROJECT_RUNNERS = {"uv", "poetry", "pipenv", "pdm", "hatch", "rye"}


def check_script(head, argv, text, ctx, findings):
    """Judge the program a command runs: a shell script, Python code or file, a just or make recipe. A command on a host
    that is not a read asks, and a merge or a push to a protected branch is denied, as if typed; the rest is logged."""
    if head in PROJECT_RUNNERS and "run" in argv:
        # `uv run python x.py`, `uv run --with x x.py`: what follows is a command, or a Python program.
        argv = argv[argv.index("run") + 1:]
        at = next((i for i, a in enumerate(argv) if a == "-" or INTERPRETERS.match(a) or a in SHELLS or a.endswith(".py")), 0)
        argv = argv[at:] or ["true"]
        argv = argv if argv[0] != "-" and not argv[0].endswith(".py") else ["python3"] + argv
        head = os.path.basename(argv[0])
    args, python = argv[1:], head.startswith("python")
    operands = [a for a in args if not a.startswith("-")]
    if head in ("source", ".") and operands:
        body = read_script(resolve(ctx.cwd, expand(operands[0], ctx))) or ""
        note_vars({m.group(1): m.group(2).strip("\"'") for m in re.finditer(r"^\s*(?:export\s+)?(\w+)=(\"(?:[^\"$`]|\$(?!\())*\"|'[^']*'|(?:[^\s\"'$`;]|\$(?!\())+)\s*$", body, re.M)}, ctx)
    if head in SHELLS:
        if runs_stdin(argv) or any(short_cluster(a) and "n" in a and "c" not in a for a in args):
            return  # `bash -n` runs nothing
        operands = [a for i, a in enumerate(args) if not a.startswith(("-", "+")) and not (i and re.fullmatch(r"[-+]\w*[oO]|--(rcfile|init-file)", args[i - 1]))]
    elif python and "-c" in args[:-1]:
        code = args[args.index("-c") + 1]
        return judge_program("python3 -c", ctx.words.get(code) or code, "python", ctx, findings)
    elif python and "-m" not in args and next((a for a in args if a == "-" or not a.startswith("-")), "-") == "-":
        for body in shell_scan.scan(text).stdin:
            judge_program("python3 -", body, "python", ctx, findings)
        return
    elif python and "-m" in args[:-1]:
        module = args[args.index("-m") + 1].replace(".", "/")
        for name in (module + ".py", module + "/__main__.py"):
            if os.path.isfile(resolve(ctx.cwd, name)):
                judge_file(name, "python", text, ctx, findings)
        return
    elif INTERPRETERS.match(head) or head == "awk":
        code = [ctx.words.get(a) or a for a in args] if head == "awk" or not operands or any(a in ("-e", "-E", "-r", "--eval") for a in args) else []
        for body in code + ([] if operands else list(shell_scan.scan(text).stdin)):
            judge_program(head, body, "other", ctx, findings)
    elif head in ("just", "make"):
        return check_recipe(head, args, text, ctx, findings)
    elif head in ("at", "batch", "crontab"):
        bodies = list(shell_scan.scan(text).stdin) if "-f" not in args and (head != "crontab" or "-" in args) else []
        if head == "crontab" and operands:
            bodies.append(read_script(resolve(ctx.cwd, expand(operands[-1], ctx))) or "")
        for body in bodies:
            judge_program(head, script_scan.schedule(body) if head == "crontab" else body, "shell", ctx, findings)
    elif head in READS_FILES or head in script_scan.ROUTES or head == "aws":
        return
    runs = head in SHELLS or INTERPRETERS.match(head) or head in ("source", ".")
    for n, word in enumerate([argv[0]] * (not runs) + args):
        # A launcher may take its command as one word: `tmux new 'bash w.sh 2>&1 | tee log'`.
        for name in [word] if not re.search(r"\s", word) else re.findall(r"[^\s;|&<>()'\"]+", word) if not runs else []:
            first = bool(operands) and word == operands[0] and runs or n == 0 and not runs and "/" in name
            for one in alternatives(name, ctx) if first else [expand(name, ctx)]:
                judge_file(one, "python" if python and first else "shell" if runs and head in SHELLS | {"source", "."} and first else "",
                           text, ctx, findings, first)


def check_recipe(head, args, text, ctx, findings):
    where, given, names, i = ".", "", [], 0
    while i < len(args):
        m = re.fullmatch(r"(-C|-d|--directory|--working-directory|-f|--file|--justfile|--makefile)(?:=(.*))?|(-C|-f)(.+)", args[i])
        if m:
            option, value = m.group(1) or m.group(3), m.group(2) or m.group(4)
            if value is None:
                i += 1
                value = args[i] if i < len(args) else ""
            if option in ("-f", "--file", "--justfile", "--makefile"):
                given = value
            else:
                where = value
        elif not args[i].startswith("-"):
            names.append(args[i])
        i += 1
    folder = resolve(ctx.cwd, expand(where, ctx))
    kinds = ["justfile", "Justfile", ".justfile"] if head == "just" else ["GNUmakefile", "makefile", "Makefile"]
    folders = [folder]
    while head == "just" and os.path.dirname(folders[-1]) != folders[-1]:
        folders.append(os.path.dirname(folders[-1]))  # just looks in the parents too
    paths = [resolve(ctx.cwd, expand(given, ctx))] if given else [os.path.join(f, k) for f in folders for k in kinds]
    path = next((p for p in paths if os.path.isfile(p)), "")
    bodies = [read_script(path) or ""] if path else []
    for name in script_scan.IMPORTS.findall(bodies[0])[:20] if bodies else []:
        bodies[0] += "\n" + (read_script(resolve(os.path.dirname(path), name)) or "")
    if not path or any(re.search(r"(?<![\w.-])%s\b" % re.escape(k), ctx.command) for k in kinds):
        bodies += list(shell_scan.scan(text).stdin)  # one this command writes
    names = [part for name in names for word in spread(name, ctx) for part in word.split("::")]
    for module in re.findall(r"^mod\??\s+(\w+)\s*$", bodies[0], re.M)[:20] if bodies and head == "just" else []:
        if not any(n.split("::")[0] == module or "$" in n for n in names):
            continue
        bodies += [read_script(p) or "" for p in (os.path.join(os.path.dirname(path), f) for f in (module + ".just", module + "/mod.just", module + "/justfile", module + "/.justfile")) if os.path.isfile(p)]
    key = "%s %s" % (path, " ".join(names))
    if key in ctx.scripts:
        return
    ctx.scripts.add(key)
    cwd, ctx.cwd = ctx.cwd, folder if given or not path else os.path.dirname(path)  # where a recipe runs
    for body in bodies:
        judge_program("%s %s" % (head, " ".join(names[:1])), script_scan.recipe(body, names), "shell", ctx, findings, folder)
    ctx.cwd = cwd


def judge_file(name, kind, text, ctx, findings, runs=True):
    """Judge the file `name` if it is a program; `runs` when the command surely runs it, not only names it."""
    if runs and re.search(r"[\s*?\[]", name) and ";" not in name and not os.path.isfile(resolve(ctx.cwd, name)):
        # `for s in a.sh b.sh; do bash "$s"`, `bash ./w*.sh`: each of them.
        each = [f for w in name.split() for f in (sorted(glob.glob(resolve(ctx.cwd, w)))[:40] if re.search(r"[*?\[]", w) else [w])]
        for one in each[:40]:
            if not re.search(r"[\s*?\[]", one):
                judge_file(one, kind, text, ctx, findings, runs)
        return
    base = os.path.basename(name)
    if runs and ctx.dirs and not name.startswith(("/", "$", "~")):
        dirs, ctx.dirs = ctx.dirs, []
        for d in dirs:  # `for x in a b; do (cd $x && ./w.sh)`
            judge_file(os.path.join(d, name), kind, text, ctx, findings, runs)
        ctx.dirs = dirs
    if runs and kind and "$" in base:
        findings.add(ASK, "remote", "`%s` is run as a script, and this guard cannot see which one that is." % name)
        return
    if not base or base == "remote.py" or len(name) > 500 or not (runs or "/" in name or "." in name):
        return
    path = resolve(ctx.cwd, name)
    if "$" in name or ";" in name or not os.path.isfile(path):
        # `"$HERE/w.sh"`, or a folder this guard lost track of: the same name beside the script, or where the command began.
        path = next((p for p in (os.path.join(d, base) for d in (ctx.here, ctx.cwd, ctx.start) if d) if os.path.isfile(p)), "") \
            if runs or "$" in name or ";" in name or ctx.lost else ""
    own = [os.path.realpath(d) + "/" for d in (_HERE, os.path.join(_HERE, os.pardir, "scripts"), os.path.join(HOME, ".claude", "scripts"))]
    if os.path.realpath(path or "/").startswith(tuple(own)) and not re.search("/tests/", path):
        return  # the harness's own, which a person reviews
    body = read_script(path) if path else None
    first = (body or "").split("\n", 1)[0]
    program = script_scan.SCRIPT.search(base) or first.startswith("#!")
    if not program and not (runs and kind):
        if body is not None or not runs:
            return
    if body is not None and path not in ctx.scripts:
        ctx.scripts.add(path)
        judge_program(name, body, kind or program_kind(base, body), ctx, findings, os.path.dirname(path))
    # A script this same command writes is not on disk yet, or not in this form.
    named = ctx.command.count(base) > 1
    if runs and (body is None or named):
        found = Findings()
        for body in literal_texts(text, ctx):
            judge_program(name, body, kind or program_kind(base, body), ctx, found)
        if not path and named:  # copied or edited into place from a file the command names
            for other in {w for w in re.findall(r"[^\s;|&<>()'\"]+", ctx.command) if script_scan.SCRIPT.search(w) and os.path.basename(w) != base}:
                judge_file(expand(other, ctx), "", "", ctx, found, False)
        # Text that may belong to another file is held to the one rule about hosts.
        findings.items += [item for item in found.items if named or item[1] == "remote"]


def program_kind(name, body):
    first = body.split("\n", 1)[0]
    if name.endswith(".py") or first.startswith("#!") and "python" in first:
        return "python"
    return "shell" if re.search(r"\.(ba|z)?sh$", name) or re.match(r"#!.*\b(ba|z|da|k)?sh\b", first) else "other"


def judge_program(name, text, kind, ctx, findings, here=""):
    if ctx.level > 8 or len(ctx.scripts) > 200:
        findings.add(ASK, "remote", "`%s` is one script too many for this guard to follow: what it runs was not read." % name)
        return
    inside, script = Findings(), Ctx(ctx.cwd, ctx.agent)
    script.level = ctx.level + 1
    script.start, script.here = ctx.cwd, here or ctx.here
    script.in_script, script.scripts, script.vars, script.many = True, ctx.scripts, dict(ctx.vars), dict(ctx.many)
    script.passed = [w for after in re.findall(re.escape(os.path.basename(name)) + r"((?:[ \t]+[\w./:=@%+-]+)+)", ctx.command) for w in after.split()]
    if len(text) > 262144:
        if script_scan.ROUTE_TEXT.search(text):
            inside.add(ASK, "remote", "it is too long to read, and it names a route to a host")
    elif kind == "shell":
        analyze(text, script, inside)
    elif kind == "python":
        for command in script_scan.python_commands(text, not re.match(r"test_|.*_test\.py", os.path.basename(name))):
            analyze(command, script, inside, 1, False, command)
        host = re.search(r"\.(post|put|patch|delete)\(|method\s*=\s*.(POST|PUT|DELETE)", text) and names_read_only_host(text, True)
        if host and re.search(r"\b(requests|httpx|aiohttp|urllib|http\.client)\b", text):
            inside.add(ASK, "remote", "it sends a request that can change something, and names `%s`" % host)
    elif script_scan.STARTS_PROGRAMS.search(text) and script_scan.NAMES_ROUTE.search(text):
        inside.add(ASK, "remote", "it starts programs and names a route to a host")
    if kind != "python" and not inside.items and re.search(r"^(?!\s*(?:#|echo|printf '|//)).*\bssm\s+(start-session|send-command)\b", text, re.M):
        inside.add(ASK, "remote", "it holds `aws ssm start-session` or `send-command`")
    for level, check, msg in inside.items:
        if check == "remote":
            findings.add(ASK, "remote", "`%s` runs this, and it is not a plain read: %s" % (name, msg))
        elif level == DENY and check in ("merge", "push-protected", "force-push"):
            findings.add(DENY, check, "`%s` runs this: %s" % (name, msg))
        else:
            findings.add(ASK, "script", "`%s` holds a command the %s check stops: %s" % (name, check, msg[:160]))


# Commands that take the name of a route as text, and run nothing.
NAMES_ONLY = {"which", "type", "man", "apt", "apt-get", "dpkg", "brew", "pip", "pip3", "pgrep", "pkill", "killall", "ps", "systemctl",
              "service", "whereis", "hash", "tldr", "export", "local", "declare", "readonly", "typeset", "alias", "unset", "set", "true", "false", ":"}
# Commands that read, write or check a program and do not run it.
READS_FILES = HOST_TEXT_HEADS | NAMES_ONLY | {
    "tar", "cp", "mv", "mkdir", "rmdir", "rm", "touch", "ln", "du", "df", "stat", "file", "sort", "uniq", "cut", "tr", "tee", "paste", "join", "comm", "cmp",
    "column", "nl", "tac", "less", "more", "bat", "zcat", "zgrep", "gzip", "gunzip", "xz", "zstd", "zip", "unzip", "chmod", "chown", "readlink", "realpath",
    "basename", "dirname", "sha256sum", "shasum", "md5sum", "xxd", "base64", "cloc", "tokei", "ctags", "tree", "rg", "fd", "shellcheck", "shfmt", "ruff", "black",
    "isort", "flake8", "pylint", "mypy", "pyright", "prettier", "eslint", "vim", "vi", "nano", "emacs", "code", "open", "strip", "nm", "objdump", "cargo"} - {"awk"}


def check_launched(head, argv, ctx, findings, depth):
    """A route to a host started by another command: `xargs ssh`, `find -exec scp`, `tmux new 'ssh ...'`."""
    args = argv[1:]
    if head == "find":
        args = next((args[i + 1:] for i, a in enumerate(args) if re.match("-(exec|ok)", a)), [])
    elif head in SHELLS or INTERPRETERS.match(head):
        at = next((i for i, a in enumerate(args) if not a.startswith("-")), None)
        if at is None or any(a in ("-c", "-m", "-e") or head in SHELLS and short_cluster(a) and "c" in a for a in args[:at]):
            return
        args = args[at + 1:]  # `bash retry.sh 3 ssh HOST reboot`
        args = args if any(os.path.basename(a) in script_scan.ROUTES for a in args) else []
    elif head in HOST_TEXT_HEADS or head in HOST_JUDGED_HEADS or head in NAMES_ONLY or head == "aws" or LOCAL_HEADS.fullmatch(head):
        return
    for i, a in enumerate(args):
        base = os.path.basename(a)
        if base == "remote.py" and args[i + 1:]:
            return check_remote_script(args[i:], ctx, findings)
        if base in script_scan.ROUTES and head in ("xargs", "parallel"):
            findings.add(ASK, "remote", "`%s` gives `%s` words this guard cannot see." % (head, " ".join(args[i:])[:120]))
        if (base in script_scan.ROUTES or base == "aws") and args[i + 1:]:
            return check_remote(base, args[i:], ctx, findings)
        inner = [w for w in args[i + 1:] if not w.startswith("-")]
        if head == "find" and i == 0 and a == "{}" or base in SHELLS and head in ("xargs", "parallel", "find") and (not inner or "{}" in inner[0] or inner[0] == ":::") and not any(
                short_cluster(w) and ("n" in w or "c" in w) for w in args[i + 1:]):
            findings.add(ASK, "remote", "`%s` gives `%s` scripts this guard cannot see." % (head, base))
        if lone(a) and any(script_scan.ROUTE_TEXT.search(v) for v in meanings(a, ctx)):
            judge_variable(a, [], "", ctx, findings, depth)
        text = ctx.words.get(a) or a
        if re.search(r"\s", a) and script_scan.ROUTE_TEXT.search(text):
            analyze(text, ctx, findings, depth + 1, False, text)


def check_piped_shell(text, ctx, findings, depth):
    """`... | bash`, `... | python3`, `bash <(...)`, `bash -c "$(cat x)"`: judge the text where the command shows it, else ask."""
    tokens = tokenize(text)
    parts = script_scan.pipelines(tokens)
    for i, (raw, before) in enumerate(parts):
        argv, _ = unwrap(raw, Findings())
        head = os.path.basename(argv[0]) if argv else ""
        language = INTERPRETERS.match(head)
        fed = head in SHELLS and runs_stdin(argv) and not any(short_cluster(a) and "n" in a for a in argv[1:]) or head in ("at", "batch") and "-f" not in argv and re.match(r"(now|noon|midnight|teatime|\d|-|$)", " ".join(argv[1:])) \
            or head == "crontab" and "-" in argv[1:] or language and not [a for a in argv[1:] if a != "-"]
        if fed and head != "crontab":
            for name in script_scan.inputs(tokens):
                judge_file(expand(name, ctx), "python" if language else "shell", text, ctx, findings)
        if head in SHELLS | {"eval"} and re.search(r"""(?:-\w*c|eval|<<<)\s+["']?(?:\$\(|`)""", text):
            for name in re.findall(r"[^\s;|&<>()'\"`]+", text):
                judge_file(expand(name, ctx), "", text, ctx, findings, False)
        if fed and before in ("|", "|&", ")|") and i:
            source, alone = parts[i - 1][0], parts[i - 1][1] not in ("|", "|&")
        elif head in SHELLS | {"source", "."} and i + 1 < len(parts) and parts[i + 1][1].startswith("<("):
            source, alone = parts[i + 1][0], not (i + 2 < len(parts) and parts[i + 2][1] in ("|", "|&"))
        else:
            continue
        source, _ = unwrap(source, Findings())
        what = os.path.basename(source[0]) if source else ""
        files = [a for a in source[1:] if not a.startswith("-")]
        if alone and what in ("echo", "printf"):
            shown = written([a for a in source[1:] if not re.fullmatch("-[neE]+", a)], ctx).replace("\\n", "\n")
            if language:
                judge_program("%s | %s" % (what, head), shown, "python" if head.startswith("python") else "other", ctx, findings)
            else:
                analyze(shown, ctx, findings, depth + 1, False, shown)
        elif alone and what == "cat":
            for name in files:
                judge_file(expand(name, ctx), "python" if language else "shell", text, ctx, findings)
        elif language:
            continue  # data, far more often than a program
        elif what not in ("curl", "wget") and not re.search(r"\b(completions?|init|hook|shellenv|activate)\b", " ".join(source)):
            # A public installer knows none of our hosts, and nor does a tool's own shell setup.
            findings.add(ASK, "remote", "`%s | %s` runs text this guard cannot see, which may reach a host." % (" ".join(source)[:100], head))


def analyze(command, ctx, findings, depth=0, remote_only=False, text=None, inner=True):
    """Check each simple command. `remote_only` is a command bound for a dev host: only
    hops onward to other hosts are checked, since its tests and writes run over there."""
    if depth > 3:
        if script_scan.ROUTE_TEXT.search(command):
            findings.add(ASK, "remote", "A route to a host stands deeper in this command than this guard reads.")
        return
    ctx.command = ctx.command or command
    if text is None:
        # A word of an outer command has lost its newlines: where they are not known, a `#` ends nothing.
        text = ctx.words.get(command) or re.sub(r"(^|\s)#", r"\1", command) if depth else command
    text = re.sub(r"\$\((?:which|command -v|type -P) ([\w./-]+)\)", r"\1", text)
    scanned = shell_scan.scan(text)
    note_words(text, ctx)
    note_vars(script_scan.arrays(text), ctx)
    cwd, fed = ctx.cwd, False
    for raw, writes, reads in split_commands(text):
        ctx.depth, ctx.text = depth, text
        argv, assigns = unwrap(raw, Findings() if remote_only else findings)
        head = os.path.basename(argv[0]) if argv else ""
        if not remote_only:
            check_harness(head, argv, writes, ctx, findings)
        if not argv:
            note_vars({k: v for k, v in assigns.items() if v or k not in dict(script_scan.arrays(text))}, ctx)  # `A=(...)` reads as `A=` here
            continue
        if head == "for" and argv[2:3] == ["in"]:
            words = [w for a in argv[3:] for w in (ctx.passed if a in ("$@", "$*") and ctx.passed else spread(a, ctx))]
            note_vars([(argv[1], w) for w in words] if any(re.search(r"\s", w) for w in words) else {argv[1]: " ".join(words)}, ctx)
        check_agent_commands(raw, argv, ctx, findings)
        if enabled(HOOK + ":remote"):
            words = argv[1:] if INTERPRETERS.match(head) and len(argv) > 1 else argv
            if os.path.basename(words[0]) == "remote.py" or names_remote_py(words[0], ctx):
                check_remote_script(words, ctx, findings)
            elif lone(argv[0]) and all(meanings(argv[0], ctx) or [""]):
                pass  # judged below, as what it holds
            elif not ctx.in_script or head in NETWORK_HEADS:
                check_named_host([expand(w, ctx) for w in raw], head, argv, ctx, findings)
            if head == "docker" and re.search(r"ssh://", " ".join(raw) + (ctx.vars.get("DOCKER_HOST") or "")) and not re.search(
                    r"\b(ps|logs|images|inspect|version|info)\b", " ".join(argv)):
                findings.add(ASK, "remote", REMOTE_MSG % (" ".join(argv)[:120], "the host behind DOCKER_HOST", ", ".join(sorted(remote_dev_hosts())) or "none set"))
        if not remote_only:
            check_secret_read(head, argv, reads, ctx, findings)
            check_devbox(head, argv, findings)
            check_broadcast(head, argv, assigns, ctx, findings)
            if head not in READS_FILES and head != "aws" and enabled(HOOK + ":remote"):
                m = script_scan.CHANGES_INSTANCE.search(" ".join(written(argv, ctx).split()))
                if m:
                    findings.add(ASK, "remote", "`%s` changes an instance or runs commands on one, which needs the user's explicit permission." % m.group())
        fed = fed or head in SHELLS and runs_stdin(argv)
        if not remote_only:
            check_script(head, argv, text, ctx, findings)
            check_launched(head, argv, ctx, findings, depth)
            if head in ("export", "local", "declare", "readonly", "typeset"):
                note_vars(dict(a.split("=", 1) for a in argv[1:] if ENV_ASSIGN.match(a)), ctx)
            elif head == "alias":
                for a in argv[1:]:
                    analyze(a.partition("=")[2], ctx, findings, depth + 1)
            elif lone(argv[0]) and not names_remote_py(argv[0], ctx):
                judge_variable(argv[0], argv[1:], text, ctx, findings, depth)
        if head in SHELLS:
            for j, a in enumerate(argv[1:-1], start=1):
                if a == "-c" or (short_cluster(a) and "c" in a):
                    if lone(argv[j + 1]):
                        judge_variable(argv[j + 1], [], text, ctx, findings, depth, remote_only)
                    else:
                        analyze(argv[j + 1], ctx, findings, depth + 1, remote_only)
                    break
        elif head == "eval":
            if len(argv) == 2 and lone(argv[1]):
                judge_variable(argv[1], [], text, ctx, findings, depth, remote_only)
            else:
                analyze(" ".join(expand(a, ctx) for a in argv[1:]), ctx, findings, depth + 1, remote_only)
        elif head in ("ssh", "scp", "rsync", "sftp", "mosh", "ssh-copy-id", "sshfs", "aws") or head in MANY_HOSTS:
            check_remote(head, argv, ctx, findings)
        elif remote_only:
            continue
        elif head in ("cd", "pushd") and len(argv) > 1:
            where = expand(next((a for a in argv[1:] if a not in ("-P", "-L", "--")), "-"), ctx)
            if "dirname" in where and ctx.here:
                ctx.cwd = ctx.here
            elif where.startswith(("-", "+")) or "$" in where or ";" in where or re.search(r"\s", where) and not os.path.isdir(resolve(ctx.cwd, where)):
                ctx.lost = True
                ctx.dirs = [resolve(ctx.cwd, d) for d in alternatives(next((a for a in argv[1:] if a not in ("-P", "-L", "--")), "-"), ctx) if "$" not in d]
            else:
                ctx.cwd = resolve(ctx.cwd, where)
        elif head == "git":
            check_git(argv, ctx, findings)
            onto = [a for a in argv[2:] if "push" in argv and remote_operand(a) and names_read_only_host(a)]
            if onto and enabled(HOOK + ":remote"):
                findings.add(ASK, "remote", REMOTE_MSG % ("git push", remote_operand(onto[0]), ", ".join(sorted(remote_dev_hosts())) or "none set"))
        elif head == "gh":
            check_gh(argv, ctx, findings)
        elif head in ("curl", "wget", "http", "https", "xh"):
            check_http_merge(argv, findings)
        elif head == "cargo":
            check_cargo(argv, assigns, ctx, findings)
        elif head == "just":
            check_just(argv, assigns, ctx, findings)
        elif head == "rm":
            check_rm(argv, ctx, findings)
        elif head == "docker":
            check_docker(argv, findings)
    if not remote_only:
        check_piped_shell(text, ctx, findings, depth)
    for texts, whole in (scanned.stdin if fed else (), True), (scanned.inner if inner else (), False):
        # Each text once, and past the first fifty as one: a hook that runs out of time decides nothing.
        texts = list(dict.fromkeys(texts))
        for hidden in texts[:50] + (["\n".join(texts[50:])] if texts[50:] else []):
            ctx.cwd = cwd  # a subshell: a `cd` in it ends with it
            # scan() has already found what is hidden inside an inner command; a script on standard input is new text.
            analyze(hidden, ctx, findings, depth + 1, remote_only, hidden, whole)


class TooSlow(Exception):
    """Not a TimeoutError: that is an OSError, which a file check here would take for a missing file."""


@contextlib.contextmanager
def time_limit(seconds):
    """Stop before the harness gives up on this hook, which would let the command run unjudged."""
    def stop(_signum, _frame):
        raise TooSlow
    try:
        signal.signal(signal.SIGALRM, stop)
    except (AttributeError, ValueError):  # no such signal here, or not the main thread
        yield
        return
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)


def main(payload):
    if payload.get("tool_name") not in (None, "Bash", "Monitor"):
        return
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        return
    findings = Findings()
    ctx = Ctx(payload.get("cwd"), agent_policy.agent_of(payload))
    try:
        with time_limit(10):
            analyze(command, ctx, findings)
        if enabled(HOOK + ":remote"):
            check_remote_flags(command, ctx, findings)
    except Exception as err:  # noqa: BLE001 - a guard that fails lets the command run, so not in silence where a host is named
        if not isinstance(err, TooSlow) and not findings.items and not re.search(r"\b(ssh|scp|sftp|rsync|mosh|ssm)\b|remote\.py", command):
            raise
        findings.add(ASK, "remote", "This guard could not read the command (%s), and it names a route to a host." % type(err).__name__)
    if enabled(HOOK + ":remote"):
        check_heredoc_host(command, findings)
    findings.emit(payload)


if __name__ == "__main__":
    sys.exit(run(HOOK, main))
