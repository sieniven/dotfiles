---
name: strategy-deployment
description: >-
  Deploying and operating a Pagoda Labs strategy built on engine-middleware
  as a node on a Linux host, through strategy-deployment. The model (a
  strategy directory, its documents, the `.env` that carries NODE_BIN, the
  launch record, a transient systemd service, the journal and its copy under
  logs/), every `just` recipe with what it changes and whether an agent may
  run it, the lifecycle from cores and dry boot to run, start, stop and
  term, what the launcher refuses and why, the two keys that make a node
  trade, stores and state files on tmpfs, carries, quote-wide windows,
  bringing a strategy's document across, a binary or document change,
  putting a new strategy-market-maker release on a host through remote.py,
  comparing a live node with its document before a restart, and collecting a
  node's log for a debugger. Use when asked to deploy, launch, restart,
  upgrade, stop or check a node or to prepare a host or a document for one,
  or when a `just` recipe, a node.yaml, a host document or a `.env.example`
  is named.
---

# Deploying a strategy on engine-middleware

How a strategy built on engine-middleware becomes a node on a host, and how
that node is run, watched, changed and stopped. The tooling is the
`strategy-deployment` repository (`~/dev/strategy/strategy-deployment`): one
directory per deployed strategy, the scripts that prepare a host and launch
a node, and the `just` recipes that drive them.

Neighbours: isolating a host's cores is `linux-cpu-isolation` and proving
them quiet is `os-jitter-diagnosis`; reading a node's log is `log-analysis`;
an incident on a running node is `live-trading-debugging` and then
`engine-middleware-debugging`; what a node's boot and log lines mean, and a
venue's own block in a document, are engine-middleware's `docs/STRATEGY.md`
and `docs/venues/`, with the venue's own side in `quant-trading-crypto-struct`
or `quant-trading-apex`; which host is which is the machine's `ssh-hosts`
skill.

The source of truth is the checkout: `README.md` (the operator's runbook),
`CLAUDE.md` (the rules an agent keeps), `.claude/settings.json`, the
`justfile`, each script's header, and engine-middleware's `docs/STRATEGY.md`
under "Running a node". Where the checkout differs from this skill, the
checkout wins: run `just --list` and read the recipe before leaning on a row
here.

## Rules that come first

1. **An agent here never changes a host or a node.** `.claude/settings.json`
   denies every recipe that does, for every session and every subagent. An
   agent prepares: the document, the env template, the script change with
   its tests, and the ordered commands an operator runs, each with what it
   changes and what to read back. It asks before a recipe on the `ask` list,
   one that execs the node binary, reaches a running node or writes under
   `logs/`. A denied recipe is the operator's to run, and a denial is never
   routed around. The one exception is the user telling the session itself to do
   one action, on a strategy and a host they name: it is done for that action
   alone, as [references/remote-upgrade.md](references/remote-upgrade.md) has
   it, and never by a subagent.
2. **A deployment host is read, not changed.** By any route, an agent reads
   configs and logs only. A read-only recipe run over ssh is still a
   command on that host. Over ssh neither `.claude/settings.json` nor its
   hook sees the command, so the agent holds itself to the lists: what is
   denied here is not run there, but by rule 1's exception, and what asks here
   is asked for first.
3. **A `.env` is never read, printed, copied or committed.** `just cores`
   reports each variable a document reads as `set` or `unset`, which is all
   a plan needs. Filling it in is the operator's.
4. **The live node is compared with the new configuration before every
   redeployment**, first, before anything is stopped: a new binary, a changed
   document, a rollback or a plain restart, on UAT as in production. Read what
   the node runs now, set it against the document it will boot on, tell the
   user every difference and what the restart does to it, and go on only when
   they have said what to do with each. A compare that could not be made stops
   the redeployment and is reported; it is never skipped because the change
   looks small. An earlier compare does not count once the node, the document
   or a live setting has changed. How:
   [references/remote-upgrade.md](references/remote-upgrade.md#compare-the-live-node-with-the-document).
5. **Preview before the act.** `cores`, `dry-boot` and `preflight` before
   `run`; `store-migrate-dry` before `store-migrate`; `host-status` and the
   `-dry` twin before `isolate` or `isolate-undo`; `ship-logs-dry` before
   `ship-logs`. A refusal is read and resolved, never routed around.
6. **Going live takes two keys, both the operator's**: `engine.dry_run: false`
   in the committed document, and a start (`just start`, or `--start` on the
   launch). Every host document already holds the first, so on one the start is
   the only key left. Never flip the first or add the second to a command on
   your own reading of the task.
7. **An example document is its strategy repository's.** It matches the
   original byte for byte with only its comments changed: change the
   original there, then bring it across. A host document, `node.yaml.prod`
   or `node.yaml.uat`, is live configuration authored here;
   `.claude/settings.json` asks before an edit of a `.prod` one.
8. **A node is stopped by `just term` and nothing else.** No `kill -9`, no
   `systemctl kill`; systemd refuses `systemctl stop` and `restart` for the
   service. A killed node cancels nothing and leaves its orders at the venue.
9. **Exposure is settled at the venue.** After any stop, crash or reboot,
   the venue's own open orders and positions are the check, not the node's
   exit code and not the service's state.

## The model

- **A strategy** is one directory under `strategy/`, named for what it runs
  (`strategy-mm-bitget`, `strategy-mm-mena`, `strategy-mm-apex`,
  `strategy-hedge-unwind`). The name is everything: its service, its journal
  identifier, its launch record `run/<strategy>.pid`, its log copy
  `logs/<strategy>.log` and its environment `strategy/<strategy>/.env` are
  found from it alone.
- **A document** is a YAML file inside that directory, `node.yaml` unless a
  recipe names another (`examples/mock/node.yaml`, `node.yaml.prod`). A
  strategy never runs a document from outside its own directory. `engine:`
  and `node:` are the middleware's blocks, the rest are the strategy's own;
  an unknown key fails the boot.
- **A host document**, `node.yaml.prod` or `node.yaml.uat`, is what a host
  runs: live, `dry_run: false`, authored and committed here.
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
- **The copier**, the service `<strategy>.log`, copies the node's journal
  lines to `logs/<strategy>.log` about once a second, on the spare cores,
  and rotates the file daily by `logrotate.conf`, a week kept.
- **The store** is the node's files under `node.store.dir` on tmpfs. A maker
  that keeps `quote-wide.json` beside its document also has a state file,
  `mm.state`, beside the store, made from that file.
- **The control server** is the node's JSON-RPC endpoint. The recipes read
  it from the document the running node was launched with, so a command
  reaches that node and no other; `PGD_CONTROL_TOKEN` comes from the `.env`.

## The lifecycle

A node goes through these in order. Arguments are `<strategy> [document]`.

| Recipe | Node after it | What it does |
| --- | --- | --- |
| `just cores` | not running | prints the cores to isolate, the spare cores, the mask and each variable as set or unset |
| `just dry-boot` | not running | execs the binary with `--dry-boot`: wires the document, opens nothing, exits 0 |
| `just store-init` | not running | execs `--init-store`: creates the store files, and `mm.state` from `quote-wide.json`; again after every reboot |
| `just preflight` | not running | every refusal `run` would meet, or the launch summary |
| `just run` | `Ready` | preflight, the copier, then the service; connects, builds books, places nothing |
| `just start` | `Resuming`, then `Running` | `node.start`: real orders unless the document is a dry run |
| `just stop` | `Stopping`, then `Ready` | `node.stop`: cancels every order; the process stays up |
| `just term` | ended | SIGTERM, then waits up to 90 s for the drain; the service ends with it |

`run` returns once the service has lived a second; a node that ends sooner
is reported with its output. Arguments after the document go to the node:
`just run <strategy> node.yaml --start` trades without waiting for a start,
and `--dry-run` forces send suppression on whatever the document says. Node
flags need the document named, even the default one.

## Recipes by what they change

| Effect | Recipes | Setting |
| --- | --- | --- |
| reads only | `host-status`, `isolate-dry`, `isolate-undo-dry`, `isolate-check`, `ship-logs-dry`, `cores`, `preflight`, `services`, `service`, `logrotate-dry` | allow |
| reads, never returns | `logs` | allow; an agent never calls it |
| reads the running node's threads | `check-node` | ask |
| reads a live node's control plane | `status`; `control <s> health\|state\|watch\|omsdump\|bookdump` | ask; deny |
| execs the node binary, writes nothing | `dry-boot`, `store-migrate-dry` (which takes the store's locks) | ask |
| writes under `logs/` | `logrotate` | ask |
| writes the store or the state file | `store-init`, `store-migrate`, `store-reinit`, `state-reinit` | deny |
| starts a node | `run` | deny |
| trades | `start`, `run … --start`, `control <s> clear`, `control <s> cycle` | deny |
| pulls orders | `stop`, `control <s> trip`, `control <s> drain` | deny |
| ends the node | `term` | deny |
| changes the host (sudo) | `isolate`, `isolate-undo`, `reboot`, `store-mount`, `ship-logs` | deny |
| the repository's own gate | `check`, `lint`, `test` | allow |

Two recipes never return on their own: `just logs` follows the journal and
`control <s> watch` loops every second. The bounded read is the copy,
`logs/<s>.log` (see Evidence). `bookdump` asks the engine thread for a copy:
one at a time, never in a loop. What each recipe runs, writes and needs is
in [references/recipes.md](references/recipes.md).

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
- `preflight` and `run` first check, each stopping at its own refusal, that
  the service can start, that a spare core is left for the copier, and that
  logrotate takes `logrotate.conf`; then the launcher's check.
- `dry-boot` and the store recipes run unpinned and check no placement. A
  dry boot logs where the document would put each pinned thread and pins
  none. The proof of placement is `just check-node`, each pinned thread read
  back from the running process against the isolated cores.

Every refusal with what resolves it, the launch record, the store and state
steps, and the service's and the copier's properties are in
[references/launcher.md](references/launcher.md).

## Going live

Every example ships `engine.dry_run: true`: the node runs, reaches
`Running`, and mints orders that never reach a venue (`trading: false` on
`/health`). Every host document ships `dry_run: false`. A live node needs
both keys: `dry_run: false` in the document, with the risk bounds the build
then requires on every traded instrument, and a start. `--dry-run` on the
launch can only force suppression on; nothing on the command line turns it
off. `--start` is a flag only, never a document key, so a copied document
cannot make a node trade at boot. What a deployed document must hold, the
per-strategy notes, the quote-wide windows and the steps to add a strategy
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
refuses to boot until the store exists again. After every reboot, for a
document that sets `node.store`:

```sh
just isolate-check
just store-init <strategy>
just run <strategy>
```

The store holds what the venue cannot restate: the node's orders with their
roles, each position's average price, realised PnL, fees and funding, and in
`mm.state` each symbol's day start and quote-wide windows. A reboot loses
those figures, and the node comes back knowing only what the venue states.
The order of `engine.instruments`, `engine.accounts` and `engine.assets` is
part of the store: a change to them, or a binary with a newer store format,
leaves a store the launch refuses. `just store-migrate-dry` says what a
carry keeps, creates and drops, and `just store-migrate` carries it; what
the carry refuses needs `just store-reinit`, which drops every figure. The
ordered steps for a first launch, a binary upgrade, a document change, a
reboot and a rollback are in [references/runbooks.md](references/runbooks.md).

## Evidence

| Question | Read |
| --- | --- |
| does it run, since when, how did it end | `just service <s>`; a failed service stays loaded until the next `run` |
| what is every strategy doing | `just services` |
| what exactly was launched | the launcher's summary at the head of the run, in the journal and in `logs/<s>.log`, or in the rotated `logs/<s>.log-*` that holds the run's first day |
| a bounded copy of the log | `logs/<s>.log` and the rotated `logs/<s>.log-*`, or `journalctl --unit=<s> --output=cat --no-pager --since '<time>' > <file>` |
| are the threads where the document says | `just check-node <s>` |
| what the node thinks | `just status <s>`: one control-plane read on a live node, asked first |

The journal keeps what `journald.conf` allows and drops the oldest past
that; `logs/` keeps a week. Copy a run's log before it ages out. A debugger
works on the copy, never on the host; `logs-reader` reads it.

`logs/<s>.log` holds the journal's lines for the unit as printed, with no
journald prefix: the node's own, systemd's lines about the unit around
them, and a line of the copier's own when it sets an unreadable cursor
aside. `logs/<s>.cursor` (`.cursor.bad` once set aside) and
`logs/<s>.logrotate` beside it are the copier's state, not logs. A copier
started with no cursor skips what the journal already holds of the
service, so the copy begins at the node's first line only when the copier
ran before the node, as `just run` arranges, or resumes from a cursor an
earlier copy left. A run whose launcher's summary is in neither the copy
nor its rotated files has lost its first lines there, to a first copier
started after the node, a cursor set aside, or the week `logs/` keeps: read
them from the journal while it keeps them.

## What the repository does not define

- How `NODE_BIN` is built and reaches the host. For strategy-market-maker,
  from a dev machine through `remote.py`, it is
  [references/remote-upgrade.md](references/remote-upgrade.md); for another
  strategy ask, do not invent a path.
- A recipe for the wider `adopted: true` drain.
- Monitoring. A node's exporter and alerts are in its document; the scrape,
  rules and dashboards live in the monitor repositories. `ship-logs` sends
  the logs to CloudWatch Logs; the group is made in `infra-pgd-aws`.

## Gotchas

1. Ctrl-C in `just logs` leaves the log, not the node; an agent reads
   `logs/<s>.log` instead.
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
    can stop one. Plan a reboot as rule 4's compare, then a `term`.
11. `RUST_LOG` is the one variable `run` carries in; an `export` of anything
    else in the shell never reaches the node.
12. The summary's sha256 is the binary that runs. A `NODE_BIN` changed in
    `.env` takes effect at the next `run`, not before.
13. A host whose every housekeeping core is an isolated core's SMT sibling
    has no spare core: `preflight` refuses it, since the copier may not
    share a physical core with a pinned thread.
14. A restart drops every switch and section set over the control server, and
    a symbol the document has `active_at_boot: false` comes back quoting
    nothing on a healthy node. Rule 4's compare shows both.
15. A quote-wide week set over the control server lives in `mm.state`
    alone: a reboot, `store-reinit` or `state-reinit` puts back the week in
    `quote-wide.json`.
