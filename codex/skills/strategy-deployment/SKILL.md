---
name: strategy-deployment
description: >-
  Deploying and operating a Pagoda Labs (PGD) strategy built on
  engine-middleware as a node on a Linux host, through the strategy-deployment
  repository. The model (a strategy directory, its node document, the `.env`
  that carries NODE_BIN, the launch record, a transient systemd service, the
  journal), every `just` recipe with what it changes (reads, runs the binary,
  writes the store, starts a node, trades, pulls orders, ends the node, changes
  the host), the lifecycle from cores and dry boot to run, start, stop and
  term, what the launcher refuses and why, the two keys that make a node
  trade, stores on tmpfs and reboots, bringing a strategy's document across, a
  binary or document change with its store carry, and collecting a node's log
  for a debugger. Use when working in strategy-deployment, when asked to
  deploy, launch, restart, upgrade, stop or check a node or to prepare a host
  or a document for one, or when a `just` recipe, a node.yaml or a
  `.env.example` there is named.
---

# Deploying a strategy on engine-middleware

How a strategy built on engine-middleware becomes a node on a host, and how
that node is run, watched, changed and stopped. The tooling is the
`strategy-deployment` repository (`~/dev/strategy/strategy-deployment`): one
directory per deployed strategy, the scripts that prepare a host and launch a
node, and the `just` recipes that drive them.

Neighbours: isolating a host's cores is `linux-cpu-isolation` and proving
them quiet is `os-jitter-diagnosis`; an incident on a running node is
`live-trading-debugging` and then `engine-middleware-debugging`; a venue's
own block in a document is `quant-trading-crypto-struct` or
`quant-trading-apex`; which host is which is the machine's `ssh-hosts` skill.

The source of truth is the checkout: `README.md` (the operator's runbook),
`CLAUDE.md` (the rules an agent keeps), the `justfile`, each script's header,
and engine-middleware's `docs/STRATEGY.md` under "Running a node". This
skill was checked against strategy-deployment `c41d1ef` and engine-middleware
2.2.3 (`1bb37f0e`). Where the checkout differs, the checkout wins: run
`just --list` and read the recipe before leaning on a row here.

## Rules that come first

1. **Nothing changes a host or a node unless asked in so many words**: the
   action, the strategy and the host, each named. A general "deploy it" or
   "get it running" is a request for the plan and the commands, not for the
   run. The repo's `.claude/settings.json` denies the changing recipes to a
   session rooted in that repo; it binds nowhere else, so on every other
   path, and on a dev box whose `.env` names a real venue, this rule is the
   only barrier.
2. **A deployment host is a remote host.** The global rule holds: read
   configs and logs only, by any route, and one explicit permission per
   action for anything else. A read-only recipe run over ssh is still a
   command on that host.
3. **A `.env` is never read, printed, copied or committed.** `just cores`
   reports each variable a document reads as `set` or `unset`, which is all
   a plan needs. Filling it in is the operator's.
4. **Preview before the act.** `cores`, `dry-boot` and `preflight` before
   `run`; `host-status` and the `-dry` twin before `isolate` or
   `isolate-undo`. A refusal is read and resolved, never routed around.
5. **Going live takes two keys, both the operator's**: `engine.dry_run:
   false` in the committed document, and a start (`just start`, or `--start`
   on the launch). Never flip the first or add the second to a command on
   your own reading of the task.
6. **A document is its strategy repository's.** An example here matches the
   original byte for byte with only its comments changed. Change the
   original there, then bring it across.
7. **A node is stopped by `just term` and nothing else.** No `kill -9`, no
   `systemctl kill`; systemd refuses `systemctl stop` and `restart` for the
   service. A killed node cancels nothing and leaves its orders at the venue.
8. **Exposure is settled at the venue.** After any stop, crash or reboot,
   the venue's own open orders and positions are the check, not the node's
   exit code and not the service's state.

## The model

- **A strategy** is one directory under `strategy/`, named for what it runs
  (`strategy-mm-bitget`, `strategy-mm-mena`, `strategy-mm-apex`). The name
  is everything: its service, its journal identifier, its launch record
  `run/<strategy>.pid` and its environment `strategy/<strategy>/.env` are
  found from it alone.
- **A document** is a YAML file inside that directory, `node.yaml` unless a
  recipe names another (`examples/mock/node.yaml`). A strategy never runs a
  document from outside its own directory. Three blocks: `engine:` and
  `node:` are the middleware's, the third is the strategy's own; an unknown
  key fails the boot.
- **The `.env`** beside the documents holds `NODE_BIN`, the node binary
  itself and never a wrapper, plus every variable the documents read through
  `!env`. `scripts/with-env.sh` reads it as data (`NAME=value` lines, no
  expansion) and no recipe starts a node without it, so a node never runs on
  what a shell happens to export. `.env.example` is the committed template:
  every name, no value.
- **The launcher**, `scripts/node.py`, reads the document and the host,
  refuses or computes the affinity mask, takes the mask and execs
  `$NODE_BIN --config <document> [flags]` from the document's directory.
  Nothing moves a thread afterwards.
- **The service.** `just run` starts the launcher as a transient systemd
  service named for the strategy (`sudo systemd-run`, no unit file), running
  as the user who asked, so it outlives the shell and the ssh login. Its
  environment is systemd's and the `.env`, plus `RUST_LOG` if the caller set
  it; nothing else of the caller's shell reaches it.
- **The journal** holds what the node prints, under the strategy's name.
  Each run opens with the launcher's summary: document and binary with their
  sha256, profile, mask, housekeeping cores and `dry_run`.
- **The control server** is the node's JSON-RPC endpoint. The recipes read
  it from the document the running node was launched with, so a command
  reaches that node and no other; `PGD_CONTROL_TOKEN` comes from the `.env`.

## The lifecycle

A node goes through these in order. Arguments are `<strategy> [document]`.

| Recipe | Node after it | What it does |
| --- | --- | --- |
| `just cores` | not running | prints the cores to isolate, the mask and each variable as set or unset |
| `just dry-boot` | not running | execs the binary with `--dry-boot`: wires the document, opens nothing, exits 0 |
| `just store-init` | not running | execs `--init-store`: creates the store files; again after every reboot |
| `just preflight` | not running | every refusal `run` would meet, or the launch summary |
| `just run` | `Ready` | preflight, then the service; connects, builds books, places nothing |
| `just start` | `Resuming`, then `Running` | `node.start`: real orders unless the document is a dry run |
| `just stop` | `Stopping`, then `Ready` | `node.stop`: cancels every order; the process stays up |
| `just term` | ended | SIGTERM, then waits up to 90 s for the drain; the service ends with it |

`run` returns once the service has lived a second; a node that ends sooner
is reported with its output. Arguments after the document go to the node:
`just run <strategy> node.yaml --start` trades without waiting for a start,
and `--dry-run` forces send suppression on whatever the document says. Node
flags need the document named, even the default one.

## Recipes by what they change

| Effect | Recipes |
| --- | --- |
| reads only | `host-status`, `isolate-dry`, `isolate-undo-dry`, `isolate-check`, `cores`, `preflight`, `services`, `service`, `logs`, `check-node` |
| reads a live node's control plane | `status`, `control <s> health\|state\|watch\|omsdump\|bookdump` |
| execs the node binary, opens nothing | `dry-boot` |
| writes the store | `store-init` |
| starts a node | `run` |
| trades | `start`, `run … --start`, `control <s> clear`, `control <s> cycle` |
| pulls orders | `stop`, `control <s> trip`, `control <s> drain` |
| ends the node | `term` |
| changes the host (asks first, sudo) | `isolate`, `isolate-undo`, `reboot`, `store-mount` |
| the repository's own gate | `check`, `lint`, `test` |

Two recipes never return on their own: `just logs` follows the journal and
`control <s> watch` loops every second. From an agent, read a bounded copy
instead (see Evidence). `bookdump` asks the engine thread for a copy: one at
a time, never in a loop. What each recipe runs, writes and needs is in
[references/recipes.md](references/recipes.md).

## What the launcher decides

- A `shared` document runs under the housekeeping cores alone (online less
  isolated), so it never lands on a core isolated for another node.
- A `!dedicated { engine: N, connectivity: [N, ...] }` document runs under
  the housekeeping cores plus the cores it names, and is refused until the
  kernel isolates every one of them. The node pins its own threads; the
  launcher only widens the mask.
- It refuses, every reason at once and before anything starts: an unreadable
  document, a variable read through `!env` that is unset or empty, a missing
  or non-executable `NODE_BIN`, a named core that is offline or not
  isolated, no core left for the unpinned threads, a launch record whose
  node still runs, and a pinned core another running node names.
- `dry-boot` and `store-init` run unpinned and check no placement. A dry
  boot logs where the document would put each pinned thread and pins none.
  The proof of placement is `just check-node`, each pinned thread read back
  from the running process against the isolated cores.

Every refusal with what resolves it, the launch record and the service's
properties are in [references/launcher.md](references/launcher.md).

## Going live

Every example ships `engine.dry_run: true`: the node runs, reaches
`Running`, and mints orders that never reach a venue (`trading: false` on
`/health`). A live node needs both keys: `dry_run: false` in the document,
with the risk bounds the build then requires on every traded instrument, and
a start. `--dry-run` on the launch can only force suppression on; nothing on
the command line turns it off. `--start` is a flag only, never a document
key, so a copied document cannot make a node trade at boot. What a deployed
document must hold, the per-strategy notes and the steps to add a strategy
are in [references/documents.md](references/documents.md).

## Stopping, from lightest to last

| Step | Recipe | What it does | What it leaves |
| --- | --- | --- | --- |
| stop placing | `control <s> trip` | sets every kill switch; cancels still go out | resting orders stay; state still reads `Running` |
| pull the quotes | `control <s> drain` | cancels the node's open orders once | a running strategy may quote again, so trip first |
| stop trading | `stop` | drains to `Ready`, bounded at 10 s | the process, its sessions and its positions |
| end the process | `term` | SIGTERM, the same drain, exit | the store; positions are not flattened |

No step flattens inventory. `term` that times out says so and kills
nothing: wait and run it again. A shutdown stops the service the same way,
before the network goes down, and kills a node still running after 90 s.
`just reboot` is refused while any node runs.

## Stores and reboots

A node's store lives on tmpfs (`just store-mount`, once per host). It
survives a restart and not a reboot: the mount comes back empty and the node
refuses to boot until the store exists again. After every reboot:

```sh
just isolate-check
just store-init <strategy>
just run <strategy>
```

The store holds what the venue cannot restate: the node's orders with their
roles, each position's average price, realised PnL, fees and funding. A
reboot loses those figures, and the node comes back knowing only what the
venue states. A document change that reaches the store (instruments,
accounts, `order_slots`, sources) or a binary with a newer store format
leaves a store the launch refuses; the node's `--migrate-store` carries it,
and no recipe wraps that flag. The ordered steps for a first launch, a
binary upgrade, a document change, a reboot and a rollback are in
[references/runbooks.md](references/runbooks.md).

## Evidence

| Question | Read |
| --- | --- |
| does it run, since when, how did it end | `just service <s>`; a failed service stays loaded until the next `run` |
| what is every strategy doing | `just services` |
| what exactly was launched | the launcher's summary at the head of the run in the journal |
| a bounded copy of the log | `journalctl --unit=<s> --output=cat --no-pager --since '<time>' > <file>` |
| are the threads where the document says | `just check-node <s>` |
| what the node thinks | `just status <s>`: one control-plane read, asked for by name on a live node |

The journal keeps what `journald.conf` allows and drops the oldest past
that, so copy a run's log before it ages out. A debugger agent works on the
copy, never on the host.

## What the repository does not define

- How `NODE_BIN` is built and reaches the host. The strategy repositories
  build a release binary; nothing here ships it. Ask, do not invent a path.
- A recipe for `--migrate-store`, or for `--init-store --force`.
- Monitoring. A node's exporter and alerts are in its document; the scrape,
  rules and dashboards live in the monitor repositories.
- A live `node.yaml`: at the stamped commit no strategy has one, so every
  recipe names an example document.

## Gotchas

1. Ctrl-C in `just logs` leaves the log, not the node.
2. `just stop` is not the end of the process; `just term` is.
3. `drain` without `trip` on a running strategy: it quotes again.
4. A tripped node still answers `Running` and `trading: true`; only the
   `pgd_risk_kill_switch` metric shows the trip.
5. `Running` on a dry-run document is not trading: read `dry_run` in the
   launch summary or `node.status`.
6. A dry boot that passes says nothing about cores: it runs unpinned.
7. `just cores` and `just preflight` read `/sys` and systemd: they answer
   only on the Linux host, not on a laptop.
8. `isolate` refuses a host that already isolates other cores; it never
   merges. Undo, reboot, then isolate the full set.
9. Two nodes on one host need their own control port and exporter port, and
   may not name the same pinned core.
10. A package upgrade or `systemctl restart` cannot restart a node; a reboot
    can stop one. Plan reboots as a `term` first.
11. `RUST_LOG` is the one variable `run` carries in; an `export` of anything
    else in the shell never reaches the node.
12. The summary's sha256 is the binary that runs. A `NODE_BIN` changed in
    `.env` takes effect at the next `run`, not before.
