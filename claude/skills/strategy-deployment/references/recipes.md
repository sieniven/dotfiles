# The recipes

Every recipe in the `justfile`: what it runs, what it writes, what it needs,
and how `.claude/settings.json` treats it for every session and subagent
(allow, ask, deny). `<s>` is a strategy, `[doc]` a document inside it,
`node.yaml` unless named. Run from the repository root on the host.

## Contents

- [Host](#host)
- [Node, before it runs](#node-before-it-runs)
- [Node, running](#node-running)
- [Control commands](#control-commands)
- [Repository](#repository)
- [What a recipe adds to its script](#what-a-recipe-adds-to-its-script)

## Host

| Recipe | Runs | Writes | Needs | Setting |
| --- | --- | --- | --- | --- |
| `host-status` | `isolate-cores.sh --status` | nothing | no root | allow |
| `isolate-dry <cores> [flags]` | `isolate-cores.sh --cores <cores> --dry-run` | nothing; prints each change | no root | allow |
| `isolate <cores> [flags]` | `sudo isolate-cores.sh --cores <cores>` | the boot command line (a marked GRUB drop-in, or grubby entries), the irqbalance ban, IRQ affinities now | confirm, sudo, then a reboot | deny |
| `ship-logs-dry <group> [sources]` | `ship-logs.sh --group <group> --dry-run` | nothing; prints what it would write and run | no root | allow |
| `ship-logs <group> [sources]` | `sudo ship-logs.sh --group <group>` | Fluent Bit from its apt repository if absent, `/etc/fluent-bit/fluent-bit.conf`, `/etc/fluent-bit/strip-ansi.lua`, a systemd drop-in, and a restart of Fluent Bit if any changed | confirm, sudo, apt and gpg, an instance role that may write to the group | deny |
| `reboot` | `node.py idle run`, `--status`, a prompt, `sudo systemctl reboot` | the machine's power state | no node running, the typed `y`, sudo | deny |
| `isolate-check [flags]` | `isolate-cores.sh --check` | nothing | no root | allow |
| `store-mount [flags]` | `sudo init-tmpfs-store.sh --user <caller>` | one `/etc/fstab` line (with a backup), the mount | sudo | deny |
| `isolate-undo-dry` | `isolate-cores.sh --undo --dry-run` | nothing | no root | allow |
| `isolate-undo` | `sudo isolate-cores.sh --undo` | removes what `isolate` wrote | confirm, sudo, then a reboot | deny |

`<cores>` is a cpulist naming every core the node pins and the SMT sibling
of each; `just cores <s>` prints it as `isolate`. `--share-siblings` leaves
the siblings to other work. Core 0 stays with the kernel. `store-mount`
takes `--size 512M` (256M by default) and `--dir PATH` (`/var/lib/pgd` by
default), and refuses a directory that is not empty or is another kind of
mount. It passes every flag to `init-tmpfs-store.sh`, whose
`--init-store BINARY CONFIG STORE_DIR` runs the node's `--init-store`, and
with `--force` drops the store and creates it afresh with no copy and no
check of the launch record; `store-reinit` is the recipe that copies first
and refuses while the node runs.

A `ship-logs` source is a service, read from the journal; an absolute path
to a file, tailed; or `NAME=PATTERN`, every file a glob matches, as one
stream. The list given replaces the one before, so every source the host
ships is named in one run. `--host NAME` names each stream's first part and
`--level` the least level sent, `info` unless named; an alert's line is
always sent. The group is `/pgd/{env}/{region}/log-{strategy}`.

## Node, before it runs

| Recipe | Runs | Writes | Needs | Setting |
| --- | --- | --- | --- | --- |
| `cores <s> [doc]` | `node.py show` under the `.env` | nothing | the `.env` file, Linux `/sys` | allow |
| `dry-boot <s> [doc]` | `node.py dry-boot`: execs `$NODE_BIN --config <doc> --dry-boot` | nothing; opens no socket | `.env` complete, `NODE_BIN` | ask |
| `store-init <s> [doc]` | `node.py init-store`: the node's `--init-store`, then `--init-state quote-wide.json` where that file sits beside the document and the store holds no `mm.state` | the store files under `node.store.dir`, and `mm.state` | the tmpfs mount, `.env` complete | deny |
| `store-migrate-dry <s> [doc]` | `node.py migrate-store`: the node's `--migrate-store` | nothing; takes the store's locks | no running node, `.env` complete | ask |
| `store-migrate <s> [doc]` | `node.py migrate-store --apply`: the dry run, then a copy, then `--migrate-store --apply` | `run/<s>.store-<UTC stamp>/`, the carried store, the old one under `kept-<stamp>/` in the store directory | confirm, no running node, the dry run passing | deny |
| `store-reinit <s> [doc]` | `node.py reinit-store`: a copy, then `--init-store --force` | `run/<s>.store-<UTC stamp>/`, a new store; every other file in the store directory removed, its directories left and named; `mm.state` made again where there is a `quote-wide.json` | confirm, no running node | deny |
| `state-reinit <s> [doc]` | `node.py reinit-state`: where `mm.state` is there, a copy and then `--init-state quote-wide.json --force`; where it is not, `--init-state quote-wide.json` | `run/<s>.state-<UTC stamp>` when there was a file, a new `mm.state` | confirm, no running node, a `quote-wide.json` | deny |
| `preflight <s> [doc]` | `service.sh check`, `node.py spare-cores`, `rotate-log.sh --dry-run`, then `node.py check` under the `.env` | nothing | systemd, logrotate, a spare core, `.env` complete | allow |
| `run <s> [doc] [node flags]` | `preflight`, `service.sh log` (the copier), then `service.sh run … node.py run` | the launch record `run/<s>.pid`, the transient units `<s>` and `<s>.log`, `logs/<s>.log` | sudo (for `systemd-run`) | deny |

`run` starts the copier, the service `<s>.log`, on the spare cores before the
node, so the copy begins at the node's first line; a node that does not stay up
stops it. It passes the node's service `NO_COLOR=1` and, when the caller set it,
`RUST_LOG`. Everything after the document goes to the node, so the document must
be named before a flag: `just run <s> node.yaml --start`.

Every store and state recipe but `store-init` takes the launch record, so
each is refused while the strategy's node runs. `store-init` runs the
node's `--init-store` every time and the node decides: it creates a store
where there is none, touches nothing in one that matches the document, and
refuses one that does not.

## Node, running

| Recipe | Runs | Writes | Setting |
| --- | --- | --- | --- |
| `logs <s>` | `journalctl --unit=<s> --lines=200 --follow --output=cat` | nothing; never returns | allow |
| `logrotate-dry <s>` | `rotate-log.sh --dry-run <s>` | nothing | allow |
| `logrotate <s> [--force]` | `rotate-log.sh <s>`: logrotate as the caller, by `logrotate.conf` | `logs/<s>.log` set aside when due, or now with `--force`; its state in `logs/<s>.logrotate` | ask |
| `service <s>` | `systemctl status <s> --lines=20`, or the last 10 journal lines when it is not loaded, then whether `<s>.log` runs | nothing | allow |
| `services` | `systemctl is-active` for each directory under `strategy/` | nothing | allow |
| `check-node <s>` | `node.py pid`, then `isolate-cores.sh --check --pid` | nothing | ask |
| `status <s>` | `control <s> status` | nothing; one request to the node | ask |
| `control <s> <command>` | `node.py endpoint`, then `control.sh` under the `.env` | depends on the command | deny, every command |
| `start <s>` | `control <s> start` | trading state | deny |
| `stop <s>` | `control <s> stop` | trading state | deny |
| `term <s>` | `node.py term run/<s>.pid` | SIGTERM to the node; removes the record once it is gone | deny |

`just logs` is on the allow list and still never returns: an agent never
calls it. The bounded read is the copy, `logs/<s>.log`, read with `tail` or
`grep`. The copier rotates it about once a minute by `logrotate.conf`: in
the first minute of each day by the host's clock the day just ended is set
aside as `logs/<s>.log-<YYYYMMDD-HHMMSS>`, all but the newest of those
gzipped, seven kept.

The repository denies `just control *` whole, the reading commands included,
so a control-plane read other than `just status` is the operator's to run, or
that of the session they ask for it by name ([remote-upgrade.md](remote-upgrade.md)).

## Control commands

`just control <s> <command> [section] [depth]`. `control.sh` mints a fresh
`cmd_id` on every call for `start`, `stop`, `trip`, `clear`, `drain` and
each `start`, `trip`, `clear` and `stop` that `cycle` sends, and curl does
not retry, so running one again is a new command, never a replay. A
`strategy` method carries no `cmd_id` and is never cached: each call reaches
the strategy.
What a repeat does is the node's (engine-middleware's `docs/STRATEGY.md`,
"The lifecycle from outside"): `start` at `Running` or `Resuming` is a
no-op and at `Stopping` is refused; `stop` at `Ready` is a no-op and at
`Stopping` sends the cancels again; `trip` and `clear` apply in every
state; `drain` sweeps again in every state.

| Command | Method | Effect |
| --- | --- | --- |
| `status` | `node.status` | reads: state, `dry_run`, sources, `waiting`, `last_stop` |
| `health` | `node.health` | reads: state and `trading` |
| `state` | `node.state` | reads: the state alone |
| `watch` | `node.state` every second | reads; loops until interrupted |
| `omsdump [exchange:symbol]` | `debug.omsdump` | reads: open orders and positions, every field |
| `bookdump [exchange:symbol] [depth]` | `debug.bookdump` | reads, on the engine thread: one at a time, never in a loop |
| `start` | `node.start` | trades: `Ready` to `Resuming`, then `Running` once ready |
| `stop` | `node.stop` | pulls orders: drains to `Ready` |
| `trip` | `node.trip` | stops placing; cancels still go out; moves no state |
| `clear` | `node.clear` | clears the trip: a running strategy places again |
| `drain` | `orders.drain` | cancels the node's open orders once; not a stop |
| `cycle` | start, 5 s, trip, clear, stop | trades: an integration drill, never on a live document |
| `strategy <method> [json]` | `strategy.<method>` | the strategy's own methods, if it serves any |

A maker node that keeps a state file serves `strategy quote_wide` (every
symbol's windows) and `strategy set_quote_wide '<body>'` (one symbol's whole
week); the bodies are in strategy-market-maker's `docs/API.md`.
strategy-hedge-unwind's node serves `strategy status`.

## Repository

| Recipe | Runs | Setting |
| --- | --- | --- |
| `check` (alias `c`) | `lint`, then `test` | allow |
| `lint` | `shellcheck scripts/*.sh` | allow |
| `test [args]` | `python3 -I -m unittest discover -s tests`, arguments to unittest | allow |

A test drives a host script only through its read-only and dry-run shapes,
the launcher against a stand-in binary and a host read from a temporary
directory, the service script against stand-ins for systemd's tools, and
the store script's store and state steps against a stand-in node. The
strategy tests read every strategy's documents through the launcher, hold
each `.env.example` blank and complete, and hold each `quote-wide.json`
beside a document with whole weeks.

## What a recipe adds to its script

- The `known` guard: a strategy name matches `^[A-Za-z0-9][A-Za-z0-9_-]*$`
  and is a directory under `strategy/`; a document is a relative path with
  no `..`, so one strategy never runs another's document.
- The `.env`, through `with-env.sh`, on `cores`, `dry-boot`, the store and
  state recipes, the launcher's check in `preflight`, the node in `run`, and
  the `control.sh` step of `control`, `status`, `start` and `stop`. `term`,
  `check-node`, `reboot`, the `endpoint` step of `control` and the
  `spare-cores` step of `preflight` run `scripts/node.py` without it.
- The launch record, `--pidfile run/<s>.pid`, on `preflight`, `run` and every
  store and state recipe but `store-init`.
- The confirmation before `isolate`, `isolate-undo`, `ship-logs`,
  `store-migrate`, `store-reinit` and `state-reinit`, and the prompt in
  `reboot` after the status is shown.
- Nothing else: what a script does is in the script and its header.

The private `node` recipe, which hands the launcher any subcommand, and
`just --yes`, which skips every confirmation, are denied with the rest.
