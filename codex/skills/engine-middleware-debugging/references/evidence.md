# Evidence sources

Where each kind of evidence about a node lives, how to read it, and what
reading it costs a node that is trading. The model and the triage order
are in [../SKILL.md](../SKILL.md).

## Contents

- The log
- The log filter
- First-line alerts
- Metrics
- The control plane
- The store
- The document and the build
- What to ask an operator for

## The log

Every node writes `tracing` lines to stderr and nowhere else; the
deployment decides where stderr goes. A strategy repo's `just run`
copies it to `logs/<document>-<UTC start>.log`; a container deployment
has it in the container's log; a systemd unit has it in the journal,
where `journalctl --unit=<unit> --output=cat --no-pager` copies it. A
deployment repository's launcher may open each run with a summary of its
own (the document and binary it started); that line is the launcher's,
not the node's. A node run from `strategy-deployment` is a service named
for its strategy; see the `strategy-deployment` skill. Ask where, for the node in question, before assuming.

Every line has a target, `pgd::<crate>::<component>`:

| Target | Carries |
| --- | --- |
| `pgd::engine::state` | node edges, stops and causes, the drain, source moves, readiness |
| `pgd::engine::oms` | order records: what is sent, refused, adopted, lost, in doubt |
| `pgd::engine::risk` | kill-switch trips; gate decisions at debug |
| `pgd::engine::position` | fills, positions, balances, the venue's statements about them |
| `pgd::engine::book` | gaps; applies, tops and recovery at debug |
| `pgd::engine::store` | what a boot restored and refused |
| `pgd::engine::metrics` | series that did not resolve and so are absent |
| `pgd::connectivity::<venue>` | one per venue: `cryptostruct`, `okxrelay`, `apex`, `databento`, `mock` |
| `pgd::connectivity::recovery` | the recover handshake between a venue and the engine |
| `pgd::node::boot` | config load, build, launch, and every exit line |
| `pgd::node::sidecar` | control server, exporter and alert sink starting |
| `pgd::node::signal` | signals, the panic line, the fault handler's install |
| `pgd::node::store` | store files opened, created, carried |
| `pgd::control::server` | the control server's own health |
| `pgd::metrics::exporter` | the exporter, and the scrape of a stopped node |
| `pgd::alert::alerts` | every alert as raised, with `alert.key` and `alert.severity` |
| `pgd::alert::delivery` | delivery retries and drops |
| `pgd::backtest::*` | a backtest run (`docs/BACKTEST.md`): its driver, lake reads and replay; never in a live node's log |
| `strategy` | the strategy's own lines; their meaning is the strategy's |

Levels are a contract: `debug` is one line per decision, `trace` one line
per record. Production runs at `info`. A busy feed at `trace` writes
thousands of lines a second.

## The log filter

Three sources are merged per target, the most verbose winning: the
`--log` flag, the `RUST_LOG` variable and the document's `node.log`.

- A bare level in any of them replaces the `info` default, so a bare
  `warn` hides the state edges and the `starting engine` line itself.
- No source can quiet a target another source turned up.
- There is no runtime reload. A level change is a restart, and a restart
  is the operator's decision: it stops quoting and erases in-memory state.
- Narrow targets to ask for, in order of usefulness:
  `pgd::engine::oms=debug` (every order event and send),
  `pgd::engine::risk=debug` (every refusal and its gate),
  `pgd::engine::position=debug` (every statement judged),
  `pgd::engine::book=debug` (snapshot brackets and recovery),
  `pgd::connectivity::<venue>=debug` (session steps).
  Never ask for `trace` on a feed target on a live node.

## First-line alerts

Raised by the node itself, delivered to its alert channel, and written to
stderr under `pgd::alert::alerts` whether or not delivery worked. The
sink dedupes by key over a window and rate-limits, so the channel shows
fewer messages than the log has lines; the log is the complete record.

A key raised through the `page!` or `alert!` macros is the call site's
file and line, which changes between builds: match those on the message.

Unread or undelivered alerts are a finding. Check
`pgd::alert::delivery` and whether `telegram alert sink running` appears
at boot.

## Metrics

The exporter serves only series something has resolved: a series that is
absent was never created, and is not zero. `instance_name` is the one
label the exporter adds. `exchange` labels series about an instrument;
`source` labels series a venue module publishes about itself.

| Question | Series |
| --- | --- |
| is it up, did it stop cleanly | `pgd_up`, `pgd_heartbeat_timestamp_seconds`, `pgd_node_state`, `pgd_node_stops_total` |
| is the venue connected | `pgd_session_state`, `pgd_reconnects_total` |
| is it refused, and by whom | `pgd_order_rejects_total` by reason, `pgd_orders_refused_total` by reason (a down path or feed), `pgd_risk_gate_decisions_total` by gate, `pgd_venue_refusals_total` by reason |
| is the kill switch on | `pgd_risk_kill_switch` |
| does it agree with the venue | `pgd_account_drift_lots`, `pgd_account_drift_alerts_total`, `pgd_wallet_residual_units`, `pgd_account_statements_skipped_total`, `pgd_wallet_statements_skipped_total` |
| what is open | `pgd_open_orders`, `pgd_position_lots` |
| are the books good | `pgd_book_gaps_total`, `pgd_md_books_unheard`, `pgd_md_unstamped_total` |
| is it slow, and where | `pgd_receive_latency_seconds`, `pgd_send_latency_seconds`, `pgd_tick_to_trade_seconds`, `pgd_venue_round_trip_seconds`, `pgd_callback_latency_seconds`, `pgd_socket_wait_seconds`, `pgd_ring_depth` |
| is alerting working | `pgd_alerts_total` by outcome |

Series names move with the registry. Confirm one before quoting it, in
`crates/metrics/src/registry.rs` of the checkout at the node's version or
in the node's own `/metrics`. STRATEGY.md "What to watch" says how to read
the ones an operator reaches for first. The workspace ships no dashboards
and no alert rules: a rule that fired is the operator's own, and its
expression says which series it read.

The series an alert is usually built on, and what each means in the log,
are in [signatures-node.md](signatures-node.md) under "Series to log
map".

## The control plane

`POST /rpc` (JSON-RPC) and `GET /health` on the node's control port,
9009 by default; a bearer token unless bound to loopback with none set.
Every call on a live node is one named action that needs the operator's
agreement, whatever its tier.

| Tier | Methods | What it costs |
| --- | --- | --- |
| reads published state, never touches the engine | `GET /health`, `node.state`, `node.status`, `node.health` | nothing on the trading path; answers even when the engine is wedged |
| walks a published mirror on a side task | `orders.list`, `orders.get`, `orders.lookup`, `orders.summary`, `positions.list`, `positions.get`, `debug.omsdump` | a pass over every slot off the engine thread |
| runs on the engine thread | `debug.bookdump` | the engine copies its books between events: bounded, one in flight, up to the window's width on a sparse book |
| the strategy's own | `strategy.<method>` | the strategy's handler on the engine thread; may change strategy state. Not a read unless the strategy's own skill says so |
| changes the node | `node.start`, `node.stop`, `node.trip`, `node.clear`, `orders.drain` | never from a debugging session |

What each read answers:

- `node.status`: state, `dry_run`, `open_orders`, each source's legs and
  which are optional, `last_stop` with its cause and source, and `waiting`
  with the reason a node is held at `Resuming`. The single most useful
  call.
- `orders.summary`, `orders.list`: what is open and each order's state.
- `debug.omsdump`: per order, the request in flight, the intents
  (`cancel_wanted`, `doubtful`, `overdue`, `venue_holds`), the reject
  reason, and whether the venue holds it; per account, the position and
  its `alignment`.
- `debug.bookdump`: per book, `recovery` (`live`, `gapped`,
  `applying_snapshot`), the gap's reason and since when, the top, the last
  update time.

Reading the answers: a refusal by the node comes back as a `result`, not
an error. `engine_unreachable` (-32003) on a command while `/health`
answers means the engine loop is wedged or gone; `not_wired` (-32007)
means the method has nothing behind it on this node; ids are decimal
strings.

## The store

A node with `node.store.dir` keeps six files there: streams, orders,
positions, accounts, wallets, funding. `pgd-store` reads them once the
node has stopped (it takes a shared lock a running node refuses).

| Command | Writes | Use |
| --- | --- | --- |
| `just store dump <file>` (`--open` for open orders only) | no | every slot, one line each |
| `just store verify <file>` | no | header and every slot; exit 1 if any slot is lost or refused |
| `just store-forget <file> ...` | yes | marks open survivors cancelled. The operator's, never a debugger's |

The node's own `--init-store` and `--migrate-store --apply` also write;
`--migrate-store` alone is a dry run. Work on a copy of the store
directory, never on the original.

## The document and the build

- The document that was loaded: the path on the command line. Diff it
  against the last one that ran well; reordered instruments or accounts
  break the store's slot ownership.
- The build: `binary`, `version` and `middleware` on `starting engine`.
  The commit in `middleware` is the checkout to read. A strategy repo pins
  the middleware by tag in its `Cargo.toml` and `Cargo.lock`.
- The same build on every host: compare the banner line across instances.
  One instance on another commit is a finding before any theory.

## What to ask an operator for

When evidence is missing, ask for it exactly, read-only:

- the node's stderr for the window, complete from its `starting engine`
  line, with the previous run's tail
- the supervisor's record of the exit: status, signal, time
- the kernel log around the time, for an out-of-memory kill
- `node.status` and `orders.summary` as they are now
- the series for the window from whoever scrapes the node, or the raw
  `/metrics`
- the venue's own open orders and fills for the account and window
- the document as deployed, and the image or commit deployed
