---
name: engine-middleware-debugging
description: >-
  Debugging a running or crashed engine-middleware node (the pgd-* Rust
  trading middleware) from its evidence. The node model a debugger needs (four
  states, the dwell, the drain, what each kind of death leaves behind), the
  evidence sources and what each costs a live node (stderr log by target,
  first-line alerts, metrics and fleet rules, control-plane reads tiered by
  whether they touch the engine thread, the store), log-signature tables for
  the engine, the node process, CryptoStruct, APEX and Databento with what
  each line means and what to check next, what is silent at info level, and
  symptom playbooks. Ships node_triage.py, which splits a log into runs and
  ranks matched signatures and derived findings, and log_catalog.py, which
  lists every log and alert call site of a checkout. Use when a node stopped,
  will not start, is not quoting, rejects, drifts, pages, crashes or vanishes,
  when reading any log whose targets start with pgd, or when a strategy on the
  middleware misbehaves and the fault may be below it.
---

# Debugging an engine-middleware node

What a node's evidence says and how to get from a symptom to a cause.
The method is `debugging`; reading a big log is `log-analysis`; what must
happen first on a node that is trading is `live-trading-debugging`. The
venues themselves are `quant-trading-crypto-struct`, `quant-trading-apex`
and `quant-trading-tt`; thread and core problems are `os-jitter-diagnosis`.
The source of truth is the checkout: `docs/ARCHITECTURE.md` and
`docs/venues/` in `engine-middleware`.

## Rules that come first

1. **Read-only.** Nothing here changes a node. `node.start`, `node.stop`,
   `node.trip`, `node.clear`, `orders.drain` and any `strategy.*` call
   change trading state: never call them. A restart, a level change and a
   store write are the operator's.
2. **A control-plane read on a live node is one action, asked for by
   name.** `debug.bookdump` runs on the engine thread; the others do not
   (see Evidence). Say which call, on which node, and why.
3. **Triage before reading.** Run `node_triage.py` on the log first; open
   raw lines only around what it points at.
4. **Check the version.** The first line of a run carries the build
   (`middleware="2.2.2-6200399018b8"`). The tables here are stamped at one
   commit and message text moves. When the node's commit differs, check
   any row you lean on against that commit with `log_catalog.py`.
5. **Absence is not evidence at info.** Venue rejects, an operator's or
   strategy's kill-switch trip, risk-gate refusals and book recovery write
   nothing at `info`. The metric or the control-plane read is the evidence.
   A missing line counts only where the node writes it at the level the
   log ran at; cite its call site.
6. **Exit code 0 is not flat.** A clean exit can follow a drain that timed
   out or a duty thread that died. Read `open_orders` on the last edge.

## The tools

Beside this file, standard library only, read-only. Run them; do not read
them.

```sh
T=~/.claude/skills/engine-middleware-debugging/scripts
python3 $T/node_triage.py triage node.log          # always first
python3 $T/node_triage.py triage node.log --run 3 --all
python3 $T/node_triage.py signatures --id eng-drain-timeout
python3 $T/node_triage.py signatures --grep 'kill switch'
python3 $T/node_triage.py check --repo ~/dev/engine/engine-middleware
python3 $T/log_catalog.py ~/dev/engine/engine-middleware --grep 'drain timed out'
python3 $T/log_catalog.py <checkout> --target engine::oms --level warn,error
```

`triage` splits the log into runs at each `starting engine`, and for each
prints: the build, the state timeline (edges, stops with their cause,
source moves, alerts, the exit), every signature that matched with its
meaning and next check (faults first), findings no single line states
(died with no exit sequence, rests with open orders, a source still down,
flapping, held at `Resuming`, a restart loop, a mock-venue run), the warn
and error lines no signature covers, and a version warning. A finding is
a matched line, not a diagnosis.

`log_catalog.py` lists every log, alert and exit call site in a checkout:
level, target, message template, fields, `path:line`. It is how a line the
tables do not cover is looked up, and how a table row is checked against
another version: check out the node's commit (`git worktree add`) and run
it there.

## The node in one page

- **One engine thread** owns all trading state and runs the strategy's
  callbacks. Each venue has a **connectivity duty** thread. Control
  server, metrics exporter and alert sink are sidecars on their own
  runtime: a wedged engine still answers `/health`.
- **Four states.** `Ready` (built, not trading), `Resuming` (asked to
  start, waiting for sources, books and marks), `Running`, `Stopping`
  (draining: cancelling what it has open). Every edge is one info line
  under `pgd::engine::state`.
- **A stop is recorded with a cause**: `operator`, `shutdown`,
  `connectivity_down`, `connectivity_fatal`, `rate_unpriced`. Only
  `connectivity_down` and `rate_unpriced`, and only where
  `engine.resume_after_down` is on, end the drain at `Resuming` and
  restart by themselves (`resumes=true` on the line). Every other stop
  rests at `Ready` until an operator's start.
- **The dwell.** A source `Down` does not stop the node at once. After
  `engine.stop_after_down_secs` (90 s default) it pages `connectivity_down`
  and stops. `Fatal` (the venue will not redial) stops at once and pages
  `connectivity_fatal`.
- **The drain** cancels every order the node can reach, bounded at 10 s.
  Orders on a path that is down are cancelled when the path returns.
- **The venue wins.** On a position or balance disagreement the venue's
  statement becomes the node's figure; the node pages, sweeps and holds
  places until the next statement.
- **The kill switch** refuses places and amends, never cancels. It trips
  itself on a risk bound (logged, paged) or is tripped by an operator or
  the strategy (silent at info).
- **A panic on the engine thread runs no stop**: no cancel, no `on_stop`,
  orders left at the venue. A fatal signal and a kill are the same, with
  less in the log.

## Evidence, cheapest first

| Source | Where | Cost to a live node |
| --- | --- | --- |
| stderr log | wherever the deployment collects it: the journal under the strategy's name for a `strategy-deployment` service; `logs/<document>-<UTC start>.log` under a strategy repo's `just run` | none: read a copy |
| first-line alerts | the alert channel; and every alert is a line under `pgd::alert::alerts` | none |
| metrics and fleet rules | Prometheus, the generated node and fleet dashboards | none |
| control plane, off the engine thread | `GET /health`, `node.state`, `node.status`, `orders.*` reads, `positions.*`, `debug.omsdump` | one request each; ask first |
| control plane, on the engine thread | `debug.bookdump` | bounded engine time, one in flight; ask first and say so |
| the store | `pgd-store dump` or `verify` on a stopped node's files | refused while a node holds the file |
| the venue's own statement | the venue's order and fill history | outside the node; the final word |

How to read each, the log filter, the tiers in full and `pgd-store` are in
[references/evidence.md](references/evidence.md).

## Triage order

1. **What ran, and which run.** Build, document, host, the run that
   contains the time asked about, mock venue or real.
2. **How did the run end**, or is it still up: clean, an exit-1 line, a
   panic, a fault line, or nothing.
3. **The state timeline** around the symptom: which edge, which stop
   cause, which source moved first.
4. **The first fault or degraded signature before the symptom**, then its
   `next check`.
5. **What info cannot show**: for "not quoting" and "rejecting", go to
   the metrics and control-plane reads, not to more log.
6. **Attribute**: strategy, engine, venue module, the venue, the host, or
   the document. Name the evidence that would move it elsewhere.

## Signatures

One file per area; each holds the table `node_triage.py` matches from,
the healthy sequences, what is silent at info, and the lines written once.

| Area | File | Id prefix |
| --- | --- | --- |
| engine core: state, orders, risk, positions, books, the store, engine alerts | [references/signatures-engine.md](references/signatures-engine.md) | `eng-` |
| process shell: boot, exit, signals, sidecars, recorder and monitor heads, process deaths, exit codes, alert-rule map | [references/signatures-node.md](references/signatures-node.md) | `node-` |
| CryptoStruct: feed, account sessions, orders, poll, master data | [references/signatures-cryptostruct.md](references/signatures-cryptostruct.md) | `cs-` |
| APEX, Databento, the venue double | [references/signatures-apex.md](references/signatures-apex.md) | `apex-`, `dbn-`, `mock-` |

Read the file for the area the triage points at, not all four. A row's
class is `fault` (trading state is or may be wrong, or the node stops),
`degraded` (working, impaired), `benign` or `edge` (a state marker).

## Symptoms

| Symptom | First look | Playbook |
| --- | --- | --- |
| stopped by itself | the stop's `cause`, the page before it | stopped |
| will not start, sits at `Resuming` | `the node is not ready to start` and its `reason`; `node.status` field `waiting` | not starting |
| running but not quoting | no log line: kill switch, position gate, rejects, the strategy | not quoting |
| orders rejected | venue refusal lines; `pgd_order_rejects_total` by reason | rejects |
| position or balance page | `account_drift`, `balance drift`, alignment lines | drift |
| exited, restarted, or vanished | how the previous run ended | died |
| boot fails | the one ERROR under `pgd::node::boot` with `error=` | boot |
| slow | the latency legs, callback latency; no log line | latency |
| orders left at the venue | `open_orders` on the last edge, `drain timed out`, a death | exposure |

Each playbook, step by step with the evidence that settles each branch,
is in [references/playbooks.md](references/playbooks.md).

## Report

- **Line 1**: mock or live; one verdict (ROOT CAUSE FOUND, LIKELY CAUSE,
  UNDETERMINED or NO FAULT FOUND); the attribution (strategy, engine,
  venue module, venue, host, document, or none). The verdict answers the
  symptom; degraded findings are listed and do not set it.
- **Exposure**, next: open orders and position as last known, and whether
  the node confirmed them; what to check at the venue. On a mock run the
  venue is the double, and the check is still owed.
- **Node**: binary, version and commit, instance, run.
- **Timeline**: `file:line`, time, the quoted line or the signature id.
- **Evidence**: each claim labelled as in `debugging`; the signature ids
  matched; what was silent and how it was established instead.
- **Ruled out**, with what refuted each.
- **Needs**: the read-only evidence still missing, as exact commands or
  calls for a person to run.
- **Version**: whether the tables matched the node's commit.

## Gotchas

1. Reading the tables against a node on another version without checking.
2. Treating `engine stopped cleanly` as "nothing is open".
3. Looking in the log for a reject, a trip or a gate refusal at info.
4. `account=` read as one number: session lines print the venue's id,
   order lines the engine's index.
5. The page time taken as the event time: the dwell or the rule's `for`
   came first.
6. A line written once read as the condition having cleared.
7. A source named `Mock`, an instrument on exchange `mock`, or any line
   under `pgd::connectivity::mock`: the run is a rehearsal against the
   venue double.
8. `connectivity_down` blamed on the node: the venue's own lines just
   before the `Down` edge say who dropped whom.
9. A `debug.bookdump` on a wide sparse book while the node trades: it is
   bounded, not free.
10. Colour codes in the log defeating a plain `grep` on a field.
