# CryptoStruct signatures

Lines under `pgd::connectivity::cryptostruct`. What the adapters do and
why is `quant-trading-crypto-struct` and `docs/venues/CRYPTOSTRUCT.md`;
this file is what the log says about it.

Same table rules as `signatures-engine.md`: one row per line, no pipe
character inside a cell.

## Contents

- Reading CryptoStruct lines
- Signature table
- Login refusals
- Healthy sequences
- Silent at info
- Said once

## Reading CryptoStruct lines

- `source` (such as `CsOkx`) is on every line; there is no `exchange`
  field. Feed lines carry no account.
- `account` is two different numbers. Session lines print the venue's
  numeric account id. Order, statement, position and balance lines print
  the engine's account index. The table says which on each row.
- One source runs its feed and each account on separate threads: their
  lines interleave, and near-equal stamps do not order them.
- No line names the account whose login was refused. Infer it from an `the
  account connected` for that account with no `login was accepted` before
  the fatal line, or from `node.status`.
- The module never judges a position: its poll and pushes state figures,
  and the engine judges them under `pgd::engine::position`.
- The log prints Rust names for the venue's codes (`AuthenticationFailed`),
  not the wire spellings.

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cs-fatal | error | pgd::connectivity::cryptostruct | the source goes fatal | fault | legs, cause, clears_on_start | `legs` go Fatal. `cause` text, e.g. `the venue refused a login (AuthenticationFailed)`, `the venue refused an account (Banned)`, `an account's question was given up on`. Names an account only in `cause` for an unreadable position or balance answer and a poll that names no entry for it. | varies; refused login/status or GaveUp most common | order leg -> cs-oe-fatal-close; `clears_on_start=false` needs restart; CRYPTOSTRUCT.md "Liveness and reconnecting" | crates/connectivity/src/cryptostruct/source/mod.rs:735 |
| cs-oe-fatal-close | info | pgd::connectivity::cryptostruct | order entry is closed on the fatal verdict | fault | closed, cancel_alls | cancelAll queued where listed; every account torn down, parked until `Start`. | follows cs-fatal on order leg | `orders.get` for adopted strangers (disconnect-cancel misses them) | crates/connectivity/src/cryptostruct/source/legs.rs:360 |
| cs-leg-moved | info | pgd::connectivity::cryptostruct | a leg of the source's word moved | benign | leg, from, to, session | Leg `market_data`/`order_entry` published Down/Up/Fatal; one line a move. | recovery or loss | `node.status` connectivity_states; `pgd_session_state` | crates/connectivity/src/cryptostruct/source/mod.rs:795 |
| cs-start-clears | warn | pgd::connectivity::cryptostruct | each leg whose verdict it clears asks again | degraded | legs, market_data, order_entry | Operator `Start` cleared a verdict; accounts redial. | operator after Fatal | same cs-fatal cause again = venue still refusing | crates/connectivity/src/cryptostruct/source/legs.rs:264 |
| cs-lane-full | error | pgd::connectivity::cryptostruct | refused an account event; the source goes fatal | fault | depth | Source lane full; order leg Fatal; once a slice. | INFERRED: engine duty stalled | `ring_depth` `cs<x>.account`; venue-lane twin tell.rs:197 | crates/connectivity/src/cryptostruct/orderentry/tell.rs:230 |
| cs-md-drop | warn | pgd::connectivity::cryptostruct | the feed dropped; every book on it is gapped | degraded | cause, generation, heard_ago_ms, logins_lost, retry_in_secs | Feed gone, all books gapped, redial. `cause`, among them (all of them: `Cause` in crates/connectivity/src/cryptostruct/marketdata/mod.rs): `the adapter closed the connection`, `the adapter went quiet past its heartbeat`, `no login answer arrived in time`, `a message declared N bytes, past the receive buffer of M` (MD overrun; 4 MiB default). | MDA restart/network; overrun = `market_data.recv_buffer_bytes` too small | `logins_lost`>=2 -> cs-md-giveup; `pgd_md_anomalies_total{kind="feed_drops"}` | crates/connectivity/src/cryptostruct/marketdata/agent.rs:392 |
| cs-md-dial-failed | warn | pgd::connectivity::cryptostruct | the feed's dial failed | degraded | err | Connect/handshake failed; backoff doubles. | MDA down, wrong url | a hung dial is cs-md-connector-hung instead | crates/connectivity/src/cryptostruct/marketdata/agent.rs:420 |
| cs-md-connector-hung | warn | pgd::connectivity::cryptostruct | the feed's connector ran past its deadline | degraded | endpoint | A dial hung past its deadline; nothing more is dialled until that connector ends, so the feed stays down meanwhile. | INFERRED: a peer that accepts and never answers, a network black hole | the MDA's host and port; cs-md-dial-failed after it | crates/connectivity/src/cryptostruct/marketdata/agent.rs:438 |
| cs-md-giveup | warn | pgd::connectivity::cryptostruct | the feed answered no login twice in a row | fault | source | Feed leg Fatal; clears on next answered login ("the feed answered a login again") or `Start`. | MDA not answering login | CRYPTOSTRUCT.md "Liveness and reconnecting" | crates/connectivity/src/cryptostruct/source/legs.rs:143 |
| cs-md-wedged | warn | pgd::connectivity::cryptostruct | the market-data agent has not turned in twice | degraded | thread | Agent stalled >2x heartbeat; feed reads down; counted `pgd_md_anomalies_total{kind="md_thread_wedged"}`. | INFERRED: agent core contended/descheduled | "the market-data agent is turning again"; `market_data.core` | crates/connectivity/src/cryptostruct/source/legs.rs:161 |
| cs-md-ended | error | pgd::connectivity::cryptostruct | the market-data agent ended; the source needs | fault | thread, exit | Agent exited; feed Fatal until restart. | INFERRED: panic | `exit`; panic text above | crates/connectivity/src/cryptostruct/source/legs.rs:196 |
| cs-md-spawn-failed | error | pgd::connectivity::cryptostruct | the market-data agent could not be spawned | fault | thread, core, err | No feed thread: the source's feed leg goes Fatal (`MdSpawn`), restart only. | a core the process may not run on; thread limits | `core` against the process's affinity; `market_data.core` | crates/connectivity/src/cryptostruct/source/legs.rs:110 |
| cs-cores-reserved | error | pgd::connectivity::cryptostruct | every core the process may run on is reserved | fault | permitted, reserved | No connector or unpinned thread can start; the source goes Fatal (no cores) at its first slice. | the `engine` block's cores and the market-data cores cover the whole affinity mask | `permitted` against `reserved`; the core map | crates/connectivity/src/cryptostruct/source/legs.rs:35 |
| cs-http-thread-failed | error | pgd::connectivity::cryptostruct | the HTTP side thread could not be spawned | fault | thread, err | No HTTP side: the position poll never asks and the master-data check never runs, so the document's grid is taken as the venue's. | thread limits | `err` | crates/connectivity/src/cryptostruct/source/legs.rs:49 |
| cs-md-leg-down | warn | pgd::connectivity::cryptostruct | the market leg is down: the feed's word does not read up | degraded | word_up, wedged, dead | Edge from the feed up to down; `wedged` and `dead` say whether the agent stalled or ended, else the feed itself dropped. | as cs-md-drop, cs-md-wedged, cs-md-ended | the feed's lines just before | crates/connectivity/src/cryptostruct/source/queries.rs:570 |
| cs-md-unheard | warn | pgd::connectivity::cryptostruct | for a book since its subscribe was written | degraded | inst, id, after_secs | No snapshot/top of book 30 s after subscribe. | instrument not served by the feed | `pgd_md_books_unheard`; CRYPTOSTRUCT.md "Observability" | crates/connectivity/src/cryptostruct/marketdata/track.rs:547 |
| cs-md-unservable | warn | pgd::connectivity::cryptostruct | leaves an instrument's book unservable | degraded | inst, id, book, missing | Login lacks a needed topic; not subscribed; L2 gapped, node held at `Resuming`. | MDA topics config | cs-md-topic-lacking | crates/connectivity/src/cryptostruct/marketdata/track.rs:603 |
| cs-md-topic-lacking | warn | pgd::connectivity::cryptostruct | the feed's login lacks a topic the document subscribes | degraded | topic | The MDA's login answer does not offer a topic the document asks for; that topic is dropped from the subscribe; a book is left unserved (cs-md-unservable) only when top of book is missing, or depth on an L2 book. Once per login. | MDA topics config | the MDA's topic list against the document's `market_data` block | crates/connectivity/src/cryptostruct/marketdata/track.rs:622 |
| cs-md-msg-unreadable | warn | pgd::connectivity::cryptostruct | an instrument's message could not be read; it is parked for a resubscribe | degraded | inst, id, retry_in_ms, fault | A message for the instrument did not decode; its book is gapped and the instrument parked, resubscribed after a backoff that doubles. Once per episode. | INFERRED: an MDA schema the build does not read | `fault`; the MDA's version on the debug welcome | crates/connectivity/src/cryptostruct/marketdata/track.rs:1192 |
| cs-md-sub-refused | warn | pgd::connectivity::cryptostruct | the adapter refused a subscribe | degraded | inst, id, retry_in_ms, message | Subscribe ERROR; retried 1->60 s; L2 gapped; repeats at debug. | bad `id`/delisted (free-text `message`) | 8th in a row -> cs-md-depth-giveup | crates/connectivity/src/cryptostruct/marketdata/track.rs:1126 |
| cs-md-data-lost | warn | pgd::connectivity::cryptostruct | the adapter lost an instrument's data | degraded | inst, id, retry_in_ms, message | ERROR after live; gapped until back (debug "reports an instrument ready again"). | upstream exchange stream loss | `pgd_md_anomalies_total{kind="errors_after_live"}` | crates/connectivity/src/cryptostruct/marketdata/track.rs:1136 |
| cs-md-depth-giveup | warn | pgd::connectivity::cryptostruct | the backend does not hold it shut | fault | inst | Depth refused for good; feed Fatal, restart only. | wrong instrument `id` | backend instrument status | crates/connectivity/src/cryptostruct/source/legs.rs:229 |
| cs-md-chain | warn | pgd::connectivity::cryptostruct | an update did not follow the last event | degraded | inst, id, prev, event | Delta chain break; the book is marked GapSuspect; a snapshot follows when the engine asks for one, served as a resubscribe. | MDA loss/conflation | debug "a subscribe was written" initial=false | crates/connectivity/src/cryptostruct/marketdata/decode.rs:1020 |
| cs-md-offgrid | warn | pgd::connectivity::cryptostruct | an update stated a level its book cannot hold | degraded | inst, id, off_grid, off_lot, empty_prices, price, unscaled, scale, tick, lot | Level skipped and the book marked; a snapshot that keeps skipping levels is resubscribed on a cooldown doubling from 1 s to 60 s. | document tick/lot not the venue's | `pgd_md_skipped_total{reason="off_grid"}`; cs-meta-mismatch | crates/connectivity/src/cryptostruct/marketdata/decode.rs:833 |
| cs-oe-torn | warn | pgd::connectivity::cryptostruct | the account's connection is torn down | degraded | account, cause, heard_ago_ms | Venue account id. Session dropped; redial once in-flight answered; the TA is to cancel the session's resting orders on disconnect, best effort, a backstop that misses strangers and adopted orders. `cause`, among them (all of them: `Why` in crates/connectivity/src/cryptostruct/orderentry/inbound/mod.rs): `the trading adapter closed the connection`, `the trading adapter went quiet past its heartbeat`, `the login was deferred (Unavailable)`, `the login went unanswered`, `the status stayed not OK`, `unconfirmed places held the answer too long`, `a kept place went unheard past its bound`. | TA restart/network, or named deadline | healthy seq (b) | crates/connectivity/src/cryptostruct/source/legs.rs:412 |
| cs-oe-dial-failed | warn | pgd::connectivity::cryptostruct | the account's dial failed | degraded | account, err, retry_in_secs | Venue account id. TA connect/handshake/welcome failed. | TA down; `wss://` refused | `err` | crates/connectivity/src/cryptostruct/orderentry/account/mod.rs:375 |
| cs-oe-connector-hung | warn | pgd::connectivity::cryptostruct | the account's connector ran past its deadline | degraded | account | Venue account id. A dial hung past its deadline; nothing more is dialled for the account until that connector ends. | INFERRED: a TA that accepts and never answers | the TA's host and port | crates/connectivity/src/cryptostruct/orderentry/account/mod.rs:396 |
| cs-oe-status-notok | warn | pgd::connectivity::cryptostruct | the account's status is not OK | degraded | account, status, msg_type | Venue account id. Retried status (EXCHANGE_BUSY, BLOCKED, DISCONNECTED): waits login timeout for OK, then spends an ask. BANNED/UNASSIGNED/*_SHUTDOWN skip this line -> cs-fatal. | exchange outage | cs-oe-torn `the status stayed not OK` | crates/connectivity/src/cryptostruct/orderentry/inbound/answer.rs:331 |
| cs-oe-login-unknown | warn | pgd::connectivity::cryptostruct | the login was refused for a reason | degraded | account, error, message | Venue account id. Unknown login error type: deferred, retried. | new TA error type | 2 asks -> cs-fatal GaveUp | crates/connectivity/src/cryptostruct/orderentry/inbound/answer.rs:293 |
| cs-oe-wallet-unlisted | warn | pgd::connectivity::cryptostruct | the account's login does not list the wallet a place draws on | degraded | account, wallet | Venue account id. Every place on that wallet is refused before the wire; once per account. | the document's wallet not enabled on the TA account | the TA account's wallets against the document's `accounts[]` | crates/connectivity/src/cryptostruct/orderentry/egress.rs:589 |
| cs-oe-no-caps | warn | pgd::connectivity::cryptostruct | the account's login lists no limit order and time in force the engine sends | fault | account, caps | Venue account id. Each place is admitted on its own kind and time in force, and one the login does not list is refused before the wire (`Capability`): with no LIMIT listed, every limit place; with none of GTC, IOC or FOK listed, every place. | TA account capabilities | `caps`; `pgd_venue_refusals_total` | crates/connectivity/src/cryptostruct/orderentry/inbound/answer.rs:718 |
| cs-oe-answer-overdue | warn | pgd::connectivity::cryptostruct | the account's answer is not whole by its deadline | fault | account, positions, balances | Venue account id. Positions/balances not usable by deadline; ask spent; 2nd -> GaveUp Fatal. | INFERRED: wallet/position list missing or unmapped | `positions`/`balances` fields | crates/connectivity/src/cryptostruct/source/queries.rs:216 |
| cs-oe-hold | warn | pgd::connectivity::cryptostruct | the account's unconfirmed places went unheard past the hold | degraded | account, unconfirmed | Venue account id. Recovery cut short on unconfirmed places past the bracket hold; ask spent. | TA never answered pre-drop places | CRYPTOSTRUCT.md "Recovery" | crates/connectivity/src/cryptostruct/source/queries.rs:121 |
| cs-oe-leg-down | warn | pgd::connectivity::cryptostruct | the order leg is down | degraded | account, session | Venue account id. Edge from all-ready to one account not ready (`pgd_session_state` order); `session` e.g. `Down { reason: Dropped }`, a not-OK `Ready`, `Refused { code: Status(Banned) }`. Never shows a login refusal (session already LoggingIn). | as cs-oe-torn or status refusal | `session` field | crates/connectivity/src/cryptostruct/source/queries.rs:551 |
| cs-oe-oversize | warn | pgd::connectivity::cryptostruct | an order-entry message was longer than the receive buffer | degraded | account, declared, capacity, prefix | Venue account id. Message > `order_entry.recv_buffer_bytes` (32 MiB): teardown, relogin; 3 in 60 s -> Fatal. | huge list/stream dump | CRYPTOSTRUCT.md "Observability" | crates/connectivity/src/cryptostruct/orderentry/inbound/mod.rs:435 |
| cs-ord-refused | warn | pgd::connectivity::cryptostruct | the venue refused a request | degraded | account, request, code, origin, message, retry_ns, mapped | Engine account index. One per refused entry; `origin` INTERNAL=adapter/EXCHANGE; `code=ORDER_ID_DUPLICATE` = wire-id collision. | per `message`; duplicate = two nodes, same instance name, one account | `pgd_venue_refusals_total`, `pgd_wire_ids_collisions_total`; CRYPTOSTRUCT.md "Identity" | crates/connectivity/src/cryptostruct/orderentry/responses.rs:505 |
| cs-ord-request-undecoded | error | pgd::connectivity::cryptostruct | the trading adapter could not decode a request of this node's | fault | account, message, request | Engine account index. The TA refused a request as malformed. Each entry read back is answered as the venue's refusal; a request that cannot be read back, or an entry naming no outstanding request, is a fault that tears the connection down, and a refused cancel-all answers nothing. | INFERRED: a wire-format mismatch between the build and the TA's version | `message` and `request`; the TA's version on the debug welcome | crates/connectivity/src/cryptostruct/orderentry/responses.rs:551 |
| cs-ord-cancel-all-refused | warn | pgd::connectivity::cryptostruct | the venue refused the account's cancel-all | degraded | account, kind, message | Engine account index. The cancel-all failed; per-order cancels still go and the rows close the orders. | the exchange's own refusal (`message`) | `orders.get`; the venue's open orders after a stop | crates/connectivity/src/cryptostruct/orderentry/responses.rs:115 |
| cs-ord-foreign-denied | warn | pgd::connectivity::cryptostruct | the venue refuses this session a request on another session's order | degraded | account | Engine account index. ACCESS_DENIED on an order another session placed; read as an unknown order. Once per account. | another tool or session on the account | who else trades the account | crates/connectivity/src/cryptostruct/orderentry/responses.rs:527 |
| cs-ord-hold | info | pgd::connectivity::cryptostruct | the venue holds the account's sends | degraded | account, request, code, origin, wait_ns, until | Venue account id. A rate refusal's retryTimeNs holds every send of the account, cancels included, to `until` (at most 60 s); a cancel inside the hold is answered RateLimited and stays wanted. Only the stopping slice's cancels and cancelAll go out past it. | exchange rate limit | `pgd_venue_refusals_total{reason="retry_after"}` | crates/connectivity/src/cryptostruct/orderentry/inbound/mod.rs:713 |
| cs-ord-place-kept | warn | pgd::connectivity::cryptostruct | a place the adapter lost track of may have landed | degraded | account, cid, kind | Engine account index. Exchange-side timeout; binding kept open, no reject. | HTTP_REQUEST_TIMEOUT at TA | cs-ord-kept-redial if unheard; CRYPTOSTRUCT.md "Order egress" | crates/connectivity/src/cryptostruct/orderentry/responses.rs:804 |
| cs-ord-cancel-doubt | warn | pgd::connectivity::cryptostruct | a cancel the adapter lost track of is refused | degraded | account, cid, kind | Engine account index. Cancel InDoubt, left wanted; no Down. | exchange-side timeout | `orders.get`; stranger twin responses.rs:452 | crates/connectivity/src/cryptostruct/orderentry/responses.rs:427 |
| cs-ord-cancel-ignored | warn | pgd::connectivity::cryptostruct | a cancel the adapter lost track of is ignored: the order is closed | benign | account, cid, kind | Engine account index. An in-doubt cancel on an order already closed. | exchange-side timeout after a fill or cancel | none | crates/connectivity/src/cryptostruct/orderentry/responses.rs:436 |
| cs-ord-amend-doubt | warn | pgd::connectivity::cryptostruct | an amend the adapter lost track of is refused, though it may have landed | degraded | account, cid (or venue_id on a stranger's), kind | Engine account index. The amend is refused toward the engine though the venue may hold the new terms; the venue's next row states them. | exchange-side timeout | `orders.get`; the venue's row for the order | crates/connectivity/src/cryptostruct/orderentry/responses.rs:915 |
| cs-ord-kept-redial | warn | pgd::connectivity::cryptostruct | a place kept after an exchange-side timeout | degraded | account, kept | Venue account id. Kept place unheard past bound; account redialled. | TA lost place outcome | `pgd_venue_anomalies_total{kind="place_timeouts_redialed"}` | crates/connectivity/src/cryptostruct/source/queries.rs:80 |
| cs-ord-id-fold | warn | pgd::connectivity::cryptostruct | a stranger's exchange id folds like a live order's | fault | account, inst, held, stated | Engine account index. Two exchange ids fold to one venue id; row dropped, never merged; id_collisions. | non-decimal ids | twin "an own order's exchange id folds" | crates/connectivity/src/cryptostruct/orderentry/statements/strangers.rs:197 |
| cs-ord-strangers-full | warn | pgd::connectivity::cryptostruct | the strangers table has no room | fault | account, inst, venue_id, exchange_id | Engine account index. Stranger forwarded unadoptable. | many foreign orders | CRYPTOSTRUCT.md "Account truth" | crates/connectivity/src/cryptostruct/orderentry/statements/closed.rs:281 |
| cs-ord-unresolved | warn | pgd::connectivity::cryptostruct | a response names another's order that no stranger | degraded | account, own | Engine account index. Response on an unknown foreign order; dropped. | another tool on account | `orders.get` | crates/connectivity/src/cryptostruct/orderentry/responses.rs:679 |
| cs-ord-stray | warn | pgd::connectivity::cryptostruct | a message names an account its connection does not serve | degraded | account, stray, msg_type | Venue account id. Message for another venue account dropped (position twin warns every time). | TA routing/account id | document `accounts[].id` | crates/connectivity/src/cryptostruct/orderentry/inbound/mod.rs:618 |
| cs-row-lot-unreadable | error | pgd::connectivity::cryptostruct | a row states a size the instrument's lot cannot read; the account is asked again | fault | account, own, field | Engine account index. An order or fill row's size is off the document's lot; the row is not taken and the account's answer is asked again, spending an ask. | document lot not the venue's | cs-meta-mismatch; the document's `lot` | crates/connectivity/src/cryptostruct/orderentry/statements/read.rs:152 |
| cs-row-state-unknown | warn | pgd::connectivity::cryptostruct | a row states an order state the venue's table lacks | degraded | account, inst, state, listed | Engine account index. A live row of an unknown state is dropped; in a listing it cuts the answer short. Once per instrument. | a TA newer than the build | `state`; the TA's version | crates/connectivity/src/cryptostruct/orderentry/statements/read.rs:422 |
| cs-fill-not-booked | warn | pgd::connectivity::cryptostruct | a fill that is not an order's execution is not booked | degraded | account, instrument, qty | Engine account index. A fill row of another kind (not an order fill) moves the venue's position and not the node's: the next statement breaks or adopts the difference. | a liquidation or unwind (`FillType` OTHER) | eng-position-break or eng-launch-mismatch after it; the venue's fill history | crates/connectivity/src/cryptostruct/orderentry/statements/mod.rs:321 |
| cs-position-push-unreadable | warn | pgd::connectivity::cryptostruct | a position push could not be read | degraded | account | Engine account index. The account's last whole position stands unchecked until a readable push; drift goes unseen meanwhile. Once per episode. | INFERRED: a TA message the build does not read | `pgd_venue_anomalies_total{kind="pushes_unreadable"}` | crates/connectivity/src/cryptostruct/orderentry/positions.rs:618 |
| cs-wallet-push-unreadable | warn | pgd::connectivity::cryptostruct | a wallet push could not be read | degraded | account | Engine account index. The account's last whole balances stand unchecked until a readable push. Once per episode. | as above | none: its counter `wallet_pushes_unreadable` is in no series, so this line is the only witness | crates/connectivity/src/cryptostruct/orderentry/balances.rs:491 |
| cs-trade-store-unasked | warn | pgd::connectivity::cryptostruct | the trade store could not be asked | degraded | why | A fill missed while an account was blind stays unbooked; its lots reach the position by the venue's figure alone, so fees and PnL miss it. Once per episode. | `why`: the store refused or failed, did not answer in time, or its answer could not be read | the venue's fill history for the blind window | crates/connectivity/src/cryptostruct/source/executions.rs:430 |
| cs-up-requests-lost | warn | pgd::connectivity::cryptostruct | still has requests out past the hold on Up | degraded | account, cancels, amends | Venue account id. On the way back to Up, an account whose own connection and answer stayed whole since the last Up still had cancels or amends out (`cancels`, `amends`) past the hold on Up; Up is written anyway and the engine settles them: an amend as lost (eng-lost), a cancel left wanted and sent again. | the TA not answering requests on a connection that stayed up | eng-lost; eng-cancel-unconfirmed for the cancels | crates/connectivity/src/cryptostruct/source/queries.rs:299 |
| cs-ord-buffer-full | warn | pgd::connectivity::cryptostruct | the account's send buffer could not take a request | degraded | account, inst, kind | Engine account index. Refused Backpressure. | TA not reading | `pgd_venue_refusals_total{reason="buffer_full"}` | crates/connectivity/src/cryptostruct/orderentry/egress.rs:1076 |
| cs-ord-dry-run | warn | pgd::connectivity::cryptostruct | a request reached egress on a dry-run node | benign | source | Every request refused unsent. | `--dry-run`/document | built line `dry_run` | crates/connectivity/src/cryptostruct/orderentry/egress.rs:1097 |
| cs-poll-down | warn | pgd::connectivity::cryptostruct | consecutive position polls committed nothing | degraded | misses | Order leg Down without relogin until a poll commits. | TA HTTP API down | `pgd_venue_polls_total{outcome}` | crates/connectivity/src/cryptostruct/orderentry/poll/mod.rs:717 |
| cs-poll-deadline | warn | pgd::connectivity::cryptostruct | a position poll passed its deadline | degraded | request, misses | One poll went unanswered past its deadline and counts as a miss; cs-poll-down follows at the miss bound. | TA HTTP API slow | `pgd_venue_polls_total{outcome}` | crates/connectivity/src/cryptostruct/orderentry/poll/mod.rs:424 |
| cs-poll-no-account | error | pgd::connectivity::cryptostruct | names no entry for a logged-in account | fault | account | Venue account id. Order leg Fatal; Start clears. | wrong account id/API | document `accounts[].id` | crates/connectivity/src/cryptostruct/orderentry/poll/mod.rs:679 |
| cs-meta-mismatch | error | pgd::connectivity::cryptostruct | the backend's master data disagrees with the document | fault | symbol, inst, id, document_tick, document_lot, document_multiplier, document_currency, verdict, venue | Before Up, the backend's grid disagrees with the document (`verdict`: tick, lot, multiplier, currency, assets, tick table, unknown or unreadable): the legs the instrument uses go Fatal until the document is fixed and the node restarted. | document grid wrong | while Up: cs-meta-moved | crates/connectivity/src/cryptostruct/source/metadata.rs:596 |
| cs-meta-moved | warn | pgd::connectivity::cryptostruct | the backend's master data moved under the running source; the source is fatal | fault | symbol, inst, id, document_tick, document_lot, document_multiplier, document_currency, verdict, venue | A re-check while Up found the venue's grid changed; the source is Fatal, restart only. | the venue changed tick, lot, multiplier or currency | align the document with `venue`; CRYPTOSTRUCT.md "Instruments, prices and accounts" | crates/connectivity/src/cryptostruct/source/metadata.rs:576 |
| cs-meta-closed | warn | pgd::connectivity::cryptostruct | the backend holds the instrument closed; it is stated shut | degraded | symbol, inst | The venue lists the instrument as not open; the engine refuses places on it. | delisting, maintenance | the venue's instrument status | crates/connectivity/src/cryptostruct/source/metadata.rs:549 |
| cs-meta-min-order | warn | pgd::connectivity::cryptostruct | the backend states a minimum order the document lacks or states otherwise | degraded | symbol, inst, id, document_min_qty, venue_min_order, document_min_notional, venue_min_value | The document's `min_qty` or `min_notional` differs from the venue's; INFERRED: places below the venue's minimum are refused by the venue. Said once per change of the venue's figures. | document out of date | align the document's minimums | crates/connectivity/src/cryptostruct/source/metadata.rs:484 |
| cs-meta-unverified | warn | pgd::connectivity::cryptostruct | could not be checked; the document's grid | degraded | why | Check failed; document grid assumed. | backend down | re-check twin "could not be checked again" | crates/connectivity/src/cryptostruct/source/metadata.rs:454 |

## Login refusals

| Outcome | Login errors and statuses |
| --- | --- |
| Fatal, cleared by an operator's start | login errors `AccountNotFound`, `AuthenticationFailed`, `Unassigned`; statuses `Banned`, `Unassigned`, `ManualShutdown`, `EmergencyShutdown` |
| Retried | `Unavailable`, `UnexpectedResponse`, `SubscriptionFailed`, unknown types, and a status that is not OK |

Each retry spends an ask; the second spent ask is cs-fatal with the cause
`an account's question was given up on`.

## Healthy sequences

Lines marked (d) appear at debug only.

**A source coming up at boot.** The feed and the account interleave.

1. `the CryptoStruct source is built`
2. `wire ids taken back from the store`
3. `the market-data agent is spawned`
4. (d) `the feed connected; its login is sent`
5. `the feed's login was answered`
6. (d) `a subscribe was written`, once per instrument
7. (d) `the trading adapter welcomed the connection`
8. `the account connected` with `generation=1`
9. `the account's login was accepted`
10. `the account's answer is taken whole`
11. `the backend's master data was checked against the document`, where a
    metadata address is set
12. `a leg of the source's word moved`, one per leg, Down to Up

**An account session dropping and recovering.**

1. `the account's connection is closed; what it had out`
2. cs-oe-torn, with the `cause`
3. `a leg of the source's word moved` for `order_entry`, Up to Down, and
   `the order leg is down`
4. `the account's teardown is answered` with `retry_in_secs`
5. `the account connected` with the generation one higher
6. `the account's login was accepted`; open orders are restated per row at
   trace only
7. `the account's answer is taken whole`
8. `a leg of the source's word moved`, Down to Up

**A place, its acknowledgement, a fill and a cancel** write no line in
this target at info. At debug: `a request frame is committed to the wire`
with `kind=place`, later `kind=cancel`. At trace: `order row`, `fill`,
`fee`.

## Silent at info

| Condition | Evidence that shows it |
| --- | --- |
| a send refused by the account's send window; the source resends nothing, and a refused cancel stays wanted and the engine sends it again on its cancel interval | `pgd_venue_refusals_total` with reason `rate_limited`; at trace, `a request answered without being sent` |
| a live book that goes quiet while pings still flow | no line anywhere; the book's last update time from `debug.bookdump` field `ts` |
| a hung Unix-socket peer | `pgd_session_state` stays up while sent requests grow and no rows return |
| the position poll failing, before the miss bound | `pgd_venue_polls_total` by outcome; debug lines |
| strangers adopted at login | `strangers=` on the debug line `the account's answer opens`; `orders.list` |
| egress refusals for capability, grid, ring or session down | `pgd_venue_refusals_total` by reason; trace lines |

For a session problem the target to turn up is
`pgd::connectivity::cryptostruct=debug`: it adds the welcome with the
adapter's version, answer opens, sweep pages, unconfirmed-place waits,
subscribes and frame commits. It needs a restart; there is no runtime
reload.

## Said once

Per instrument until the next snapshot or login: cs-md-chain,
cs-md-offgrid. Per instrument per login: cs-md-sub-refused. Until the data
returns: cs-md-data-lost. Per subscribe: cs-md-unheard. Per login:
cs-md-topic-lacking. Per episode: cs-md-wedged, cs-md-msg-unreadable,
cs-meta-unverified, cs-ord-buffer-full, cs-position-push-unreadable,
cs-wallet-push-unreadable, cs-trade-store-unasked. Per error name per
process: cs-oe-login-unknown. Per source: cs-ord-dry-run. Per instrument:
cs-ord-strangers-full, cs-row-state-unknown. Per account:
cs-oe-wallet-unlisted, cs-ord-foreign-denied. Per account and type per
connection: cs-ord-stray. Per slice: cs-lane-full.
