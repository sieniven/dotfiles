# Symptom playbooks

From a symptom to the evidence that settles it. Each step is read-only;
a step that needs a call on a live node says so, and that call is asked
for by name first. Signature ids refer to the `signatures-*.md` files
beside this one.

## Contents

- Stopped
- Not starting
- Not quoting
- Rejects
- Drift
- Died
- Boot
- Latency
- Exposure

## Stopped

The node left `Running` without an operator asking.

1. Find `Running -> Stopping` and the `the node stopped` line after it.
   Read `cause`, `source` and `resumes`.
2. By cause:
   - `connectivity_down`: a source stayed down for the dwell. Find its
     `connectivity source moved` to `Down`, one dwell before the page, and
     the venue module's lines just before that edge: they say who dropped
     whom (the venue closed, a heartbeat lapsed, a login was deferred).
     `cause=` on the edge names the leg. A dwell shorter than the venue's
     own recovery time makes ordinary reconnects into stops
     (apex-dwell-short, written only for a dwell the document sets; the
     90 s default is under APEX's 120 s worst case too, silently).
   - `connectivity_fatal`: a leg gave up. The venue module's ERROR before
     it is the reason: a refused login, a lost statement, a recovery
     question given up, master data that disagrees with the document.
   - `rate_unpriced`: an asset's mark gave no price for the dwell. Find
     eng-mark-unpriced and what happened to the mark instrument's source
     or book.
   - `shutdown`: a signal (node-sig-shutdown before it) or the tick
     limit. Then who sent the signal is outside the node: the supervisor,
     a deploy, an out-of-memory policy.
   - `operator`: someone called `node.stop`. Not a fault; say so.
3. Where does it rest? `Stopping -> Resuming` restarts itself when the
   condition clears; `Stopping -> Ready` waits for an operator. With
   `resumes=false` after `connectivity_down`, a node that never came back
   is waiting for `node.start`, by design.
4. What was left open: `open_orders` on the `Stopping ->` edge;
   eng-drain-unreachable means cancels wait for the path to return. See
   Exposure.
5. Was the same thing seen by other nodes on that venue at that time? One
   node alone points at the node or its host; all of them at the venue or
   the network.

## Not starting

A start was asked and the node sits at `Resuming`.

1. `the node is not ready to start` gives the `reason` at each change; the
   last one is what holds it now. `node.status` field `waiting` says the
   same without the log (ask first).
2. By reason:
   - `source_down`: the named source is not `Up`. Follow that venue's
     session lines: is it dialling, refused, waiting on a recovery
     question? A `Fatal` leg needs an operator's start to redial.
   - `book_gapped` or `book_snapshot_open`: an L2 book has no closed
     snapshot. The feed is connected but the instrument is not served:
     cs-md-unservable, cs-md-sub-refused, apex-book-unheard,
     dbn-no-tick, okx-no-frame. `debug.bookdump` shows `recovery` per
     book (it runs on the engine thread: ask first and say so).
   - `rate_unpriced`: the mark instrument has no price yet.
   - `settling`: the node is still cleaning up after its own stop: a
     flatten standing, a recovery not yet read, a cancel wanted and
     unanswered. `debug.omsdump` shows which orders carry `cancel_wanted`.
3. After one dwell at `Resuming` with nothing already paged, the node
   pages `start_stalled`. Its absence does not mean the node started.
4. No `Ready -> Resuming` at all: nobody started it. `node is Ready and
   waits` is the last word; that is an operator's step, not a fault.

## Not quoting

The node is `Running` and has no orders, or fewer than expected. The log
at info usually says nothing.

1. Confirm the state: the last edge is `Resuming -> Running` and no stop
   follows. If not, this is Stopped or Not starting.
2. Is it a dry run? `node.status` field `dry_run`; cs-ord-dry-run.
3. Is the kill switch on? `pgd_risk_kill_switch`. A self-trip logged
   eng-kill-bound or eng-kill-account and paged; an operator's or the
   strategy's trip logged nothing. It stays on until cleared.
4. Is a gate refusing? `pgd_risk_gate_decisions_total` by gate:
   - `position`: the account is not aligned. Look for eng-aligning after
     the source came up, and for a standing break (eng-position-break).
   - `kill_switch`: step 3.
   - price band or notional: the strategy's prices against the document's
     `risk` block.
5. Is a path or feed down under a running node? `pgd_orders_refused_total`
   by reason: `SessionDown` is the instrument's order path, `FeedDown` its
   own feed not labelled optional (okx-feed-down, cs-md-drop and the
   other feed-drop rows say when). Both are refused before the risk chain
   and write nothing at info.
6. Is the venue refusing? `pgd_order_rejects_total` and
   `pgd_venue_refusals_total` by reason; see Rejects. A login that does
   not list a place's kind or time in force (cs-oe-no-caps), or the wallet
   it draws on (cs-oe-wallet-unlisted), refuses those places before the
   wire.
7. Are places held after failed cancels? eng-cancel-hold refuses places
   and amends for its `hold_ms` while cancels still go.
8. Is the book usable? A gapped book (eng-book-gapped with no recovery
   since) leaves the strategy without a top. An instrument shut by the
   venue (apex-instrument-shut, cs-meta-closed) refuses places.
9. Is the strategy deciding not to quote? Its own lines under the
   `strategy` target and its own status call, per the strategy's own
   documentation. The middleware cannot say why a strategy is silent.
10. Still nothing: `debug.omsdump` for the instrument (ask first) shows
    whether orders exist in a state other than open: `PendingNew` with no
    answer, `Rejected`, cancelled as fast as placed.

## Rejects

1. Who refused, in order of distance from the strategy:
   - the engine before the chain, on a path or feed that is down: silent
     at info; `pgd_orders_refused_total` by reason
   - the engine's pre-trade chain: silent at info;
     `pgd_risk_gate_decisions_total` by gate
   - the venue module before the wire: apex-order-refused-local with
     `why`; for CryptoStruct `pgd_venue_refusals_total` by reason, trace
     lines only
   - the adapter or the exchange: cs-ord-refused with `origin`, `code`
     and `message`; apex-venue-refused-order with `error` and `text`
2. Read the reason text. Margin, price limits, a closed market, a rate
   limit and a duplicate id are different problems with different owners.
3. A duplicate id (`code=ORDER_ID_DUPLICATE`, apex-id-series-refused)
   means two programs share an id series: two nodes with one instance
   name, or a lost store or flow directory. Stop looking at the strategy.
4. A rate limit: the venue's hold (cs-ord-hold) or the node's own send
   window. Compare the strategy's request rate with the document's
   limits.
5. Count before judging: a few rejects on a fast market are normal; a
   sustained rate on `pgd_order_rejects_total` is the finding.

## Drift

A page or warning that the node and the venue disagree.

1. Which kind: a position break (eng-position-break, key
   `account_drift`), a balance drift (eng-balance-drift), an order
   divergence (eng-order-break), or a launch mismatch
   (eng-launch-mismatch).
2. The venue's figure has already replaced the node's. The question is
   where the difference came from, and whether it recurs.
3. Position break: list the node's fills for the account and instrument
   over the window (`pgd::engine::position` at debug where it was on)
   against the venue's fill history.
   A fill the venue has and the node does not: a lost statement, or
   another program trading the account. A fill the node booked twice: a
   replay after reconnect. A fill of another kind, a liquidation or an
   unwind, moves the venue's figure alone (cs-fill-not-booked). `ours`,
   `theirs` and their difference on the page are the size to explain.
4. Were statements skipped? `pgd_account_statements_skipped_total` rising
   means the drift check was blind for a while.
5. Did it follow a reconnect? Find the session drop and recovery before
   it: eng-in-doubt, eng-lost and eng-not-listed say what recovery
   decided; `pgd_orders_adopted_total` says what it adopted (eng-adopted
   is written at debug only).
6. Balance drift with no position break: money moved by no fill: a
   transfer, funding, a fee. Usually not the node.
7. An order divergence names `buried`, `repeated_resend` or `overfill`:
   the first is a connectivity contract breach to take to the venue
   module with the order's `debug.omsdump` row.

## Died

The process is gone, or a new run started.

1. `node_triage.py` says how each run ended. Take the run before the
   restart.
2. By ending:
   - an exit-1 line: Boot, or `engine failed` (node-engine-failed). Its
     `error=` says which: `engine thread terminated abnormally` after a
     panic, or `the strategy's on_init failed`, the strategy refusing to
     run before any start, with nothing sent.
   - a `panic` line: read `panic=` and `location=`. A location in the
     strategy's crate is the strategy's bug; in a `pgd-*` crate, the
     middleware's. What followed says which thread: node-engine-failed
     (the engine: no cancel went out) or node-duty-unasked (a venue
     thread: the node drained and exited 0).
   - a fault line (`pid N fault: SIGSEGV at 0x...`): below Rust. With the
     APEX feature, the vendor library first; the last APEX lines before it
     say what it was doing. Otherwise the `unsafe` floor in `pgd-runtime`.
     A core dump, where the host keeps one, is the next evidence.
   - nothing: killed. Ask for the supervisor's exit status and the kernel
     log (out-of-memory kill), and whether a deploy or a person stopped
     it with `SIGKILL` after the stop timeout. A drain takes up to 10 s
     and the exporter's linger up to 15 s more: a supervisor timeout
     shorter than that kills clean stops.
   - `engine stopped cleanly`: it was asked to stop. Find who asked.
3. Three or more runs close together: a supervisor is restarting a node
   that keeps failing. Read each ending; they are often the same line.
4. What did the next boot restore? node-store-orders `open` and
   `discarded`, then eng-not-listed, eng-launch-mismatch and
   `pgd_orders_adopted_total` (eng-adopted at debug) tell what the venue
   held that the node did not expect.
5. For every ending but a clean one, go to Exposure.

## Boot

The process exits before `node is Ready`.

1. The one ERROR under `pgd::node::boot` carries the cause chain in
   `error=`. Read all of it; the last clause is the root.
2. By message:
   - `config load failed`: the key and file are in the chain. Unknown
     fields are refused by design.
   - `connectivity could not be resolved` or `built`: the venue block.
     For APEX, a library that will not load or an ABI that does not match
     the build.
   - `build failed`: what the strategy requires against what the
     document wires; the core map against the host.
   - `launch failed`: a store file missing or mid-carry (the chain says
     `--init-store` or `--migrate-store`), a port taken, a thread that
     could not be pinned.
   - `launch refused`: no control block and no `--start`.
   - store ERRORs under `pgd::engine::store` before it (eng-store-lost,
     eng-store-refused, eng-store-foreign): the store does not match the
     document. `does not belong to this slot` after a document edit means
     instruments or accounts were reordered.
3. Reproduce with `--dry-boot` on the same document and binary on a
   machine that is not trading: it wires everything, opens nothing, and
   gives the same refusal for document and build faults. Store and port
   faults do not reproduce that way.
4. Exit code 2 with a usage message is the command line, not the node.

## Latency

A latency rule fired or quotes are late. The log has no line for this.

1. Which leg: receive (ring wait), callback (the strategy's handler),
   send (egress to wire), venue round trip, or socket wait (kernel to
   read). The leg that grew names the owner.
2. Callback latency: the strategy's own work; then the thread's core and
   what else runs on it (`low-latency-threading`, then
   `os-jitter-diagnosis`) if the code did not change.
3. Receive or send with a deep ring (`pgd_ring_depth`): the consumer is
   slow: the engine behind a feed, or a duty behind the engine.
   eng-egress-full is the extreme.
4. Round trip alone: the venue or the network.
5. Socket wait: the reading thread is not turning fast enough: placement
   and idle strategy, `low-latency-threading`.
6. Any number from a shared or virtual host is that host's number.

## Exposure

What the node may have left at the venue. Answer this before the cause
whenever a run ended badly.

1. The last `Stopping ->` edge's `open_orders`. Zero after a completed
   drain is the only clean answer the log can give.
2. Above zero, or eng-drain-timeout, or eng-drain-unreachable: orders may
   rest. The node cancels what it can when the path returns only if it is
   still running.
3. A death with no drain (panic on the engine thread, fault, kill): every
   order open at that moment is still at the venue unless the venue's
   cancel-on-disconnect took it. That is a per-venue backstop with gaps:
   see the venue's page under `docs/venues/`.
4. The position: the last eng-aligning or fill lines, and `positions.list`
   if the node is up. After a death, only the venue knows.
5. The answer that settles it is the venue's own open-orders and position
   statement for the account. Ask the operator for it; do not infer it.
