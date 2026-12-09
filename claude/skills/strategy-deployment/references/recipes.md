# The recipes

Every recipe in `strategy-deployment`'s `justfile` at `c41d1ef`: what it
runs, what it writes, what it needs, and how the repo's own
`.claude/settings.json` treats it for a session rooted there (allow, ask,
deny). `<s>` is a strategy, `[doc]` a document inside it, `node.yaml` unless
named. Run from the repository root on the host.

## Contents

- [Host](#host)
- [Node, before it runs](#node-before-it-runs)
- [Node, running](#node-running)
- [Control commands](#control-commands)
- [Repository](#repository)
- [What a recipe adds to its script](#what-a-recipe-adds-to-its-script)

## Host

| Recipe | Runs | Writes | Needs | Repo setting |
| --- | --- | --- | --- | --- |
| `host-status` | `isolate-cores.sh --status` | nothing | no root | allow |
| `isolate-dry <cores> [flags]` | `isolate-cores.sh --cores <cores> --dry-run` | nothing; prints each change | no root | allow |
| `isolate <cores> [flags]` | `sudo isolate-cores.sh --cores <cores>` | the boot command line (a marked GRUB drop-in, or grubby entries), the irqbalance ban, IRQ affinities now | confirm, sudo, then a reboot | deny |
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
mount.

## Node, before it runs

| Recipe | Runs | Writes | Needs | Repo setting |
| --- | --- | --- | --- | --- |
| `cores <s> [doc]` | `node.py show` under the `.env` | nothing | the `.env` file, Linux `/sys` | allow |
| `dry-boot <s> [doc]` | `node.py dry-boot`: execs `$NODE_BIN --config <doc> --dry-boot` | nothing; opens no socket | `.env` complete, `NODE_BIN` | ask |
| `store-init <s> [doc]` | `node.py init-store`: execs `--init-store` | the store files under `node.store.dir` | the tmpfs mount, `.env` complete | deny |
| `preflight <s> [doc]` | `service.sh check`, then `node.py check` | nothing | systemd, `.env` complete | allow |
| `run <s> [doc] [node flags]` | `preflight`, then `service.sh run … node.py run` | the launch record `run/<s>.pid`, a transient systemd unit | sudo (for `systemd-run`) | deny |

`run` passes the service `NO_COLOR=1` and, when the caller set it,
`RUST_LOG`. Everything after the document goes to the node, so the document
must be named before a flag: `just run <s> node.yaml --start`.

## Node, running

| Recipe | Runs | Writes | Repo setting |
| --- | --- | --- | --- |
| `logs <s>` | `journalctl --unit=<s> --lines=200 --follow` | nothing; never returns | allow |
| `service <s>` | `systemctl status <s>`, or the last journal lines when it is not loaded | nothing | allow |
| `services` | `systemctl is-active` for each directory under `strategy/` | nothing | allow |
| `check-node <s>` | `node.py pid`, then `isolate-cores.sh --check --pid` | nothing | ask |
| `status <s>` | `control <s> status` | nothing; one request to the node | ask |
| `control <s> <command>` | `node.py endpoint`, then `control.sh` under the `.env` | depends on the command | deny, every command |
| `start <s>` | `control <s> start` | trading state | deny |
| `stop <s>` | `control <s> stop` | trading state | deny |
| `term <s>` | `node.py term run/<s>.pid` | SIGTERM to the node; removes the record once it is gone | deny |

The repo denies `just control *` whole, the reading commands included, so
in a session rooted there a control-plane read other than `just status` is
the operator's to run.

## Control commands

`just control <s> <command> [section] [depth]`. Each command carries a fresh
`cmd_id`, so a retry after a timeout is answered from the node's cache
rather than applied twice.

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

## Repository

| Recipe | Runs | Repo setting |
| --- | --- | --- |
| `check` (alias `c`) | `lint`, then `test` | allow |
| `lint` | `shellcheck scripts/*.sh` | allow |
| `test [args]` | `python3 -I -m unittest discover -s tests`, arguments to unittest | allow |

A test drives a host script only through its read-only and dry-run shapes,
the launcher against a stand-in binary and a host read from a temporary
directory, and the service script against stand-ins for systemd's tools. The
launcher tests also read every strategy's documents, and each `.env.example`
is held blank and complete. A machine's own rules may route `just test` and
`just check` elsewhere; they win.

## What a recipe adds to its script

- The `known` guard: a strategy name matches `^[A-Za-z0-9][A-Za-z0-9_-]*$`
  and is a directory under `strategy/`; a document is a relative path with
  no `..`, so one strategy never runs another's document.
- The `.env`, through `with-env.sh`, on every recipe that execs the launcher
  or the control script.
- The confirmation before `isolate` and `isolate-undo`, and the prompt in
  `reboot` after the status is shown.
- Nothing else: what a script does is in the script and its header.
