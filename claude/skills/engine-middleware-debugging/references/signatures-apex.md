# APEX, Databento and mock signatures

Lines under `pgd::connectivity::apex`, `pgd::connectivity::databento` and
`pgd::connectivity::mock`. What the venue itself does is
`quant-trading-apex` and `docs/venues/APEX.md`; this file is what the log
says about it.

Same table rules as `signatures-engine.md`: one row per line, no pipe
character inside a cell.

## Contents

- Reading APEX lines
- Signature table
- Healthy sequences
- Silent at info
- Said once

## Reading APEX lines

- Every APEX line carries `source=Apex`. Most carry no session field: the
  wording tells the trader session ("the link", "the login", "order-entry")
  from the feed ("market-data", "feed").
- Where a leg is named, the spelling differs: `session=order entry` or
  `market data` on the bound lines, `leg=order-entry` or `market-data` on
  the certify line.
- `reason` on a link drop is the vendor's code and text, unquoted with
  spaces: `reason=0x2001 Heartbeat Answer Timeout`. `0x1001` and `0x1002`
  are read and write failures, `0x2001` a heartbeat timeout, `0x2002` a
  heartbeat send failure, `0x2003` a bad message.
- The `Up` edge is debug only in the APEX module. At info its witness is
  the engine's `connectivity source moved` with `source=Apex`.
- `pgd-apex-sys` and the C++ shim write nothing. A crash inside the vendor
  library leaves no APEX line: the last APEX line is whatever ran last, and
  the fault-evidence line follows (see `signatures-node.md`).

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| apex-oe-link-dropped | warn | pgd::connectivity::apex | the venue dropped the link | degraded | reason, heard_ago_ms, last_stamp | The trader link is down. Order entry goes Down and the vendor library redials on its own | see the reason codes above | apex-oe-heartbeat-warn just before; then `the library brought the link up` | crates/connectivity/src/apex/source/legs.rs:193 |
| apex-oe-heartbeat-warn | warn | pgd::connectivity::apex | the order-entry session has heard nothing | degraded | lapse, timeout | Nothing heard for half the heartbeat timeout. Changes nothing by itself | INFERRED: a network stall or a stalled venue gateway | a drop follows at `timeout` if the silence continues | crates/connectivity/src/apex/source/legs.rs:240 |
| apex-md-heartbeat-warn | warn | pgd::connectivity::apex | the market-data session has heard nothing from the venue | degraded | lapse, timeout | The feed's twin of apex-oe-heartbeat-warn: nothing heard for half the heartbeat timeout. Changes nothing by itself | INFERRED: a network stall or a stalled venue gateway | apex-md-link-down follows at `timeout` if the silence continues | crates/connectivity/src/apex/source/feed.rs:217 |
| apex-oe-login-refused | error | pgd::connectivity::apex | the venue refused the login | fault | code | Order entry is Fatal and the node stops with cause connectivity_fatal, until the link is remade or a login accepted | bad credentials or seat; code 106 is a second session on the same seat | the vendor's text for `code`; who else is logged in on the seat | crates/connectivity/src/apex/source/legs.rs:252 |
| apex-oe-login-deferred | warn | pgd::connectivity::apex | the venue is not ready; retrying | benign | code | Code 45, not yet. Retries from 1 s doubling to 15 s | the venue is starting up or outside its session | `the venue accepted the login` | crates/connectivity/src/apex/source/legs.rs:261 |
| apex-leg-slow | warn | pgd::connectivity::apex | no login for longer than the library takes to reconnect | degraded | session, phase, offline_secs | A leg has had no login for 30 s. Once per outage | `phase` says which step is stuck: the link, the login, or a refused feed | apex-leg-gone at 300 s | crates/connectivity/src/apex/source/legs.rs:397 |
| apex-leg-gone | error | pgd::connectivity::apex | giving the leg up until it logs in | fault | session, phase, offline_secs | 300 s with no login: the leg is Fatal. The module cannot make the library redial | gateway unreachable, wrong name servers, a login never answered | APEX.md "Liveness and reconnecting"; a process restart | crates/connectivity/src/apex/source/legs.rs:385 |
| apex-md-link-down | warn | pgd::connectivity::apex | the market-data link went down | degraded | reason, heard_ago_ms, last_stamp | The feed leg is Down and its books gap. Order entry is untouched | same reason codes as the trader link | `the library brought the market-data link up` | crates/connectivity/src/apex/source/feed.rs:183 |
| apex-md-login-refused | error | pgd::connectivity::apex | the market-data login was refused | degraded | code | The feed is Down and retried with backoff; only the 300 s bound makes it Fatal | credentials not entitled to market data | apex-leg-slow with `session=market data` | crates/connectivity/src/apex/source/feed.rs:228 |
| apex-depth-topic-refused | error | pgd::connectivity::apex | the venue refused a depth topic | fault | topic, error, text | The feed is given up on (Fatal). Nothing lifts it but a process restart | `md.topics` names a topic the seat is not entitled to | APEX.md "Liveness and reconnecting" | crates/connectivity/src/apex/source/feed.rs:335 |
| apex-topic-refused | warn | pgd::connectivity::apex | a topic subscription was refused | degraded | topic, error, text | A topic subscription was refused that the module does not give the feed up for: a topic other than a depth topic, or a depth topic with an error not read as a refusal for good. The feed is not given up | `md.topics` names a topic the seat is not entitled to | `text`; the seat's entitlements | crates/connectivity/src/apex/source/feed.rs:345 |
| apex-md-package-missed | warn | pgd::connectivity::apex | a market-data package was missed | degraded | topic, seq, missing | A topic sequence gap. Every book gaps (the gap names no instrument) and heals on its next snapshot | INFERRED: a slow drain, or the venue skipping packages | how often it repeats; eng-book-gapped | crates/connectivity/src/apex/marketdata/sink.rs:215 |
| apex-book-unheard | warn | pgd::connectivity::apex | the feed has sent nothing for a book | degraded | name, after_secs | A document instrument has no snapshot 30 s after a feed login. Once per login | a wrong venue name in the document, or a topic that does not carry it | APEX.md "Telling a quiet venue from a dead one" | crates/connectivity/src/apex/marketdata/unheard.rs:96 |
| apex-md-lane-lost | error | pgd::connectivity::apex | the market-data session lane could not hold a record | degraded | lost | The feed's session queue overflowed. The feed goes Down and is logged out so its next login restates every book | INFERRED: the duty thread stalled | `logging the feed out so its login restates every book`, then a login | crates/connectivity/src/apex/source/feed.rs:106 |
| apex-callback-overlap | error | pgd::connectivity::apex | a callback began while another had not finished | fault | leg, callback, held, this | Two vendor callbacks ran at once into a single-writer queue; a record is lost | a vendor library breach; should not happen | apex-oe-lane-lost or a recovery rerun next | crates/connectivity/src/apex/dispatch.rs:89 |
| apex-oe-lane-lost | error | pgd::connectivity::apex | the session lane could not hold a record | degraded | lost | The trader session queue dropped a record while Up. Order entry goes Down and recovery reruns | the vendor thread outran the duty's drain | apex-record-lost comes first, from the vendor thread, on the first loss and every thousandth | crates/connectivity/src/apex/source/legs.rs:466 |
| apex-record-lost | error | pgd::connectivity::apex | a record of the venue's answer was lost | degraded | lost, why | A vendor-callback record never reached the duty, `why` says how: `the session queue was full`, or `the venue sent a row with nothing in it`. Either way the answer assembled from what arrived is short. Said for the first and every thousandth | the vendor thread outran the duty's drain; or an empty row from the venue | apex-oe-lane-lost or apex-md-lane-lost next; `pgd_ring_depth` | crates/connectivity/src/apex/lane.rs:189 |
| apex-statement-lost | error | pgd::connectivity::apex | a statement the engine will never hear was lost | fault | venue_dropped, lane_refused | A statement was refused by the venue ring or the account lane. Order entry is Fatal until an operator's start | the engine not draining | apex-ring-full before it; the engine's loop | crates/connectivity/src/apex/source/mod.rs:459 |
| apex-ring-full | error | pgd::connectivity::apex | the venue account ring had no room for a statement; the session is lost | fault | none | A statement for the engine was dropped at the venue ring. First drop only; apex-statement-lost follows and order entry goes Fatal | the engine not draining | `pgd_ring_depth`; callback latency | crates/connectivity/src/apex/orderentry/sink/mod.rs:199 |
| apex-source-lane-full | error | pgd::connectivity::apex | the account lane had no room for an answer | fault | none | A synthetic answer or binding was lost; leads to apex-statement-lost | the engine stalled | `pgd_ring_depth`; callback latency | crates/connectivity/src/apex/source/mod.rs:529 |
| apex-id-series-refused | error | pgd::connectivity::apex | the venue refused this node's id series | degraded | error, next_id | Venue code 12 or 97: the local id is not above the venue's high-water mark. The session logs out for a fresh login that re-seeds the floor | another process on the seat sent higher ids; the flow directory or the store was lost | `next_id` on the next `the venue accepted the login`; APEX.md "Identity" | crates/connectivity/src/apex/source/legs.rs:157 |
| apex-order-refused-local | warn | pgd::connectivity::apex | an order was refused before the venue saw it | degraded | cid, why | A place answered locally. `why`: Throttled (send budget), NotUp or NoId (session), Shut or DayLimitOnly (instrument gate), DryRun, RingFull, UnknownAccount, Unnamed, UnsupportedType, Oversize | usually Throttled, or a dry run | APEX.md "Rate limits"; cancel and amend refusals write no line | crates/connectivity/src/apex/source/orders.rs:465 |
| apex-order-never-left | warn | pgd::connectivity::apex | the order never left this process | degraded | cid, rc | The vendor library refused the send: `rc` -2 queue full, -3 too fast. The order is rejected | library-side rate limiting | `rc` | crates/connectivity/src/apex/source/orders.rs:216 |
| apex-order-ambiguous | error | pgd::connectivity::apex | an order may or may not have reached the venue | fault | cid, rc | An unknown return from the send. Order entry goes Down and recovery reruns, keeping the binding. Cancels and amends have a twin: apex-action-ambiguous | the link went down at the moment of the send | the recovery lines after; `orders.get` for the cid; the venue's own order list | crates/connectivity/src/apex/source/orders.rs:231 |
| apex-action-ambiguous | error | pgd::connectivity::apex | an action may or may not have reached the venue | fault | cid, amend, rc | The cancel or amend twin of apex-order-ambiguous: an unknown return from the send. Order entry goes Down and recovery reruns | the link went down at the moment of the send | the recovery lines after; `orders.get` for the cid | crates/connectivity/src/apex/source/orders.rs:426 |
| apex-venue-refused-order | warn | pgd::connectivity::apex | the venue refused an order | benign | cid, error, text, via, request, last, package | The venue rejected a place; the engine gets a Reject | price limits, a closed gate, the account | `text`; the vendor's code table in `quant-trading-apex` | crates/connectivity/src/apex/orderentry/sink/refusals.rs:148 |
| apex-venue-refused-action | warn | pgd::connectivity::apex | the venue refused an action | benign | cid, venue_id, kind, error, text, via, action, request, last, package | A cancel or modify was refused; the order is unchanged. An action on an order the venue has already settled is debug only, and the cancel stays wanted until the statement that closes it | modify not supported, or a refusal other than an already-settled order | `quant-trading-apex` on modify | crates/connectivity/src/apex/orderentry/sink/refusals.rs:303 |
| apex-refused-unnamed | error | pgd::connectivity::apex | an order was refused without naming itself | degraded | error, via | The venue refused an order and the refusal carries no local id: no order can be told it was rejected. INFERRED: the order sits unanswered until recovery or the venue's own statement settles it | INFERRED: a venue answer missing its id | `error`; `debug.omsdump` for orders stuck in `PendingNew` | crates/connectivity/src/apex/orderentry/sink/refusals.rs:122 |
| apex-price-off-grid | warn | pgd::connectivity::apex | a venue price is not on the instrument's grid | degraded | what, price, tick | A price the venue stated (`what` says which) does not land on the document's tick and is read as absent | the document's tick not the venue's | apex-instrument-tick; the document's `tick` | crates/connectivity/src/apex/orderentry/sink/statements.rs:123 |
| apex-instrument-unlisted | error | pgd::connectivity::apex | the venue never listed a document instrument | fault | inst, name | Recovery's instrument check failed. Both legs are Fatal until a listing agrees. Its siblings are apex-instrument-untradeable, -tick, -multiplier and -currency | the document's venue name for it is wrong: the question asks by name alone | the document against the venue's listing | crates/connectivity/src/apex/source/instruments.rs:173 |
| apex-instrument-untradeable | error | pgd::connectivity::apex | the venue lists a document instrument as one this node cannot trade; stopping | fault | inst, name, why | Recovery's instrument check failed on the listing itself; both legs are Fatal until a listing agrees | a listing the module does not support (`why`) | the venue's listing for `name` | crates/connectivity/src/apex/source/instruments.rs:104 |
| apex-instrument-tick | error | pgd::connectivity::apex | the venue prices a document instrument on another tick; stopping | fault | inst, name, document_tick, venue_tick | The document's tick is not the venue's; both legs Fatal until it agrees | the document's `tick` | align the document's `tick` with `venue_tick` | crates/connectivity/src/apex/source/instruments.rs:117 |
| apex-instrument-multiplier | error | pgd::connectivity::apex | the venue states another multiplier for a document instrument; stopping | fault | inst, name, document_multiple, venue_multiple | The document's multiplier is not the venue's; both legs Fatal until it agrees | the document's multiplier | align the document with `venue_multiple` | crates/connectivity/src/apex/source/instruments.rs:126 |
| apex-instrument-currency | error | pgd::connectivity::apex | the venue quotes a document instrument in another currency; stopping | fault | inst, name, document_currency, venue_currency | The document's currency is not the venue's; both legs Fatal until it agrees | the document's `currency` | align the document with `venue_currency` | crates/connectivity/src/apex/source/instruments.rs:135 |
| apex-min-volume | warn | pgd::connectivity::apex | the venue states a least limit-order volume the document's `min_qty` lacks | degraded | inst, name, venue_min_volume | The document's `min_qty` is absent or differs from the venue's least volume; INFERRED: places below the venue's least volume are refused by the venue | document out of date | align `min_qty` with `venue_min_volume` | crates/connectivity/src/apex/source/instruments.rs:91 |
| apex-stream-doubt | warn | pgd::connectivity::apex | the account stream is in doubt; logging out | degraded | doubt | The private stream's resume cannot be trusted; logout, login, recovery | `doubt` names it: Gap, Behind, DayTurn, Rollback, Refused, PastAsk, Stall, Lost, Start, IdSeries | APEX.md "Resync" | crates/connectivity/src/apex/source/stream.rs:350 |
| apex-stream-gave-up | error | pgd::connectivity::apex | the account stream never caught up | fault | tries | Three resume asks failed. Order entry is Fatal until an operator's start | the venue not replaying the flow | `node.status`; APEX.md "Recovery" | crates/connectivity/src/apex/source/stream.rs:148 |
| apex-stream-doubt-stop | error | pgd::connectivity::apex | the account stream stays in doubt after catching up; stopping | fault | doubts, doubt | The stream fell into doubt more times in a trading day than allowed after catching up; it is given up and order entry is Fatal until an operator's start | repeated rollbacks or refusals from the venue (`doubt`) | the apex-stream-doubt lines before it; APEX.md "Resync" | crates/connectivity/src/apex/source/stream.rs:339 |
| apex-stream-resume-refused | warn | pgd::connectivity::apex | the venue refused to resume the account stream | degraded | error, text | A resume ask was refused; it counts toward apex-stream-gave-up | the venue not replaying the flow | `text`; apex-stream-gave-up next | crates/connectivity/src/apex/source/stream.rs:297 |
| apex-retraction | error | pgd::connectivity::apex | the venue retracted a range it had already sent | fault | series, taken_back | The venue took back returns it had sent, fills possibly among them. Order entry goes Down and recovery reruns | a venue-side rollback | APEX.md "Retractions and venue-initiated actions"; fills since | crates/connectivity/src/apex/source/legs.rs:338 |
| apex-ladder-gave-up | error | pgd::connectivity::apex | a recovery question was given up on | fault | none | A recovery question was not answered usably within three asks (10 s each), or was refused for good. Order entry is Fatal until a start. Once | the venue slow, or the seat lacks query permission | apex-session-query-refused or `a recovery question could not be sent` before it | crates/connectivity/src/apex/source/queries.rs:243 |
| apex-session-query-refused | warn | pgd::connectivity::apex | session query refused | degraded | question, error, verdict | The venue refused a recovery or poll question; `verdict` says whether it is asked again or given up on | the seat lacks query permission, or the venue is busy | apex-ladder-gave-up if it repeats | crates/connectivity/src/apex/source/legs.rs:285 |
| apex-no-position | error | pgd::connectivity::apex | the venue stated no position | fault | none | Recovery ended with no position statement; Fatal | a position answer lost or empty | APEX.md "Recovery" | crates/connectivity/src/apex/source/queries.rs:228 |
| apex-positions-unread | error | pgd::connectivity::apex | the venue's positions could not be read | fault | reason | Recovery's position answer was not understood; the session fails rather than coming up with accounts ungated | the document's clients or instruments not matching the venue's rows, or a translation fault (`reason`) | `reason`; the document's `accounts[]` clients | crates/connectivity/src/apex/source/queries.rs:258 |
| apex-positions-not-understood | error | pgd::connectivity::apex | the venue's positions were not understood; none are stated | degraded | reason | A polled position answer was not understood: nothing is stated, and the drift check goes without a statement | as apex-positions-unread | `reason`; apex-polls-no-position if it repeats | crates/connectivity/src/apex/source/positions.rs:276 |
| apex-polls-no-position | error | pgd::connectivity::apex | consecutive polls stated no position; re-verifying with the venue | degraded | misses | Three timer polls in a row stated nothing: order entry goes Down and recovery reruns, so the position gate closes until the venue states again | polls throttled, refused or unreadable | the poll lines before it; the venue poll series by outcome | crates/connectivity/src/apex/source/positions.rs:211 |
| apex-unnamed-client | warn | pgd::connectivity::apex | a position on a traded instrument for a client the document never named | degraded | client, inst, volume | The venue states a position for a client the document does not map, on an instrument this node trades; it is not this node's figure. Once per client, then counted | another desk's client on the seat, or a misspelled client id in the document, which then reads as flat | the document's `accounts[]` against `client` | crates/connectivity/src/apex/source/positions.rs:62 |
| apex-funds-unread | warn | pgd::connectivity::apex | the venue's funds could not be read; none are stated | degraded | none | The funds answer was not understood; no balance is stated and the wallet's drift check waits | INFERRED: a funds row the module does not read | the funds question's lines before it | crates/connectivity/src/apex/source/funds.rs:58 |
| apex-instrument-shut | warn | pgd::connectivity::apex | the venue shut an instrument | benign | inst, gate, breaker, deletes_resting | The venue's status shut the instrument's gate (`gate=Shut`) or tripped a circuit breaker (`breaker=true`, with the gate it states). Places the gate does not allow are refused until it reopens; the reopen is debug only | session close or a circuit breaker | `quant-trading-apex` session hours; debug `the venue restated an instrument's status` | crates/connectivity/src/apex/orderentry/sink/statements.rs:449 |
| apex-dwell-short | warn | pgd::node::boot | shorter than an APEX recovery's worst case | degraded | dwell_secs, worst_case_secs | The document sets `engine.stop_after_down_secs` below 120 s, so a slow recovery stops the node. The 90 s default is also under the worst case and writes no line: the line's absence does not make the dwell safe | the document's dwell set too low | eng-conn-down-page during a recovery | crates/node/src/config/connectivity/mod.rs:585 |
| dbn-up | info | pgd::connectivity::databento | the stream started; up | edge | dataset, version | Metadata decoded; the source is Up | none | books return on each one's first tick | crates/connectivity/src/databento/source.rs:632 |
| dbn-link-dropped | warn | pgd::connectivity::databento | link dropped; down | degraded | reason, phase, heard_ago_ms, retry_in_secs | The source is Down and redials after 1 to 5 s | `reason`: dial or handshake timeout, silence past the heartbeat, a decode error | the next `dialling`; DATABENTO.md "Liveness and reconnecting" | crates/connectivity/src/databento/source.rs:675 |
| dbn-login-refused | error | pgd::connectivity::databento | the gateway refused the login | degraded | reason | Authentication refused; retried, never Fatal by itself | a bad key | the dwell stops the node unless the leg is optional | crates/connectivity/src/databento/source.rs:509 |
| dbn-give-up | error | pgd::connectivity::databento | giving up on the gateway | fault | reason | Fatal on a terminal gateway error. No dial until an operator's start | key deactivated, an invalid subscription | the `gateway error` line before it | crates/connectivity/src/databento/source.rs:701 |
| dbn-gateway-error | warn | pgd::connectivity::databento | gateway error | degraded | code, fatal, err | The gateway sent an error record. `fatal=true` is the terminal kind that dbn-give-up follows; otherwise the stream carries on | a bad symbol or subscription, a key problem (`err`) | `err`; dbn-give-up or dbn-no-tick after it | crates/connectivity/src/databento/decode.rs:266 |
| dbn-skipped | warn | pgd::connectivity::databento | the gateway skipped records for slow reading | degraded | none | The gateway dropped records; every book gaps and is restated | the node reads too slowly | dbn-slow earlier | crates/connectivity/src/databento/source.rs:823 |
| dbn-slow | warn | pgd::connectivity::databento | the gateway warns this reader is slow | degraded | msg | The precursor to skipping | a slow duty thread or network | dbn-skipped | crates/connectivity/src/databento/decode.rs:248 |
| dbn-no-tick | warn | pgd::connectivity::databento | no tick since the stream started | degraded | symbol, inst | A book unheard 30 s after Up. Once per stream | the symbol does not resolve in the dataset | `gateway error` for the symbol | crates/connectivity/src/databento/source.rs:741 |
| mock-run-opened | info | pgd::connectivity::mock | the venue opened a run | benign | run, base | The node talks to a remote venue double. Any line under this target, or a source named `Mock` on the engine's lines, means the run is not live. An in-process double writes nothing under this target at info, so the line's absence proves nothing | a test or rehearsal run | never report a mock run as a live incident | crates/connectivity/src/mock/source/remote.rs:136 |
| mock-surface-stopped | error | pgd::connectivity::mock | the mock's control surface stopped | fault | err | The in-process venue double's HTTP surface died | a port or listener error | none | crates/connectivity/src/mock/surface.rs:178 |
| mock-venue-stopped | error | pgd::connectivity::mock | the venue stopped serving | fault | err | The venue double's own HTTP server failed; a node against it loses its venue | a port or listener error | none: a rehearsal run | crates/connectivity/src/mock/venue.rs:640 |

## Healthy sequences

**An APEX source coming up at boot** (target `pgd::connectivity::apex`):

1. `the APEX library was certified`, once with `leg=order-entry` and once
   with `leg=market-data`. A failure here writes no APEX line: the process
   exits 1 with `connectivity could not be built` and the reason.
2. `the sessions were started`.
3. `the library brought the link up` and `the library brought the
   market-data link up`, interleaved.
4. `the login was sent` and `the market-data login was sent`.
5. `the venue accepted the market-data login`, then `the venue accepted a
   topic subscription` once per topic. The feed is up here.
6. `the venue accepted the login`, with `trading_day` and `next_id`.
7. `the venue lists a document instrument as the document does`, once per
   instrument.
8. `resuming the account stream`, then `the account stream caught up`.
9. The engine's `connectivity source moved` with `source=Apex` and
   `liveness=Up`.

**A trader-session drop and its recovery:** optionally `the order-entry
session has heard nothing`; `the venue dropped the link`; the engine's
`connectivity source moved`; `the library brought the link up`; `the login
was sent` (a deferral repeats `the venue is not ready; retrying`); `the
venue accepted the login`; the instrument lines; `resuming the account
stream`; `the account stream caught up`; `connectivity source moved` with
`liveness=Up`. The feed is untouched throughout. If this takes longer than
the dwell, the engine pages `connectivity_down` and stops.

**A Databento feed coming up** (no `source` field): `dialling`, `connected;
awaiting the challenge`, `logged in; subscribing and starting the stream`,
`the stream started; up`.

## Silent at info

| Condition | Evidence that shows it |
| --- | --- |
| a cancel or amend refused locally (throttled, session not up, gate shut) | the engine's cancel or amend reject on the order; no APEX line at any level |
| the position poll or funds question throttled | counters only: the venue poll series with outcome `throttled` |
| an order status the module does not map | at trace, `the venue stated an order` with its `status` |
| statements for orders of another program on the seat | at trace only; the unclaimed-statement counters |
| quoting refused out of hours | after the one `the venue shut an instrument`, the engine refuses places before APEX sees them and nothing more is logged |
| a dead link still reading Up | for one heartbeat timeout nothing says so; `heard_ago_ms` on the drop line shows how long |

## Said once

apex-leg-slow and apex-leg-gone (per outage), apex-book-unheard (per feed
login), apex-statement-lost (until a start), apex-ladder-gave-up and
apex-no-position (per transition), apex-oe-lane-lost and apex-md-lane-lost
(per batch), apex-ring-full (first drop only), apex-record-lost (the
first and every thousandth), apex-unnamed-client (per client), dbn-no-tick
(per stream).
