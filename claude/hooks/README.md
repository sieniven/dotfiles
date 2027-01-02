# Claude Code hooks

Deterministic enforcement for the rules in `../CLAUDE.md`. Prose rules are
requests; these hooks make the important ones binding. Registered in
`../settings.json`.

## Install

Symlink `CLAUDE.md`, `agents/`, `commands/`, `hooks/`, `rules/` and `scripts/`
from `~/.claude/` into this checkout, plus one link per tracked skill at
`~/.claude/skills/<name>` (never the whole `skills/` directory: it also holds
local-only skills). Copy `settings.json` instead of linking it; Claude Code
rewrites that file and would replace a link, so re-copy it after changing the
repo's. Create `~/.claude/CLAUDE.local.md` from `../CLAUDE.local.md.example`:
`CLAUDE.md` imports it, and `bash_guard.py` arms its direct-tests deny only
while it mentions `cargo test`. Hooks, skills and commands hot-reload through
the links, so a branch checkout here is live in every open session.
`python3 ~/.claude/scripts/lint_harness.py` then lints the installed tree.
`python3 claude/scripts/install.py` previews all of the above, one line per
action, and changes nothing; `--apply` performs it. Anything in the way is moved
to `~/.claude/backups/install-<timestamp>/`, never deleted. A `settings.json`
that differs from the repo's is kept and shown as a diff summary; `--settings`
replaces it, after backing the old one up. `--claude-dir PATH` targets another
directory.
List the machine's dev hosts, one ssh alias or address per line, in the
untracked `~/.claude/local/ssh-dev-hosts`: `bash_guard.py`'s `remote` check
lets anything run there and keeps every other host read-only.

Python 3.8+ stdlib only, so macOS's system `python3` runs them. Every hook
fails open: an internal error prints to stderr and the tool call proceeds.

| Hook | Event | What it does |
|------|-------|--------------|
| `bash_guard.py` | PreToolUse `Bash`, `Monitor` | Denies `gh pr merge` and a merge or a write to `main` through the GitHub API, a `git push` to `main`/`master` (`push-protected`: a PR is the only way in), `nohup`, `pkill -f`, `--no-verify`, force-push/delete of `main`/`master`, direct `cargo test`/`just test` where `CLAUDE.local.md` routes tests elsewhere (not inside a linked git worktree, and not when `CARGO_TARGET_DIR`/`--target-dir` sends output under `$HOME` outside the checkout), `rm -r` of `/`/`~`, commits that add private keys, known token formats or `.env`/key files, and a commit or `merge --continue` whose index holds conflict markers. Asks before `ssh`/`scp`/`rsync`/`sftp`/`aws ssm` to any host but the machine's dev hosts unless the remote command only reads (`remote_read.py`: logs, configs, metrics over GET, unit state, checksums; anything it cannot read in full asks) or the copy only pulls (and before forwarding an agent to such a host), other force-pushes, `rm -r` of `.`/`..`/the working directory (by its full path it passes inside `~/.cache/claude-scratch` and the session scratchpads), docker volume prunes, and generic `password = "..."` assignments in a commit. Any program a command names is read, whatever starts it (`script_scan.py`): a shell script, Python, a `just` or make recipe, text piped to a shell, and the scripts those start. What it sends to a host is judged as if it were typed, and so are a merge and a push to `main`. `scripts/remote.py` refuses by itself what is not a plain read; `--write` and `--root` lift that only where the typed command shows them, which is where this guard asks. This is a reading of text and not a wall: a program that builds its command from pieces, a compiled one, a module a script imports, an npm script, a playbook, and a command typed into another terminal (`tmux send-keys`) are not followed where they use `ssh` or `aws` directly. Only an account or a key that cannot write stops those. A command this guard fails on asks where it names a route to a host, and one that takes over 10 s to read always asks. Commands are read as a shell reads them (`shell_scan.py`: comments, continued lines, here-documents; a substitution inside double quotes and a script fed to a shell by `<<` or `<<<` are checked like any other command). Logged and never asked, by choice: git commands that discard uncommitted work, `git reset --hard`, `git clean -f`, `git checkout`/`restore` of `.` or of a file with unstaged changes (`git-discard`). New, in observe mode until promoted: what the other checks would stop inside a script the command runs (`script`); asks before `git commit --amend` (`amend`), `cast send`, `forge script|create --broadcast`, `solana program deploy` or `anchor deploy` to an RPC that is not local (`broadcast`), and a shell write to the harness's own files by the plain ways to write a file (`harness`, the shell side of `edit-guard:harness`: a redirect, `tee`, `sed -i` and the other editors in place, a copy or a move onto one, `rm`, `chmod`, a download or an archive unpacked onto one, a git checkout of its path, inline interpreter code that names one and writes; reading a hook, running one and running its tests are not writes; a here-document or a script file that does the writing, a writer the check does not name, a computed path and a git operation on the whole tree are not seen); denies `cat`/`grep`/... of a `.env`, private key or keypair file, by name, on standard input, behind `-f` or through an `--include`/`-g` glob that asks for one (`secret-read`; a grep pattern or a sed or awk script is not read as a file) and the dev-box launcher API from anything but `devbox.py` (`devbox`). Per-agent rules from `agent_policy.py`, keyed on the `agent_type` a hook receives inside a subagent: `agent-git` denies `git push` and `gh pr create` from agents told never to push, and `git commit` from those told never to commit; `agent-policy` asks or denies the commands one agent's file rules out (infrastructure applies, node start/stop recipes, devnet resources by hand); `agent-host` asks before a reboot, a `sysctl` write or a `grubby` change from the two host agents, and acts from day one |
| `session_handoff.py` | SessionStart (`startup\|resume\|compact`, never `clear`), PreCompact, SessionEnd | Keeps one handoff file per session under `~/.local/state/claude-hooks/handoffs/<project>/`: a snapshot digested from the transcript (requests, files changed, commands with ✓/✗, open todos, last reply) plus the narrative `/handoff` writes. Saves it before compaction and restores it right after. A new session gets a one-line pointer to the previous goal; a cleared session gets nothing. `/handoff` and `/pickup` find the session's own file via `$CLAUDE_CODE_SESSION_ID` (`narrate`, `previous`) |
| `suggest_compact.py` | PostToolUse `*`, SessionStart `compact` | Counts tool calls per session; at 60 and every 40 after, tells Claude to suggest `/handoff` + `/compact` at the next phase boundary. Resets on compaction |
| `format_tracker.py` | PreToolUse `Edit\|Write\|MultiEdit` | On the first touch of a `.rs`/`.py`/`.go` file per session, records whether it was already `rustfmt`/`ruff format`/`gofmt` clean (ruff only where the project configures it). `rustfmt` gets the edition `cargo fmt` would pass: the crate's own, or under `edition.workspace = true` the workspace root's |
| `stop_gate.py` | Stop | Formats edited files that were clean or new, once, instead of after every edit. Then blocks once (never when `stop_hook_active`) if code edited this turn still has debug leftovers (`dbg!`, `todo!`, `breakpoint()`, `pdb`, `console.log`, `debugger`) outside tests, or if no build/test/lint command or verifying subagent succeeded after the last code edit — unless the reply already says the change is unverified, or, where a check ran and failed, that it is failing. `needs` (observe mode): a subagent report carried `NEEDS: <agent> — <scope>` and that agent did not run afterwards, unless the reply names it as still owed. `background` (observe mode): a subagent started in the background has not reported back and the reply does not say it is still running. What is still open on the second try is logged as a let-through |
| `workflow_guard.py` | PreToolUse `Workflow` | `model` (observe mode): denies a workflow script with an `agent()` call that sets no `model` |
| `edit_guard.py` | PreToolUse `Edit\|Write\|MultiEdit`, `Read` | Asks before changing lint/format config (incl. lint tables in `pyproject.toml`/`Cargo.toml` and new crate-level `#![allow]`), `.env`/key files, production/live/risk-limit config, and the harness itself (`settings.json`, `hooks/` and the machine's `local/hooks/`; symlinks resolved, so a linked dotfiles checkout counts, with the `settings.json` beside its hooks, and a worktree or another clone of it does not; a new file in a hooks directory asks too). Every hook loads its sibling modules by file and takes its own directory off its import path, so a file dropped beside the hooks is not imported by name. `tests` (observe mode): an edit that removes or rewrites existing lines of a test, fixture, golden or expected-output file, or adds a skip or ignore marker; adding lines is never flagged. New files are allowed everywhere else. On `Read`, `secret-read` (observe mode) denies opening a `.env`, private key or keypair file. `agent-policy` (observe mode): asks before an agent told to keep scratch under `~/.cache/claude-scratch/` writes under `/tmp` or `/private/`, and denies a `Write` over an existing file by an agent that only creates files |

`bash_guard.py` parses the command, so `cd x && gh pr merge`, `bash -c '...'`,
`timeout 60 cargo test` and `$(...)` are all seen, while text inside quoted
arguments and heredoc bodies (commit messages) is not. The direct-tests check
follows `cd` to decide whether the command runs in a linked worktree, and reads
`VAR=x cmd` and `env VAR=x cmd` prefixes for `CARGO_TARGET_DIR`; a separate
`export CARGO_TARGET_DIR=...` command is not seen as a redirect.

## Switches

| Variable | Effect |
|----------|--------|
| `CLAUDE_HOOKS=off` | Disable every hook here |
| `CLAUDE_HOOKS_DISABLE=a,b` | Disable hook ids (`bash-guard`) or single checks (`bash-guard:secrets`) |
| `CLAUDE_HOOKS_OBSERVE=a,b` | Put hook ids or single checks in observe mode: logged, never acting |
| `CLAUDE_HOOKS_ENFORCE=a,b` | Let a check that starts in observe mode act (`edit-guard:tests`, `stop-gate:needs`, `bash-guard:broadcast`, ...; the full list is `OBSERVE_BY_DEFAULT` in `_common.py`) |
| `CLAUDE_SUBAGENT_ASK=deny` | Turn a guard's ask inside a subagent into a deny. Set it if a subagent's permission prompt does not reach you, so an asked command never runs unseen |
| `CLAUDE_AGENT_TMP_DIRS=a,b` | Directories the scratch rule keeps agents out of (default `/tmp/,/private/,/var/tmp/`) |
| `CLAUDE_GATE_LOG=off` | Stop writing the decision log |
| `CLAUDE_GUARD_DIRECT_TESTS=1\|0` | Force the direct-test check on/off (default: on iff `~/.claude/CLAUDE.local.md` mentions `cargo test`). Even when on, it skips linked git worktrees and a target dir redirected under `$HOME` outside the checkout |
| `CLAUDE_PROTECTED_BRANCHES=a,b` | Extra protected branches besides `main`, `master` |
| `CLAUDE_SSH_DEV_HOSTS=a,b` | Hosts (ssh aliases or addresses) where `bash-guard:remote` lets anything run. Default: one per line in the untracked `~/.claude/local/ssh-dev-hosts` (`#` comments); none means every host is read-only |
| `CLAUDE_REMOTE_HOSTS=path` | The machine's host file, one `name ssh\|ssm target [key=value ...]` per line, read by `scripts/remote.py` for its route and by `bash-guard:remote`, which also asks when `xargs`, an interpreter, a here-document fed to one or a script's arguments name a host in it. Default: the untracked `~/.claude/local/remote-hosts`. |
| `CLAUDE_PROTECTED_PATHS=glob,...` | Extra files `edit_guard` asks about (fnmatch on the absolute path) |
| `CLAUDE_HANDOFF_MAX_CHARS` | Cap on handoff text injected at SessionStart (default 8000) |
| `CLAUDE_HANDOFF_KEEP` / `CLAUDE_HANDOFF_MAX_AGE_DAYS` | Handoff files kept per project (30) / max age of the startup pointer (7 days) |
| `CLAUDE_COMPACT_SUGGEST_AT` / `_EVERY` | Compaction suggestion thresholds (60 / 40 tool calls) |
| `CLAUDE_VERIFY_PATTERNS` | Regex for extra commands that count as verification at Stop — set it to the machine's named-test runner |
| `CLAUDE_HOOK_STATE_DIR` | Where stateful hooks keep per-session state (default `~/.local/state/claude-hooks`) |

Check ids: `bash-guard:{merge,nohup,pkill-f,no-verify,force-push,direct-tests,destructive,git-discard,script,secrets,conflict-markers,remote}`,
`bash-guard:{push-protected,amend,secret-read,devbox,broadcast,agent-git,agent-policy,agent-host,harness}`,
`edit-guard:{lint-config,secrets,prod-config,harness,tests,secret-read,agent-policy}`,
`stop-gate:{format,debug,verify,needs,background}`, `workflow-guard:{model}`. Hook ids: `bash-guard`,
`edit-guard`, `session-handoff`, `suggest-compact`, `stop-gate`, `workflow-guard`.

## Per-agent rules

A `permissions.deny` pattern binds every session and every subagent, so a rule
written in one agent's file cannot live there. `agent_policy.py` holds those
rules in one table, keyed on the agent's name: who never pushes or opens a PR,
who never commits, who keeps scratch out of `/tmp`, and the commands one agent
asks or is denied. Adding an agent to a rule is one entry. Each entry mirrors
a sentence in that agent's file; the sentence stays, because auto mode and
anything that reads the agent without the hooks still goes by it.
`lint_harness.py` fails when the table names an agent that does not exist,
when an agent's file says "Never `git push`" and the table does not list it,
and when the sentence behind an enforced check is gone from `CLAUDE.md`.

Limits: the stop gate sees edits made with Edit/Write/MultiEdit, not files
rewritten by shell commands. It counts a check as failed only where the tool
reported a failure: `cargo test | tail` ends with `tail`'s status, and a
background command's result arrives after the call, so both count as run.
Reporting failures honestly stays Claude's job. `needs` reads the reports of
this turn's subagents; a review owed from an earlier turn is not seen.

## Modes and the gate log

Every check is `off`, `observe` or `enforce`. A check that acts writes one
line to `gate.jsonl` in the state directory (`deny`, `ask`, `block`); a check
in observe mode writes what it would have done (`would-deny`, `would-ask`,
`would-block`) and lets the call through; a Stop block still open on the
second try is a `let-through`. A line holds the time, check id, outcome,
session, working directory and the reason the check gave (which can quote a
host alias or a short command), never a file's contents or a matched secret. The file rotates to `gate.jsonl.1` at 5 MB.

`python3 ~/.claude/scripts/gate_log.py` prints the counts per check for the
last week and names the checks that stayed quiet; `--check <id>` lists one
check's lines.

- **A new check starts in observe mode** (`OBSERVE_BY_DEFAULT` in
  `_common.py`). Read its lines for a week or two: each is a real catch or a
  false alarm. Fix false alarms in the check's pattern, then promote it by
  naming it in `CLAUDE_HOOKS_ENFORCE` (the `env` block of `settings.json`) or
  by deleting it from that set.
- **A let-through is a step Claude could not do even when told.** Fix the
  step (the runner, the instruction), not the gate.
- **Prune at each model change.** Put one long-standing check in
  `CLAUDE_HOOKS_OBSERVE` for a week. A check whose log stays empty there is
  guarding against something the model no longer does: delete it.

## Scripts

`../scripts/session_cleanup.py` backs `/cleanup`; it is not a hook. From the
session's transcript (`$CLAUDE_CODE_SESSION_ID`, subagents included) it finds
the linked worktrees the session worked in or created, and removes each one
that is clean, fully pushed, unlocked, and not in use by a process or by
another session active in the last `CLAUDE_CLEANUP_ACTIVE_MINUTES` (30),
together with its ignored build output. It never uses `--force`, and the repos'
other worktrees are left alone. It deletes a removed worktree's branch, or one
the session created, only once a merged PR or the remote default branch holds
its tip (`-D` only on that proof, for squash merges); an open PR keeps it. It
also deletes the session's `CLAUDE_CLEANUP_SESSION_DIRS`, by default the
worktree test runner's `bin/tests-<session>` and `bin/benches-<session>`
copies. `plan` previews; the module docstring has the full rules.

`../scripts/gate_log.py` reads the gate log (see Modes and the gate log). It
only reads.

`../scripts/install.py` installs this directory into `~/.claude` (see Install):
dry run by default, `--apply` to act, `--settings` to replace a differing
`settings.json`. It is idempotent, never touches skills or files the repo does
not provide, and never overwrites an existing `CLAUDE.local.md`.

`../scripts/repo_copies.py` finds drift between this harness and the skills,
agents and rules that `engine-middleware`, `strategy-market-maker` and
`strategy-deployment` commit under `.claude/`, which a personal skill of the
same name shadows. It compares each repository's copy at a git ref
(`origin/main`), never its working tree, and a reviewed difference is recorded
with `--accept` in `../repo-copies.lock.json`. Until that file exists it only
counts the pairs that differ and exits 0; `--list` shows them. `scripts/check`
runs it, and shows it as SKIP when no repository is checked out beside this one
or nothing has been accepted yet.

## Tests

```sh
python3 -m unittest discover -s claude/hooks/tests -v
python3 -m unittest discover -s claude/scripts/tests -v   # scripts bundled with skills
```

## Writing a hook

Read one JSON object from stdin, print nothing unless there is a decision or
context to return, and use the helpers in `_common.py` (`run`, `enabled`,
`pre_tool_decision`, `additional_context`). Keep PreToolUse hooks fast
(tens of milliseconds); anything slow belongs in an `async` hook or at `Stop`.
