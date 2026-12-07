# Engine signatures

Lines the engine core writes under `pgd::engine::*`, and the first-line
alerts it raises. Stamped at engine-middleware `62003990` (2.2.2); message
text moves between versions, so check a row against the deployed version
with `scripts/log_catalog.py` before leaning on it.

`scripts/node_triage.py` reads the table below: `id`, `target` and `match`
are what it matches on, so keep one row per line and no pipe character
inside a cell. A `match` starting `key:` matches the `alert.key` field.

## Contents

- How alerts appear in the log
- Signature table
- State edges
- Field values
- Healthy sequences
- Silent at info
- Said once

## How alerts appear in the log

Every first-line alert is also a log line under `pgd::alert::alerts`,
carrying `alert.key` and `alert.severity`: a page is logged at ERROR, a
warn at WARN, an info at INFO. So a page that never reached Telegram is
still in stderr. A field whose value is `None` is left off the line:
`the node stopped` has no `source=` when no source caused it.

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| eng-node-stopped | info | pgd::engine::state | the node stopped | edge | cause, source, resumes | A stop was taken and where the node will rest. `resumes=true` ends the drain at `Resuming` and the node restarts itself; `false` ends at `Ready` and waits for an operator | `cause`: operator, shutdown, connectivity_down, connectivity_fatal, rate_unpriced | `node.status` field `last_stop`; the page just before it; `pgd_node_stops_total` | crates/engine/src/state/lifecycle.rs:128 |
| eng-not-ready | info | pgd::engine::state | the node is not ready to start | degraded | reason, exchange, symbol, source | Held at `Resuming`. Logged once per change of what holds it | `reason`: source_down, book_gapped, book_snapshot_open, rate_unpriced, settling | `node.status` field `waiting`; `start_stalled` after the dwell | crates/engine/src/state/lifecycle.rs:350 |
| eng-source-moved | info | pgd::engine::state | connectivity source moved | edge | source, liveness, market_data, order_entry, cause | A source's liveness changed. `liveness` is Up only when every leg is up, Fatal if any leg gave up, else Down. `cause` names the legs not up | venue disconnect, session reset, recovery finishing | the venue's `pgd::connectivity::*` lines just before | crates/engine/src/engine/sources.rs:223 |
| eng-conn-down-page | error | pgd::alert::alerts | key:connectivity_down | fault | alert.key | A leg not labelled optional stayed Down for `engine.stop_after_down_secs` (90 s default) while Running. The node stops and a flatten of that source stands | venue outage longer than the dwell | the Down edge one dwell earlier; whether `resumes` was true; open orders at the stop | crates/engine/src/engine/sources.rs:267 |
| eng-conn-fatal-page | error | pgd::alert::alerts | key:connectivity_fatal | fault | alert.key | A non-optional leg said Fatal: it will not redial. The node stops in any state and rests at `Ready` until an operator's start | login refused, venue gave up, lost statement | the venue lines just before; the venue's page under docs/venues | crates/engine/src/engine/sources.rs:310 |
| eng-opt-down | warn | pgd::alert::alerts | key:connectivity_optional_down | degraded | alert.key | Only legs labelled optional have been down for the dwell. No stop, no flatten | optional feed outage | eng-source-moved | crates/engine/src/engine/sources.rs:257 |
| eng-opt-fatal | error | pgd::alert::alerts | key:connectivity_optional_fatal | degraded | alert.key | Only optional legs gave up. The node keeps running; a stop then a start redials | as for fatal | the venue lines | crates/engine/src/engine/sources.rs:299 |
| eng-opt-absent | warn | pgd::alert::alerts | key:connectivity_optional_absent | degraded | alert.key | The node entered Running with an optional leg not up | optional source not connected at start | eng-source-moved | crates/engine/src/engine/lifecycle.rs:161 |
| eng-start-stalled | error | pgd::alert::alerts | key:start_stalled | fault | alert.key | Held at `Resuming` for the dwell by something no earlier page named. Once per stay | a gapped book never re-snapshotted; a cancel never answered; a Fatal never cleared | eng-not-ready `reason`; `node.status` field `waiting` | crates/engine/src/engine/lifecycle.rs:207 |
| eng-node-resumed | info | pgd::alert::alerts | key:node_resumed | benign | alert.key | A stop the node took itself ended and it reached Running again without an operator | outage over | none | crates/engine/src/engine/lifecycle.rs:191 |
| eng-mark-unpriced | warn | pgd::engine::state | mark gives no price | degraded | asset, mark | The asset's mark instrument gives no price; readers hold the last one. Once per episode; `gives a price again` ends it | mark source down or its book gapped | eng-rate-unpriced after the dwell | crates/engine/src/asset.rs:223 |
| eng-rate-unpriced | error | pgd::alert::alerts | key:rate_unpriced | fault | alert.key | The mark gave no price for the dwell while Running. Stop with cause rate_unpriced; no start until it prices again | mark feed outage | eng-mark-unpriced | crates/engine/src/engine/rates.rs:45 |
| eng-kill-bound | warn | pgd::engine::risk | kill switch tripped on a bound | fault | exchange, symbol, account, net, peak, reason | An instrument's kill switch tripped itself. Places and amends are refused at gate `kill_switch` from here; cancels are never gated. Clears only on `node.clear` or the strategy's reset | a fill past the position cap, net loss at the limit, drawdown at the limit (see `reason`) | `pgd_risk_kill_switch`; the page with key `risk_trip:` | crates/engine/src/risk/mod.rs:243 |
| eng-kill-page | error | pgd::alert::alerts | key:risk_trip | fault | alert.key | The page for eng-kill-bound; the key ends in the exchange and symbol | as above | eng-kill-bound | crates/engine/src/risk/mod.rs:266 |
| eng-kill-account | warn | pgd::engine::risk | kill switch tripped on every instrument the account trades | fault | account, net, peak, tripped, reason | An account budget (loss or drawdown) was reached; every instrument it trades is tripped. Can fire at launch from restored stores | account net loss or drawdown at the limit | `pgd_risk_kill_switch`; page key `account_loss:` | crates/engine/src/state/account.rs:861 |
| eng-position-break | error | pgd::alert::alerts | key:account_drift | fault | alert.key | The venue's position disagreed beyond tolerance on consecutive statements. The account's orders on the instrument are swept and places are refused at gate `position` until the venue's next statement, which becomes the position | a missed or doubled fill, a manual trade on the account | `pgd_account_drift_lots`; eng-break-healed; the venue's fill history | crates/engine/src/engine/account.rs:705 |
| eng-order-break | error | pgd::alert::alerts | key:order_break | fault | alert.key | An order record diverged from the venue's word: the message says buried, repeated_resend or overfill | a connectivity contract breach, a request lost twice, a fill past the order's size | `debug.omsdump` for the cid; the venue lines | crates/engine/src/engine/account.rs:732 |
| eng-break-healed | info | pgd::engine::position | break healed on the venue's statement | benign | exchange, symbol, account, was, lots | A broken account re-aligned; the venue's figure replaced the node's | none | none | crates/engine/src/instrument/derivative.rs:100 |
| eng-aligning | info | pgd::engine::position | aligning the account to the venue's statement | benign | inst, account, theirs, as_of, session | The first statement of a session, or the one after a break, is taken as the position. Until it appears the position gate refuses that account's places | session up, break healed | absence after a source came Up is the finding | crates/engine/src/state/account.rs:203 |
| eng-launch-mismatch | warn | pgd::alert::alerts | key:position_launch_mismatch | degraded | alert.key | The restored position differs from the venue's first statement after launch; the venue's figure is taken | trades while the node was down | the venue's fill history for the gap | crates/engine/src/engine/account.rs:680 |
| eng-balance-drift | warn | pgd::engine::position | balance drift: the venue's figure is the balance now | degraded | account, wallet, asset, ours, theirs, residual | Money moved that no fill of this node explains; the venue's balance is adopted. No sweep, no gate | a transfer, funding or a fee not booked, a missed fill | `pgd_wallet_residual_units`; alert key `wallet_drift:` | crates/engine/src/account/wallet/judge.rs:275 |
| eng-in-doubt | info | pgd::engine::oms | requests in flight on a session that ended | degraded | source, inst, doubtful | Order entry dropped with requests unanswered; they wait for the venue's recovery to decide them | session drop | eng-lost after the source is Up | crates/engine/src/state/sources.rs:156 |
| eng-lost | warn | pgd::engine::oms | recovery said nothing of a request in flight | degraded | cid, request, resent | Recovery did not restate a cancel or amend. `resent=true`: sent again. `resent=false`: lost twice, dropped, and the account breaks | the venue dropped the request across a reconnect | eng-two-breaks; `debug.omsdump` for the cid | crates/engine/src/execution/order/mod.rs:909 |
| eng-two-breaks | warn | pgd::engine::oms | requests lost across two session breaks | fault | source, inst, dropped | Requests lost twice were dropped and the account is broken; `order_break` pages | a flapping session | eng-order-break; `orders.get` | crates/engine/src/state/account.rs:1106 |
| eng-overdue | warn | pgd::engine::oms | waited on the venue past the bound | degraded | cid, request, waited_ms | A place or amend passed the instrument's `order_request_timeout_ms`. Told once, not resent. The bound is unset by default, and then this line never fires | venue not answering | `debug.omsdump` field `inflight` | crates/engine/src/execution/order/mod.rs:1018 |
| eng-cancel-unconfirmed | error | pgd::alert::alerts | key:cancel_unconfirmed | fault | alert.key | Cancels still unconfirmed after the retries (about 1.5 s by default) on a connected path. Pages again every minute while any remain; resending continues | venue ignoring cancels, a wrong venue id | `debug.omsdump` intents `cancel_wanted`; the venue lines | crates/engine/src/engine/account.rs:328 |
| eng-not-listed | warn | pgd::engine::oms | the venue did not list an open order | degraded | source, inst, account, cid, venue_id | A complete open-orders answer omitted an open record; it is closed as cancelled | the order ended during an outage or restart | the venue's order history for that id | crates/engine/src/engine/account.rs:541 |
| eng-openorders-refused | warn | pgd::engine::oms | the venue refused the open-orders question | degraded | source, account, open | Nothing was reconciled; stale open records may remain | a venue query error | the venue lines | crates/engine/src/engine/account.rs:487 |
| eng-buried | warn | pgd::engine::oms | a finished record restated as working | fault | cid, venue_id, state | The source restated a finished order as working: out of contract | a connectivity bug | eng-order-break; the venue module | crates/engine/src/execution/order/mod.rs:825 |
| eng-adopted | info | pgd::engine::oms | adopted an order this node never placed | degraded | cid, venue_id, side, px, qty | A working order the venue stated under ids the node does not know is carried as exposure | a restart with no store, another program on the account | `pgd_orders_adopted_total`; who else trades the account | crates/engine/src/execution/order/mod.rs:545 |
| eng-egress-full | warn | pgd::engine::oms | the egress ring is full | fault | none | The source is not draining sends; every send fails until it does. Once per episode | the connectivity duty stalled or died | `pgd_ring_depth`; the duty's last line | crates/engine/src/execution/mod.rs:351 |
| eng-book-gapped | warn | pgd::engine::book | book gapped | degraded | reason, since, gaps | An L2 book is not trusted until a snapshot closes. Logged on the edge into the gap only; recovery is debug only | `reason`: SourceDown, GapSuspect, BadRecord, PersistentCross, Recentered | `debug.bookdump` field `recovery`; `pgd_book_gaps_total` | crates/engine/src/book/l2.rs:596 |
| eng-update-torn | warn | pgd::engine::book | interrupted by another instrument's record | degraded | source, open, next, staged | A source broke update framing; the open update is discarded and that book gaps | a connectivity framing bug | the venue module | crates/engine/src/engine/lane.rs:112 |
| eng-drain-timeout | warn | pgd::engine::state | drain timed out with orders still open | fault | open_orders | Orders the sweep could reach were still open after 10 s. The drain ends anyway and they may rest at the venue | the venue slow or silent on cancels or on the places themselves | `debug.omsdump`; the venue's own order list | crates/engine/src/state/lifecycle.rs:548 |
| eng-drain-unreachable | warn | pgd::engine::state | cancelled once it is back; the drain ends | degraded | open_orders | Only orders on a down path remain; their cancels go out when the path returns | a stop during an outage | the source's return, then the open orders | crates/engine/src/state/lifecycle.rs:532 |
| eng-sweep-waiting | warn | pgd::engine::state | cancel_all: orders on a disconnected path | degraded | reached, waiting | A sweep reached orders it cannot cancel yet | outage | as above | crates/engine/src/state/orders.rs:50 |
| eng-clock-step | warn | pgd::engine::state | ran ahead of the node clock | degraded | jump_ms | The node clock stepped forward to the host's | host sleep, a paused VM | `pgd_clock_offset_seconds` | crates/engine/src/engine/mod.rs:396 |
| eng-lanes-left | warn | pgd::engine::state | account lanes still held statements at exit | degraded | left | Statements were still queued after the final passes at exit | a busy account lane at shutdown | next boot's alignment lines | crates/engine/src/engine/account.rs:71 |
| eng-store-lost | error | pgd::engine::store | slot lost | fault | slot or account or exchange, symbol | A store slot could not be read at boot. Any store fault refuses the launch (exit 1), store left as found | a torn or corrupt store file | `pgd-store`; ARCHITECTURE "The order store" | crates/engine/src/execution/order/store.rs:120 |
| eng-store-refused | error | pgd::engine::store | frame refused | fault | slot or account, err | A stored frame failed its checks at boot; launch refused | corruption, a version the build does not read | as above | crates/engine/src/execution/order/store.rs:130 |
| eng-store-foreign | error | pgd::engine::store | frame does not belong to this slot | fault | slot, cid or named | A frame names another slot's owner; launch refused | instruments or accounts reordered in the document | diff the document against the last one that ran | crates/engine/src/execution/order/store.rs:136 |
| eng-metrics-absent | warn | pgd::engine::metrics | did not resolve | degraded | failed or series | Series could not be created; they are absent from the exporter, so rules on them cannot fire | `node.metrics.capacity` too small | raise the capacity; do not read a missing series as zero | crates/engine/src/engine/mod.rs:255 |

## State edges

`pgd::engine::state` writes one info line per node edge, message
`<From> -> <To>` with `open_orders`. There is no `Ready -> Running`.

| Edge | When |
| --- | --- |
| `Ready -> Resuming` | a start: operator's `node.start`, or `--start` |
| `Resuming -> Running` | every source, book and mark is ready |
| `Running -> Stopping` | any stop; the next line says why |
| `Stopping -> Ready` | the drain ended after a stop that does not resume |
| `Stopping -> Resuming` | the drain ended after a stop that resumes |
| `Resuming -> Ready` | a stop taken while waiting to start |

`open_orders` on `Stopping -> Ready` above zero means the node rests with
orders it could not confirm cancelled.

## Field values

- `cause` on `the node stopped`: `operator`, `shutdown`,
  `connectivity_down`, `connectivity_fatal`, `rate_unpriced`.
- `reason` on `book gapped`: `SourceDown`, `GapSuspect`, `BadRecord`,
  `PersistentCross`, `Recentered`.
- `reason` on `the node is not ready to start`: `source_down`,
  `book_gapped`, `book_snapshot_open`, `rate_unpriced`, `settling`.
- `liveness` and each leg: `Up`, `Down`, `Fatal`; `cause`: `none`,
  `market_data`, `order_entry`, `both`.

## Healthy sequences

Observed on a 2.2.2 node against the venue double, at info.

**Start.** `connectivity source moved` with `liveness=Up` (preceded by a
`Down` reading when the first cycle caught the source before it was up),
`aligning the account to the venue's statement`, then on the start
`Ready -> Resuming` and `Resuming -> Running`. With a source still coming
up, `the node is not ready to start` sits between the two edges.

**Operator stop or signal.** `Running -> Stopping`, `the node stopped`
with `cause=operator` or `shutdown` and `resumes=false`, `cancel_all:
sweeping every open order in scope`, then `Stopping -> Ready` with
`open_orders=0` within the 10 s drain bound.

**Outage past the dwell.** `book gapped` with `reason=SourceDown`,
`connectivity source moved` with `liveness=Down`; one dwell later the
`connectivity_down` page, `Running -> Stopping`, `the node stopped` with
`cause=connectivity_down`, `cancel_all: orders on a disconnected path`,
`cancelled once it is back; the drain ends`, then `Stopping -> Resuming`
(or `Stopping -> Ready` where `engine.resume_after_down` is false). On the
venue's return: `connectivity source moved` with `liveness=Up`, and where
the node resumes itself `Resuming -> Running` and the `node_resumed` alert.

## Silent at info

Each of these is wrong or important and writes no line at `info`.

| Condition | Evidence that shows it |
| --- | --- |
| the venue rejects every place | `orders.list` rows in state `Rejected`, `debug.omsdump` field `reject`, `pgd_order_rejects_total`; at `pgd::engine::oms=debug`, `order event applied` with `kind=Reject` |
| an operator, the strategy or the document tripped the kill switch | `pgd_risk_kill_switch` at 1, `pgd_risk_gate_decisions_total` with gate `kill_switch`; at `pgd::engine::risk=debug`, `order refused` |
| an account never aligned, so the position gate refuses places | no eng-aligning line after the source came Up; gate `position` in the same counter |
| a position disagreement pending confirmation | `pgd_account_drift_lots` not zero; at `pgd::engine::position=debug`, `statement judged against the position as it stood` |
| a book still gapped after its one warning | `debug.bookdump` field `recovery`; `node.status` field `waiting` |
| a place the venue never answers, with no request bound set | `debug.omsdump`: an old record in `PendingNew` with `life` `Unknown` |
| order events the engine could not route | `pgd_order_events_dropped_total`; at debug, `no record answers this event` |
| the pre-trade chain refuses the strategy's orders | `pgd_risk_gate_decisions_total` by gate; the strategy's own log |

## Said once

No later line repeats these while the condition holds, so their absence
later says nothing: eng-egress-full (per episode), eng-not-ready (per
change), eng-mark-unpriced (per episode), eng-kill-bound and
eng-kill-account (per trip), eng-conn-down-page (per verdict),
eng-start-stalled (per stay), eng-book-gapped (on the edge only). Also
once per process, account or lane: `book overflow outgrew its capacity`,
`a position stated on a lane that does not execute the instrument`, `a
position stated for a spot pair`, `a fee or a dollar rate stated off a
trade report`, `an adopted order's stated wallet is refused`, `a dry run
drops a working order`, and the funding lines that say so.
