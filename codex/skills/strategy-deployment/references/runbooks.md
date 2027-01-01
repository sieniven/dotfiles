# Runbooks

Ordered steps for the common deployment jobs, each command marked with what
it changes. They are written to be handed to an operator: an agent runs
the lines marked `reads` that `.claude/settings.json` allows, asks before
the ones it lists under `ask`, and hands over the rest.
`<s>` is the strategy; add the document after it when it is not `node.yaml`.

Marks: `reads`, `binary` (execs the node binary, writes nothing), `store`,
`starts`, `trades`, `pulls`, `ends`, `host` (sudo).

## Contents

- [A new host](#a-new-host)
- [A first launch](#a-first-launch)
- [After a reboot](#after-a-reboot)
- [A new binary](#a-new-binary)
- [A changed document](#a-changed-document)
- [Stopping a node](#stopping-a-node)
- [Rolling back](#rolling-back)
- [Collecting evidence](#collecting-evidence)

## A new host

The host needs Linux under systemd with GRUB or `grubby`, `sudo`, bash 4 or
later, util-linux, curl, logrotate, `just` 1.27 or later and python3 with
PyYAML; for `ship-logs`, apt and gpg and an instance role that may write to
the log group; for a node that reads the market-data relay,
`net.core.rmem_max` of at least 8 MB. `README.md` under "What a host needs"
is the list.

| Step | Command | Mark |
| --- | --- | --- |
| 0 | the operator creates `strategy/<s>/.env` from `.env.example`; `just cores` needs the file, not its values | operator |
| 1 | `just cores <s>`: the `isolate` line is the list | reads |
| 2 | `just host-status` | reads |
| 3 | `just isolate-dry <list>` | reads |
| 4 | `just isolate <list>` | host |
| 5 | `just reboot` | host |
| 6 | `just isolate-check` | reads |
| 7 | `just store-mount` | host |
| 8 | `just ship-logs-dry <group> --host <name> <sources>` | reads |
| 9 | `just ship-logs <group> --host <name> <sources>` | host |

A `shared` document needs only steps 7 to 9. Steps 1 to 3 are the plan; the
core choice and the read-back are `linux-cpu-isolation` and
`os-jitter-diagnosis`. Leave one physical core, every sibling of it,
unisolated: the copier of each node's log runs there, and `preflight`
refuses a host with none. A host that already isolates other cores is
refused: `just isolate-undo`, reboot, then isolate the full set for every
node the host will run. Steps 8 and 9 name every source the host ships, the
list replacing the one before; the log group and the role's right to write
to it are made in `infra-pgd-aws` (its `docs/logging.md`).

## A first launch

The operator has created `strategy/<s>/.env` from `.env.example` and placed
the binary `NODE_BIN` names.

| Step | Command | Mark | Pass looks like |
| --- | --- | --- | --- |
| 1 | `just cores <s>` | reads | every `env` line `set`; `isolated` covers `isolate`; `spare` not empty |
| 2 | `just dry-boot <s>` | binary | exit 0; under `!dedicated`, one placement line per pinned thread |
| 3 | `just store-init <s>`, where the document sets `node.store` | store | the store created, or already initialised; `state file made` or `state file kept` where there is a `quote-wide.json` |
| 4 | `just preflight <s>` | reads | the launch summary, no `refused:` line |
| 5 | `just run <s>` | starts | `<s> runs as the service <s>` |
| 6 | `just service <s>` | reads | active; the summary and `Ready` in the journal; `<s>.log` active |
| 7 | `just check-node <s>` | reads | each pinned thread on its core |
| 8 | `just status <s>` | reads the node | `Ready`, every source up, `dry_run` as intended |
| 9 | `just start <s>` | trades | `Resuming`, then `Running` |

Step 9 is the operator's decision, every time. On a dry-run document it
places nothing at a venue; on a live one, which every host document is, it
places real orders as soon as the node is ready. Rehearse the whole route
first on `strategy-mm-bitget`'s `examples/mock/node.yaml`, which needs
`NODE_BIN` alone.

## After a reboot

| Step | Command | Mark |
| --- | --- | --- |
| 1 | `just isolate-check` | reads |
| 2 | `just store-init <s>`, where the document sets `node.store` | store |
| 3 | `just run <s>` | starts |

The store came back empty, and with it any state file, which `store-init` makes
again from `quote-wide.json`: each symbol's day start starts over, and a week
set over the control server and not written into the file is gone. The node
knows only what the venue states: positions arrive unpriced and any order still
resting is adopted, not recognised. Before `just start`, compare the venue's
open orders and positions with `just control <s> omsdump`, and cancel what rests
from before with `just control <s> drain`. That recipe sends the plain drain,
which reaches the node's own orders and the adopted ones the venue's echo marks
as this node's; the wider `adopted: true` drain has no recipe. So an APEX
document without a `label` gets nothing cancelled by it, and another program's
orders on the account are never reached. The venues differ here: read "After a
refused store" in engine-middleware's `docs/STRATEGY.md`. A planned reboot
starts with the compare of each live node, as in step 0 of
[a new binary](#a-new-binary), since it drops all that a restart drops and what
`mm.state` holds besides: the day's start and low, a raise of its loss limit and
the live windows. Then `just term` for every node; `just reboot` refuses
otherwise.

## A new binary

Building the binary and getting it onto the host is not defined in this
repository. For strategy-market-maker, from a dev machine, it is
[remote-upgrade.md](remote-upgrade.md); for another strategy, ask. Keep each
build at its own path, so the previous one stays for a rollback. A document and
the binary that reads it change together: a binary refuses a key it does not
know and one it requires that is missing.

| Step | Command | Mark |
| --- | --- | --- |
| 0 | compare the live node with the new document, tell the user each difference, wait for their answer: [remote-upgrade.md](remote-upgrade.md#compare-the-live-node-with-the-document) | reads the node |
| 1 | `just stop <s>`, then `just status <s>` until `Ready` | pulls |
| 2 | `just term <s>` | ends |
| 3 | the operator points `NODE_BIN` in `.env` at the new binary, the documents and `quote-wide.json` in place | operator |
| 4 | `just dry-boot <s>` | binary |
| 5 | `just store-migrate-dry <s>`, where the document sets `node.store`: whether the store needs a carry to the new binary | binary |
| 6 | the carry, if step 5 shows one: see the next runbook | store |
| 7 | `just state-reinit <s>`, where the strategy keeps a `quote-wide.json` | store |
| 8 | `just preflight <s>`: the binary's sha256 is the new one | reads |
| 9 | `just run <s>` | starts |
| 10 | `just service <s>`, `just check-node <s>`, `just status <s>` | reads |
| 11 | `just start <s>` | trades |

A binary whose state file differs from the one in the store refuses it, so
`README.md` makes the file again at every binary change; step 7 loses each
symbol's day start and every week set over the control server since, and is
the operator's call. A build that keeps the file's layout opens it as it is
([remote-upgrade.md](remote-upgrade.md#restart) says how to tell), so say so when
putting step 7 to them. Check the venue between steps 2 and 9: nothing is
working the account in that window.

## A changed document

Decide first whether the change reaches the store. Instruments added,
removed, moved or flipped between derivative and spot, accounts added or
removed, an `order_slots` changed, `engine.assets` changed, and a source
added or removed all do. A risk bound, a log level, an alert target or a
strategy parameter do not.

| Step | Command | Mark |
| --- | --- | --- |
| 1 | change the document (an example in the strategy repository first, then brought across; a host document here), commit | repo |
| 2 | compare the live node with the committed document, tell the user each difference, wait for their answer: [remote-upgrade.md](remote-upgrade.md#compare-the-live-node-with-the-document) | reads the node |
| 3 | `just stop <s>`, wait for `Ready`, `just term <s>` | pulls, ends |
| 4 | `just dry-boot <s>` | binary |
| 5 | `just store-migrate-dry <s>`, where the document sets `node.store`: what the carry keeps, creates and drops, and every refusal | binary |
| 6 | only if the store is reached: `just store-migrate <s>` | store |
| 7 | `just preflight <s>`, `just run <s>` | starts |
| 8 | `just service <s>`, `just status <s>` | reads |
| 9 | `just start <s>` | trades |

`store-migrate` carries nothing unless the node's own dry run passes; it
then copies the whole store directory to `run/<s>.store-<UTC stamp>/` and
runs the node's `--migrate-store --apply`, which keeps the old store under
`kept-<stamp>/` in the store directory. A carry that fails part way is
finished by running `just store-migrate` again.

The node refuses a carry, with nothing written, under a node holding the
store; over a slot it cannot vouch for or a record that does not decode;
for an instrument the document drops, or flips between derivative and spot,
while it holds an open order, a position, or any realised, fees or funding
figure; for an account the document drops while it holds an open order or a
position; for an instrument whose place moves while it holds an open order;
for a ring shrunk under an open order or an asset table shortened under a
written slot; over a store missing `store.orders`, `store.positions`,
`store.accounts` or `store.wallets` beside kept files; and for a document
that is a dry run. What it refuses needs `just store-reinit <s>`, which drops
every figure in the store: that is the operator's call, and is followed by
the "After a refused store" steps in engine-middleware's `docs/STRATEGY.md`.
Read "Carrying a store to a changed document" there before proposing a
carry.

## Stopping a node

For the day, or in a hurry. Each step is lighter than the next; stop at the
one that is enough.

| Want | Commands | Mark |
| --- | --- | --- |
| no new orders, now | `just control <s> trip` | pulls |
| the quotes gone and kept gone | `just control <s> trip`, then `just control <s> drain` | pulls |
| not trading, process up | `just stop <s>` | pulls |
| the process gone | `just term <s>` | ends |
| trading again after a trip | `just control <s> clear` | trades |

Then check the venue's own open orders and positions for the account. A
drain is bounded at 10 s and an order on a disconnected path is cancelled
only when the path returns; an exit code of 0 does not mean flat. If `term`
reports the node still stopping after 90 s, read the journal and run it
again: nothing in the repository kills a node, and a kill leaves every
resting order at the venue with nothing managing it.

## Rolling back

A rollback is a launch of the previous binary and the previous document,
in the order `README.md` gives a binary change.

1. Compare the live node with the document going back in, as in step 0 of
   [a new binary](#a-new-binary), then `just stop <s>`, `just term <s>`.
2. The operator points `NODE_BIN` back at the previous build; the document
   is restored with `git revert` of the commit that changed it.
3. `just dry-boot <s>`.
4. Where the document sets `node.store` and the store was carried forward,
   `just store-migrate-dry <s>` with the old document says whether it
   carries back, and `just store-migrate <s>` does it. Each carry leaves a
   copy under `run/<s>.store-<stamp>/` and the node's own under
   `kept-<stamp>/`, but putting either back by hand is not a documented
   path: do not propose it as one.
5. `just state-reinit <s>`, where the strategy keeps a `quote-wide.json`, as
   at every binary change.
6. `just preflight`, `just run`, the reads, then the operator's
   `just start`.

The summary at the head of the run says which binary and document are
running: compare its two sha256 values with the previous run's.

## Collecting evidence

To hand a run to a debugger, copy it off the host first; the copy is what
gets read.

```sh
just service <s>
cp logs/<s>.log logs/<s>.log-* <evidence dir>/
journalctl --unit=<s> --output=cat --no-pager --since '<start>' --until '<end>' > <s>.log
just status <s> > <s>.status.json
```

The first three read the host and write only the copies. `logs/<s>.log` holds
the node's lines since the last rotation and the rotated files hold the week
before; the journal holds what `journald.conf` allows. The fourth is one
control-plane read on a live node, asked for first. Add
`just check-node <s>` when the question is about cores or latency. Record the
launch summary's lines with the copy: the document and binary hashes, the
profile and the mask. `logs-reader` reads the copy; reading it is
`log-analysis`.
