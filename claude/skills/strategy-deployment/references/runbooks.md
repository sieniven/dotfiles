# Runbooks

Ordered steps for the common deployment jobs, each command marked with what
it changes. They are written to be handed to an operator: an agent runs
the lines marked `reads` where it is allowed to, and hands over the rest.
`<s>` is the strategy; add the document after it when it is not `node.yaml`.

Marks: `reads`, `binary` (execs the node binary, opens nothing), `store`,
`starts`, `trades`, `pulls`, `ends`, `host` (asks, sudo).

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
later, util-linux, curl, `just` 1.27 or later and python3 with PyYAML.

| Step | Command | Mark |
| --- | --- | --- |
| 1 | `just cores <s>`: the `isolate` line is the list | reads |
| 2 | `just host-status` | reads |
| 3 | `just isolate-dry <list>` | reads |
| 4 | `just isolate <list>` | host |
| 5 | `just reboot` | host |
| 6 | `just isolate-check` | reads |
| 7 | `just store-mount` | host |

A `shared` document needs only step 7. Steps 1 to 3 are the plan; the core
choice and the read-back are `linux-cpu-isolation` and
`os-jitter-diagnosis`. A host that already isolates other cores is refused:
`just isolate-undo`, reboot, then isolate the full set for every node the
host will run.

## A first launch

The operator has created `strategy/<s>/.env` from `.env.example` and placed
the binary `NODE_BIN` names.

| Step | Command | Mark | Pass looks like |
| --- | --- | --- | --- |
| 1 | `just cores <s>` | reads | every `env` line `set`; `isolated` covers `isolate` |
| 2 | `just dry-boot <s>` | binary | exit 0; under `!dedicated`, one placement line per pinned thread |
| 3 | `just store-init <s>` | store | the store created, or already initialised |
| 4 | `just preflight <s>` | reads | the launch summary, no `refused:` line |
| 5 | `just run <s>` | starts | `<s> runs as the service <s>` |
| 6 | `just service <s>` | reads | active; the summary and `Ready` in the journal |
| 7 | `just check-node <s>` | reads | each pinned thread on its core |
| 8 | `just status <s>` | reads the node | `Ready`, every source up, `dry_run` as intended |
| 9 | `just start <s>` | trades | `Resuming`, then `Running` |

Step 9 is the operator's decision, every time. On a dry-run document it
places nothing at a venue; on a live one it places real orders as soon as
the node is ready. Rehearse the whole route first on
`examples/mock/node.yaml`, which needs `NODE_BIN` alone.

## After a reboot

| Step | Command | Mark |
| --- | --- | --- |
| 1 | `just isolate-check` | reads |
| 2 | `just store-init <s>` | store |
| 3 | `just run <s>` | starts |

The store came back empty, so the node knows only what the venue states:
positions arrive unpriced and any order still resting is adopted, not
recognised. Before `just start`, compare the venue's open orders and
positions with `just control <s> omsdump`, and cancel what rests from before
with `just control <s> drain`. That recipe sends the plain drain, which
reaches the node's own orders and the adopted ones the venue's echo marks as
this node's; the wider `adopted: true` drain has no recipe. So an APEX
document without a `label` gets nothing cancelled by it, and another
program's orders on the account are never reached. The venues differ here:
read "After a refused store" in engine-middleware's `docs/STRATEGY.md`. A
planned reboot starts with `just term` for every node; `just reboot` refuses
otherwise.

## A new binary

Building the binary and getting it onto the host is not defined in the
deployment repository: ask how it is done on this host. Keep each build at
its own path, so the previous one stays for a rollback.

| Step | Command | Mark |
| --- | --- | --- |
| 1 | `just stop <s>`, then `just status <s>` until `Ready` | pulls |
| 2 | `just term <s>` | ends |
| 3 | the operator points `NODE_BIN` in `.env` at the new binary | operator |
| 4 | `just dry-boot <s>` | binary |
| 5 | `just preflight <s>`: the binary's sha256 is the new one | reads |
| 6 | `just run <s>` | starts |
| 7 | `just service <s>`, `just check-node <s>`, `just status <s>` | reads |
| 8 | `just start <s>` | trades |

If step 6 ends with the store refusing the launch (`made for another
document`, or a newer store format), the store needs a carry before the
node can start: see the next runbook. Check the venue between steps 2 and 6:
nothing is working the account in that window.

## A changed document

Decide first whether the change reaches the store. Instruments added,
removed, moved or flipped between derivative and spot, accounts added or
removed, an `order_slots` changed, and a source added or removed all do. A
risk bound, a log level, an alert target or a strategy parameter do not.

| Step | Command | Mark |
| --- | --- | --- |
| 1 | change the document in the strategy repository, bring it across, commit | repo |
| 2 | `just stop <s>`, wait for `Ready`, `just term <s>` | pulls, ends |
| 3 | `just dry-boot <s>` | binary |
| 4 | only if the store is reached: the carry, below | store |
| 5 | `just preflight <s>`, `just run <s>` | starts |
| 6 | `just service <s>`, `just status <s>` | reads |
| 7 | `just start <s>` | trades |

The carry is the node's own `--migrate-store`, and no recipe wraps it. It
runs with the node stopped, from the document's directory, under the
strategy's `.env`:

1. `<node> --config node.yaml --migrate-store` prints what it would carry,
   create and drop, per file and section, and every refusal by name. It
   writes nothing and exits 1 where the carry would be refused.
2. `<node> --config node.yaml --migrate-store --apply` does it: the new
   store is built beside the old, swapped in whole, and the old kept under
   `kept-<stamp>/` in the store directory.

It refuses, with nothing written, an instrument or account the document
drops while it still holds an open order, a position or a realised figure,
and a document that is a dry run. A store it cannot carry is re-initialised
with `--init-store --force`, which drops every figure it held; that is the
operator's call and is followed by the "after a refused store" steps in
engine-middleware's `docs/STRATEGY.md`. Read "Carrying a store to a changed
document" there before proposing a carry.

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

A rollback is a launch of the previous binary and the previous document.

1. `just stop <s>`, `just term <s>`.
2. The operator points `NODE_BIN` back at the previous build; the document
   is restored with `git revert` of the commit that changed it.
3. If the store was carried forward, it is carried back with the old
   document (`--migrate-store` with that document). The carry keeps the old
   store under `kept-<stamp>/`, but putting it back by hand is not a
   documented path: do not propose it as one.
4. `just dry-boot`, `just preflight`, `just run`, the reads, then the
   operator's `just start`.

The summary at the head of the run says which binary and document are
running: compare its two sha256 values with the previous run's.

## Collecting evidence

To hand a run to a debugger, copy it off the host first; the copy is what
gets read.

```sh
just service <s>
journalctl --unit=<s> --output=cat --no-pager --since '<start>' --until '<end>' > <s>.log
just control <s> status > <s>.status.json
```

The first two only read the host. The third is one control-plane read on a
live node: ask for it by name. Add `just check-node <s>` when the question
is about cores or latency. Record the launch summary's lines with the copy:
the document and binary hashes, the profile and the mask. On a host that is
not a dev host, pulling the files is a read; everything else in this file
needs the operator.
