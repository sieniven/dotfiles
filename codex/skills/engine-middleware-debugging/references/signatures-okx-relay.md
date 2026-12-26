# OKX relay signatures

Lines under `pgd::connectivity::okxrelay`. What the relay is and how the
source keeps the contract is `docs/venues/OKX_RELAY.md`; this file is what
the log says about it.

Same table rules as `signatures-engine.md`: one row per line, no pipe
character inside a cell.

## Contents

- Reading OKX relay lines
- Signature table
- Healthy sequences
- Silent at info
- Said once

## Reading OKX relay lines

- The source carries market data alone: no order, position or balance
  line is ever written here. An instrument fed by `OkxRelay` trades on
  another source, so its orders are read under that venue's target.
- The source is named `OkxRelay` on the engine's lines; its own lines
  carry no `source` field. Relay lines carry `from`, the sender's
  address; instrument lines carry `symbol`.
- Liveness comes from the relay's heartbeat alone. `Fatal` is never
  written: a relay that stays silent keeps the source `Down` through the
  engine's dwell, and the node stops with `cause=connectivity_down`
  unless the block says `optional: true`.
- Losses are the transport's nature: a lost frame or trade is a counted
  degradation and a gap mark on the books, never a fault. Each kind is
  warned once per episode and counted after that.
- With two relays in `from`, each is up or down by its own heartbeat and
  the feed is up while either is.

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| okx-built | info | pgd::connectivity::okxrelay | frames naming an instrument the document does not hold are dropped | edge | bind, from, instruments | The source was built: the socket it will bind, the relays it hears, the instruments it feeds. Nothing is bound yet | boot | okx-listening on the first slice | crates/connectivity/src/okx_relay/builder.rs:50 |
| okx-listening | info | pgd::connectivity::okxrelay | listening for the relay | edge | bind, from, recv_buffer_asked, recv_buffer_granted | The socket is bound. `recv_buffer_granted` below `recv_buffer_asked` is the kernel's `net.core.rmem_max` cap, and a small buffer overflows into okx-relay-lost | boot, or a rebind after okx-socket-failed | `recv_buffer_granted` | crates/connectivity/src/okx_relay/source.rs:428 |
| okx-bind-failed | warn | pgd::connectivity::okxrelay | the relay's socket could not be bound | degraded | bind, err, retry_in_ms | The bind failed and is retried after a backoff of 1 s doubling to 5 s; the feed stays `Down` meanwhile | the port is taken, or `bind` is not one of the host's addresses | `err`; what else holds the port | crates/connectivity/src/okx_relay/source.rs:443 |
| okx-socket-failed | warn | pgd::connectivity::okxrelay | the relay's socket failed; binding again | degraded | err, retry_in_ms | A read failed other than for want of data: the socket is closed, every relay and the feed go `Down` at once (okx-feed-down with `reason=the relay's socket failed`), and the socket is bound again | INFERRED: a network interface change | `err`; okx-listening after it | crates/connectivity/src/okx_relay/source.rs:486 |
| okx-foreign | warn | pgd::connectivity::okxrelay | a datagram from a sender other than the relay | degraded | from, relays | Datagrams from an address `from` does not list are dropped and counted `foreign`. Once per process. When they are the relay's own, the feed never comes up | the relay sending from a port other than the one listed, or a second sender on the port | `from` against `relays`; the relay's send port | crates/connectivity/src/okx_relay/source.rs:518 |
| okx-relay-heard | info | pgd::connectivity::okxrelay | the relay is heard | benign | from, okx_up, sent | A relay's first heartbeat since it was last silent. `okx_up=false` means the relay is up and its OKX connection is not, so the feed stays `Down` | boot, or a relay back after a silence | okx-feed-up when `okx_up` is true | crates/connectivity/src/okx_relay/source.rs:552 |
| okx-feed-up | info | pgd::connectivity::okxrelay | the relay's OKX feed is up; up | edge | instruments | The feed is `Up`: a relay's heartbeat says its OKX connection is up. Every instrument counts as unheard until its first frame passes; okx-no-frame names the ones still unheard 30 s later | boot, or recovery from okx-feed-down | the engine's `connectivity source moved` with `source=OkxRelay` | crates/connectivity/src/okx_relay/source.rs:672 |
| okx-feed-down | warn | pgd::connectivity::okxrelay | the relay's feed dropped; down | degraded | reason, heard_ago_ms | The feed is `Down` and every book's chain starts afresh. `reason`: `the relay sent no heartbeat within the silence` (no beat for `silent_after_ms`, 3 s by default), `the relay reports its OKX connection down`, or `the relay's socket failed`. Places and amends on the instruments it feeds are refused `FeedDown` unless the block is optional | the relay process or its host, the path between, or OKX under the relay | the relay's own log for the time; `heard_ago_ms`; eng-conn-down-page one dwell later | crates/connectivity/src/okx_relay/source.rs:688 |
| okx-relay-silent | info | pgd::connectivity::okxrelay | the relay went silent | benign | from, silent_after_ms | A relay already down sent no heartbeat within the silence; it is no longer heard | the relay process stopped | okx-relay-heard when it returns | crates/connectivity/src/okx_relay/source.rs:408 |
| okx-relay-dropped | warn | pgd::connectivity::okxrelay | the relay dropped; the other keeps the feed up | degraded | from, reason | With two relays, one went down while the other holds the feed up; its `session_state` reads down | as okx-feed-down, for that relay alone | that relay's host; okx-relay-beside when it returns | crates/connectivity/src/okx_relay/source.rs:631 |
| okx-relay-beside | info | pgd::connectivity::okxrelay | the relay's OKX feed is up beside the other's | benign | from | With two relays, the second came up while the feed was already up | recovery of one relay | none | crates/connectivity/src/okx_relay/source.rs:625 |
| okx-relay-restarted | info | pgd::connectivity::okxrelay | the relay's sent count went back | benign | from, sent | The relay's heartbeat count went back: the relay process restarted, and its loss count starts again | a relay restart | the relay's own log | crates/connectivity/src/okx_relay/source.rs:573 |
| okx-relay-lost | warn | pgd::connectivity::okxrelay | frames the relay sent never arrived | degraded | from, lost, lost_total | The relay's heartbeat says it sent more than was read. The loss names no instrument, so every book is marked gapped until its next tob. One line per 10 s episode | the socket's receive buffer overflowing (most often), or the network | `recv_buffer_granted` on okx-listening; the duty's core; `pgd_md_anomalies_total{kind="relay_lost"}` | crates/connectivity/src/okx_relay/source.rs:592 |
| okx-trades-lost | warn | pgd::connectivity::okxrelay | trades lost on the relay | degraded | symbol, lost, trade_id | The trade chain stepped further than the frame's fill count: `lost` trades never arrived. The instrument is marked gapped. One line per instrument per 10 s episode | as okx-relay-lost | `pgd_md_anomalies_total{kind="trades_lost"}`; okx-relay-lost near it | crates/connectivity/src/okx_relay/feed.rs:619 |
| okx-seq-restart | warn | pgd::connectivity::okxrelay | the instrument's sequence went back and stayed back | degraded | symbol, seq, run | One relay: eight frames in a row behind the instrument's sequence were taken as OKX restarting `seqId`; the chain starts from the eighth | OKX maintenance; a relay replaying old frames looks the same | the time against OKX's maintenance window; `pgd_md_anomalies_total{kind="seq_resets"}` | crates/connectivity/src/okx_relay/feed.rs:490 |
| okx-id-restart | warn | pgd::connectivity::okxrelay | an id went back with a later OKX stamp | degraded | symbol, id, trade | Two relays: a lower id carrying a later OKX stamp was taken as OKX restarting that channel (`trade=true` for the trade channel, else the tob) | OKX maintenance | as okx-seq-restart | crates/connectivity/src/okx_relay/feed.rs:454 |
| okx-off-grid | warn | pgd::connectivity::okxrelay | a tob off the instrument's grid | degraded | symbol, bid_px, bid_sz, ask_px, ask_sz, px_exp, sz_exp, tick, lot | A tob whose price or size misses the document's tick or lot is dropped whole and the instrument gapped. Once per instrument, then `off_grid` is counted | the document's `tick` or `lot` not OKX's `tickSz` or `lotSz` | the mantissas and exponents against `tick` and `lot`; `pgd_md_skipped_total{reason="off_grid"}` | crates/connectivity/src/okx_relay/feed.rs:529 |
| okx-no-frame | warn | pgd::connectivity::okxrelay | no frame since the feed came up | degraded | symbol, inst_id_code, inst | 30 s after the feed came up, an instrument has had no frame. One line per such instrument, once per up | the relay does not subscribe that instrument, or `inst_id_code` is wrong | the relay's subscribed list against the block's `instruments`; `pgd_md_books_unheard` | crates/connectivity/src/okx_relay/source.rs:737 |

## Healthy sequences

**A source coming up at boot** (target `pgd::connectivity::okxrelay`):

1. `frames naming an instrument the document does not hold are dropped,
   each at trace`, when the source is built.
2. `listening for the relay`, on the first slice.
3. `the relay is heard` with `okx_up=true`, once per relay.
4. `the relay's OKX feed is up; up`.
5. The engine's `connectivity source moved` with `source=OkxRelay` and
   `liveness=Up`.

**A relay restart, one relay:** `the relay's feed dropped; down` with
`reason=the relay sent no heartbeat within the silence`; the engine's
`connectivity source moved` to `Down`; `the relay is heard`; `the relay's
sent count went back: it restarted; loss is counted afresh`; `the relay's
OKX feed is up; up`; `connectivity source moved` with `liveness=Up`. If the
relay is gone longer than the dwell, the engine pages `connectivity_down`
and stops.

## Silent at info

| Condition | Evidence that shows it |
| --- | --- |
| frames dropped as stale, duplicate, malformed or of an unread template | `pgd_md_anomalies_total` by kind; trace lines |
| one relay of two always second | `pgd_md_session_frames_total` by `session` and `outcome`: a relay never `first` is the slower path, not a fault |
| an instrument OKX is quiet on | it reads `Up` with the rest; only its last update time (`debug.bookdump` field `ts`) shows it |
| OKX's connection under a living relay dead, before the relay notices | nothing for up to the relay's own data timeout; then okx-feed-down with `reason=the relay reports its OKX connection down` |
| every book frozen while the feed reads up | with two relays, `pgd_md_session_frames_total` with `outcome="first"` moving on neither; with one relay that series is not installed and no series shows it, only each book's last update time (`debug.bookdump` field `ts`) |
| places and amends refused because the feed is down | `pgd_orders_refused_total` with `reason="FeedDown"`; at `pgd::engine::oms=trace`, `refused before the chain` |

## Said once

Per process: okx-foreign. Per instrument: okx-off-grid. Per 10 s episode:
okx-relay-lost (per relay), okx-trades-lost (per instrument). Per up:
okx-no-frame (per instrument).
