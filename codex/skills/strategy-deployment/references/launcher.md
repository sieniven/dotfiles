# The launcher, the service and the environment

What `scripts/node.py`, `scripts/service.sh` and `scripts/with-env.sh` do
between a recipe and a running node, at strategy-deployment `c41d1ef`.

## Contents

- [What the launcher reads](#what-the-launcher-reads)
- [The mask](#the-mask)
- [Refusals](#refusals)
- [The launch](#the-launch)
- [The launch record](#the-launch-record)
- [The service](#the-service)
- [The env file](#the-env-file)
- [Stopping](#stopping)

## What the launcher reads

Of a document, only what placement and the recipes need:

| Field | Read as |
| --- | --- |
| `engine.profile` | `shared` (also absent), or `!dedicated { engine: N, connectivity: [N, ...] }`; any other shape is refused |
| every `!env NAME` | the names, never the values |
| `node.store.dir` | the store directory, shown by `cores` |
| `node.control` | absent means no endpoint; else `bind` (default `0.0.0.0`, reached as `127.0.0.1`) and `port` (default 9009) |
| `engine.dry_run` | `true` unless the document says `false` |

Of the host, from sysfs: the online cores, the isolated cores and each
core's SMT siblings. Housekeeping is online less isolated. It reads no
`.env` itself: the recipe runs it under `with-env.sh`.

`just cores` (`node.py show`) prints all of it: `named` (the cores the
profile pins), `siblings`, `isolate` (named plus siblings: what `just
isolate` takes), `online`, `isolated`, `housekeeping`, `mask`, one `env
NAME` line per variable as `set` or `unset`, `store`, `control` and
`dry_run`.

## The mask

| Profile | Mask the node is exec'd under |
| --- | --- |
| `shared` | the housekeeping cores |
| `!dedicated` | the housekeeping cores plus `engine` and every `connectivity` core |

The launcher sets its own affinity twice, to housekeeping and then to the
mask, so the node's main thread starts on a housekeeping core and never on
an isolated one. It then reads the affinity back and refuses if the kernel
granted anything else. The node pins its own threads inside the mask; a
thread it starts unpinned stays on the housekeeping cores.

`dry-boot` and `store-init` ignore the profile and run under housekeeping
alone, with no launch record.

## Refusals

Each is printed as `refused: …` on stderr, all that apply at once, exit 1,
before anything is written or started.

| The message says | Cause | What resolves it |
| --- | --- | --- |
| `cannot read <path>` | the document is missing or not YAML | name a document inside the strategy's directory |
| `engine.profile is …` | a profile that is neither shape | write `shared` or `!dedicated { engine: N, connectivity: [N, ...] }` |
| `reads X, Y through !env and they are unset or empty` | the `.env` lacks them | the operator fills them in; compare with `.env.example` |
| `no node binary is given` / `is not an executable file` | `NODE_BIN` unset or wrong | set it in `.env` to the binary itself, an absolute path |
| `names cores N, which are not online` | the document names a core the host lacks | name cores from the online list |
| `names cores N, which the kernel does not isolate` | the host is not isolated for this document | `just isolate <list>` with the list the message gives, then reboot |
| `no core is left for the node's unpinned threads` | the named and isolated cores cover every core | leave one online core neither isolated nor named |
| `names node PID, which is still running` | this strategy already runs | `just term <s>` first |
| `cores N are pinned by node PID` | another running node names the same core | give each node its own pinned cores |
| `runs a document that cannot be read, so its cores are unknown` | a running node's document was moved or broken | restore that document; its cores must be known |
| `the kernel refuses cores …` / `a cpuset confines this process` | the caller's cgroup or cpuset excludes a core | launch where every core of the mask is allowed |
| `cannot exec <binary>` | the binary would not start | a wrong architecture or a missing loader; check the build |

From the service script (`error: …`): a name that cannot name a service,
`systemd-run` missing, a host systemd does not run, and `service <s> is
running`. From `with-env.sh`: the `.env` is missing, or a line is not
`NAME=value`. From the recipe's own guard: `no strategy/<s>` and a document
path that leaves the strategy's directory.

The node itself refuses after the exec, on `pgd::node::boot` in the
journal: a store that is missing, held or made for another document, a
control endpoint already in use, an unknown key, a venue block's own
validation. `run` reports a node that ends within a second with its output;
`engine-middleware-debugging` reads those lines.

## The launch

1. `os.chdir` to the document's directory, so every relative path in the
   document resolves there.
2. Write the launch record.
3. Print the summary to stderr, which is the journal: `document` and
   `binary` with the first 12 hex digits of their sha256, `profile`, `mask`,
   `housekeeping`, `dry_run`.
4. `execv` the binary as `$NODE_BIN --config <document's file name>
   [node flags]`. The launcher becomes the node: one process, one pid.

## The launch record

`run/<strategy>.pid`, two lines: `PID START DEV:INO`, then the document's
absolute path. `START` is the process's start time from `/proc/PID/stat`
and `DEV:INO` is the binary's. A record counts only while a live process has
that pid and that start time, so a pid reused after a reboot is never taken
for the node. `/run/` is git-ignored.

| Reader | Uses the record for |
| --- | --- |
| `check-node` | the pid whose threads are read back |
| `control`, `status`, `start`, `stop` | the document, hence the endpoint, of the node that is running |
| `preflight`, `run` | refusing a second launch, and refusing a core another node pins |
| `reboot` | refusing while any record names a live node |
| `term` | the pid to signal, checked against the binary it launched |

## The service

`service.sh run` starts the command with `sudo systemd-run --unit=<s>` as a
transient unit: no unit file, the caller's uid and gid, the repository root
as working directory, `SyslogIdentifier=<s>`.

| Property | Why |
| --- | --- |
| `Type=exec` | start succeeds once the launcher is exec'd |
| `After=network.target` | at shutdown the node stops before the network does |
| `RefuseManualStop=yes` | `systemctl stop` and `restart` are refused; a package upgrade cannot restart a node |
| `TimeoutStopSec=90` | a shutdown sends SIGTERM and kills only after 90 s |
| `LogRateLimitIntervalSec=1s`, `LogRateLimitBurst=1000000` | no line is lost to the journal's default rate limit |

A failed run of the name stays loaded so `just service` can say how it
ended; the next `run` clears it with `reset-failed`. A service that ended
well is gone, and `just service` then prints the last journal lines.
`$` in a node flag is doubled so systemd passes it through unexpanded.

## The env file

`with-env.sh FILE COMMAND…` exports each `NAME=value` line and execs the
command. The file is data, never sourced: a blank line, a `#` comment or
`NAME=value`, and any other line refuses the run before anything is
exported. One pair of matching quotes around a value and a trailing
carriage return are dropped; nothing in a value is expanded. The file must
exist: a strategy with no `.env` starts nothing.

## Stopping

`node.py term` reads the record, checks that the process's executable is
the binary it launched, sends SIGTERM and polls for up to 90 s (`--timeout`).

| Outcome | What it prints | Then |
| --- | --- | --- |
| the node exits | nothing; the record is removed, exit 0 | check the venue for what it left |
| no running node | `no running node is named by …`, exit 0 | nothing to stop |
| still stopping at the timeout | `still stopping after 90 s … nothing here kills it`, exit 1 | wait, read the journal, run `term` again |
| the pid is not the node binary | `NODE_BIN wraps the node` | `NODE_BIN` was a wrapper: stop the real node by hand, fix `.env` |
| another user's process | `run term as the user who started it` | run it as that user |

On SIGTERM the node drains (cancels what it has open, bounded at 10 s),
then exits; a second signal escalates nothing. Positions stand.
