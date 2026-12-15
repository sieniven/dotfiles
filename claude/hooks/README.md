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
| `bash_guard.py` | PreToolUse `Bash` | Denies `gh pr merge`, `nohup`, `pkill -f`, `--no-verify`, force-push/delete of `main`/`master`, direct `cargo test`/`just test` where `CLAUDE.local.md` routes tests elsewhere (not inside a linked git worktree, and not when `CARGO_TARGET_DIR`/`--target-dir` sends output under `$HOME` outside the checkout), `rm -r` of `/`/`~`, commits that add private keys, known token formats or `.env`/key files, and a commit or `merge --continue` whose index holds conflict markers. Asks before `ssh`/`scp`/`rsync`/`sftp`/`aws ssm` to any host but the machine's dev hosts unless the remote command only reads configs and logs or the copy only pulls (and before forwarding an agent to such a host), other force-pushes, `git reset --hard`, `git clean -f`, `rm -r .`/`..`, docker volume prunes, and generic `password = "..."` assignments in a commit |
| `session_handoff.py` | SessionStart (`startup\|resume\|compact`, never `clear`), PreCompact, SessionEnd | Keeps one handoff file per session under `~/.local/state/claude-hooks/handoffs/<project>/`: a snapshot digested from the transcript (requests, files changed, commands with ✓/✗, open todos, last reply) plus the narrative `/handoff` writes. Saves it before compaction and restores it right after. A new session gets a one-line pointer to the previous goal; a cleared session gets nothing. `/handoff` and `/pickup` find the session's own file via `$CLAUDE_CODE_SESSION_ID` (`narrate`, `previous`) |
| `suggest_compact.py` | PostToolUse `*`, SessionStart `compact` | Counts tool calls per session; at 60 and every 40 after, tells Claude to suggest `/handoff` + `/compact` at the next phase boundary. Resets on compaction |
| `format_tracker.py` | PreToolUse `Edit\|Write\|MultiEdit` | On the first touch of a `.rs`/`.py`/`.go` file per session, records whether it was already `rustfmt`/`ruff format`/`gofmt` clean (ruff only where the project configures it). `rustfmt` gets the edition `cargo fmt` would pass: the crate's own, or under `edition.workspace = true` the workspace root's |
| `stop_gate.py` | Stop | Formats edited files that were clean or new, once, instead of after every edit. Then blocks once (never when `stop_hook_active`) if code edited this turn still has debug leftovers (`dbg!`, `todo!`, `breakpoint()`, `pdb`, `console.log`, `debugger`) outside tests, or if no build/test/lint command or verifying subagent succeeded after the last code edit — unless the reply already says the change is unverified, or, where a check ran and failed, that it is failing. `needs` (observe mode): a subagent report carried `NEEDS: <agent> — <scope>` and that agent did not run afterwards, unless the reply names it as still owed. What is still open on the second try is logged as a let-through |
| `edit_guard.py` | PreToolUse `Edit\|Write\|MultiEdit` | Asks before changing lint/format config (incl. lint tables in `pyproject.toml`/`Cargo.toml` and new crate-level `#![allow]`), `.env`/key files, production/live/risk-limit config, and the harness itself (`settings.json`, `hooks/`; symlinks resolved, so a linked dotfiles checkout counts). `tests` (observe mode): an edit that removes or rewrites existing lines of a test, fixture, golden or expected-output file, or adds a skip or ignore marker; adding lines is never flagged. New files are always allowed |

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
| `CLAUDE_HOOKS_ENFORCE=a,b` | Let a check that starts in observe mode act (`edit-guard:tests`, `stop-gate:needs`) |
| `CLAUDE_GATE_LOG=off` | Stop writing the decision log |
| `CLAUDE_GUARD_DIRECT_TESTS=1\|0` | Force the direct-test check on/off (default: on iff `~/.claude/CLAUDE.local.md` mentions `cargo test`). Even when on, it skips linked git worktrees and a target dir redirected under `$HOME` outside the checkout |
| `CLAUDE_PROTECTED_BRANCHES=a,b` | Extra protected branches besides `main`, `master` |
| `CLAUDE_SSH_DEV_HOSTS=a,b` | Hosts (ssh aliases or addresses) where `bash-guard:remote` lets anything run. Default: one per line in the untracked `~/.claude/local/ssh-dev-hosts` (`#` comments); none means every host is read-only |
| `CLAUDE_PROTECTED_PATHS=glob,...` | Extra files `edit_guard` asks about (fnmatch on the absolute path) |
| `CLAUDE_HANDOFF_MAX_CHARS` | Cap on handoff text injected at SessionStart (default 8000) |
| `CLAUDE_HANDOFF_KEEP` / `CLAUDE_HANDOFF_MAX_AGE_DAYS` | Handoff files kept per project (30) / max age of the startup pointer (7 days) |
| `CLAUDE_COMPACT_SUGGEST_AT` / `_EVERY` | Compaction suggestion thresholds (60 / 40 tool calls) |
| `CLAUDE_VERIFY_PATTERNS` | Regex for extra commands that count as verification at Stop — set it to the machine's named-test runner |
| `CLAUDE_HOOK_STATE_DIR` | Where stateful hooks keep per-session state (default `~/.local/state/claude-hooks`) |

Check ids: `bash-guard:{merge,nohup,pkill-f,no-verify,force-push,direct-tests,destructive,secrets,conflict-markers,remote}`,
`edit-guard:{lint-config,secrets,prod-config,harness,tests}`,
`stop-gate:{format,debug,verify,needs}`. Hook ids: `bash-guard`, `edit-guard`,
`session-handoff`, `suggest-compact`, `stop-gate`.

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
