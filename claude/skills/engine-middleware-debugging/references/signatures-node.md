# Node process signatures

Lines the process shell writes: `pgd::node::*`, `pgd::control::server`,
`pgd::metrics::exporter`, `pgd::alert::delivery` and
`pgd::connectivity::recovery`. Also how a process death looks, the exit
codes, and the map from the series an operator alerts on to the log.

Same table rules as `signatures-engine.md`: one row per line, no pipe
character inside a cell.

## Contents

- Line format
- Signature table
- How a process death looks
- Exit codes
- Series to log map
- Healthy sequences
- Silent at info
- Said once

## Line format

`<UTC stamp>Z <LEVEL> <target>: <message> key=value ...`, on stderr.

- ANSI colour is on even when stderr is a file or a pipe; only a non-empty
  `NO_COLOR` turns it off. Strip it before any `grep` on a field.
- String fields are quoted (`binary="x"`); fields logged with `%`, such as
  `error=`, `location=` and `backtrace=`, are not, and may contain spaces
  and raw newlines.
- Every exit-1 line carries the whole cause chain in `error=`.
- The first line of a run is `starting engine` with `binary`, `version`
  and `middleware` (version and commit, such as `4.0.0-0123456789ab`).
  There is no pid on it.

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| node-starting-engine | info | pgd::node::boot | starting engine | edge | binary, version, middleware | First line of a run once logging is up; names the build | boot | if absent, a bare level such as `warn` is in the filter | crates/node/src/entry/mod.rs:143 |
| node-config-load-failed | error | pgd::node::boot | config load failed | fault | error | The document did not parse or validate; exit 1 before anything started | a YAML or key error, an unknown field, a bad `node.log` | the `error=` chain names the key; `--dry-boot` on the document | crates/node/src/entry/mod.rs:153 |
| node-conn-unresolved | error | pgd::node::boot | connectivity could not be resolved | fault | error | The instruments name a venue the document has no usable block for; exit 1 | a missing venue block | the document's `node.connectivity` | crates/node/src/entry/mod.rs:192 |
| node-conn-unbuilt | error | pgd::node::boot | connectivity could not be built | fault | error | A venue's builder refused its block; exit 1. An APEX library that will not load ends here | bad venue keys, a missing directory or library | the venue's page under docs/venues | crates/node/src/entry/mod.rs:198 |
| node-build-failed | error | pgd::node::boot | build failed | fault | error | The engine build refused the document: components, cores or profile; exit 1 | what the strategy requires against what is wired; the core map | `--dry-boot` | crates/node/src/entry/mod.rs:208 |
| node-launch-refused | error | pgd::node::boot | launch refused | fault | error | No control block and no `--start`: nothing could ever start the node; exit 1 | the document lacks `node.control` | the document | crates/node/src/entry/mod.rs:301 |
| node-launch-failed | error | pgd::node::boot | launch failed | fault | error | The launch failed: a store refused, a port could not be bound, a thread could not be pinned; exit 1. The node never traded | a store missing or mid-carry; a port already taken | the `error=` chain; `pgd-store verify` | crates/node/src/entry/mod.rs:319 |
| node-launch-spawn-guard | error | pgd::node::boot | launch failed after spawning; stopping what started | fault | duties | Threads had started when the launch failed; they are joined before the exit line | a pin or spawn failure partway | the `launch failed` line after it | crates/node/src/launcher.rs:505 |
| node-failed-to-start | error | pgd::node::boot | failed to start node | fault | error | `--start` could not hand the start to the engine; exit 1 | INFERRED: the engine wedged at boot | the heartbeat series | crates/node/src/entry/mod.rs:362 |
| node-start-live | warn | pgd::node::boot | the binary starts the node itself | benign | instruments | `--start` with dry run off: orders go out as soon as the venue is up, with no operator's start | a deployment choice | confirm it is intended | crates/node/src/entry/mod.rs:345 |
| node-ready-waits | info | pgd::node::boot | node is Ready and waits | edge | none | Launch finished; the node waits for `node.start`. Once per process | boot without `--start` | a `Ready -> Resuming` edge later | crates/node/src/entry/mod.rs:366 |
| node-engine-stopped-cleanly | info | pgd::node::boot | engine stopped cleanly | edge | ticks | The engine thread joined without error; exit 0. Also printed after a duty death | a stop or a signal | the lines before it; exit 0 is not proof of flat | crates/node/src/entry/mod.rs:376 |
| node-engine-failed | error | pgd::node::boot | engine failed | fault | error | The engine thread ended in error; exit 1, and `pgd_up` is left at its last value of 1, as a crash leaves it. `error=` says which: `engine thread terminated abnormally` is a panic, after which no cancel was sent and `on_stop` did not run, so orders rest at the venue; `the strategy's on_init failed` is the strategy refusing to run, before any start, with no order sent | a panic in a strategy callback or the loop; a strategy whose `on_init` returned an error | the `error=` chain; for a panic, the `panic` line before it and the venue's open orders | crates/node/src/entry/mod.rs:383 |
| node-panic | error | pgd::node::signal | panic | fault | panic, location, backtrace | The panic hook fired on some thread. The lines after it say which thread and what followed | a bug | node-engine-failed, node-duty-abnormal, or nothing (a sidecar task) | crates/node/src/entry/signal.rs:126 |
| node-duty-unasked | error | pgd::node::boot | connectivity duty ended without being asked to | fault | source | A venue's duty thread returned or unwound. Its source is set Fatal, a page is raised, and the node drains and exits, with code 0 | a panic or an early return in the venue module | the `panic` line before it; the venue's last lines | crates/node/src/launcher.rs:453 |
| node-duty-abnormal | error | pgd::node::boot | connectivity duty terminated abnormally | fault | duty | At the join, a duty thread had panicked | a duty panic | node-duty-unasked | crates/node/src/launcher.rs:742 |
| node-fault-evidence-missing | warn | pgd::node::signal | fault evidence not installed | degraded | error | The fault handler could not be installed; a fatal signal will leave no line | sigaction refused | none | crates/node/src/entry/signal.rs:98 |
| node-sig-shutdown | info | pgd::node::signal | shutdown signal: draining, then exiting | edge | none | The first SIGTERM or SIGINT asked for a drain and exit | a service stop | `Running -> Stopping` | crates/node/src/entry/signal.rs:65 |
| node-sig-repeat | warn | pgd::node::signal | shutdown already in progress | benign | none | Another signal during the drain; nothing escalates | an impatient supervisor | eng-drain-timeout | crates/node/src/entry/signal.rs:60 |
| node-sig-bridge-down | error | pgd::node::signal | signal bridge unavailable | degraded | error | No signal handler is installed: a SIGTERM, which is what a service stop sends, kills the process at once with no drain, and orders stay at the venue | resource limits at boot | stop the node with `node.stop` before any signal | crates/node/src/entry/signal.rs:23 |
| node-store-none | info | pgd::node::store | no store: the node is mirrored on the heap | degraded | none | No `node.store`, or a dry run. A restart starts with no orders, flat, with no marks or peaks | the document has no store | on a live node this is a finding: confirm it is intended | crates/node/src/store/mod.rs:127 |
| node-store-orders | info | pgd::node::store | order store attached | edge | path, sections, loaded, open, discarded | What the order store restored. `open` are orders still live; `discarded` were never acknowledged and never bound to a wire id before the last exit | boot | `discarded` above zero: the venue's open orders | crates/node/src/store/mod.rs:150 |
| node-store-behind | warn | pgd::node::store | slots read one publish behind their last | degraded | dir, streams, orders, positions, accounts, wallets, funding | Slots read one write stale, as a disk that lost writes leaves them; loaded as read | a power cut or host crash | `pgd-store verify`; the venue's statement after login | crates/node/src/store/mod.rs:198 |
| node-exporter-open | warn | pgd::node::sidecar | metrics exporter has no authentication | benign | addr | The exporter is bound beyond loopback | configuration | none | crates/node/src/sidecar.rs:229 |
| node-control-timeout | warn | pgd::control::server | control request exceeded its timeout | degraded | timeout_ms | A control request ran past its whole-request timeout. A stalled engine alone answers `engine_unreachable` at 2 s and logs nothing | INFERRED: the sidecar runtime stalled | `GET /health`; the heartbeat series | crates/control/src/server/http.rs:53 |
| node-control-stopped | error | pgd::control::server | control server stopped | degraded | error | The control server's loop failed. Trading is unaffected; the node can no longer be commanded over the wire | INFERRED: a listener error | a signal still drains it | crates/control/src/server/mod.rs:265 |
| node-scrape-read | info | pgd::metrics::exporter | a scrape read the stopped node | benign | held_ms | A clean stop's zero was scraped | a clean stop | none | crates/metrics/src/exporter.rs:92 |
| node-no-scrape | warn | pgd::metrics::exporter | no scrape read the stopped node within the linger | degraded | linger_ms | The clean stop's zero was never scraped, so a scraper reads the stop as a death: `pgd_up` absent with a last value of 1 | the linger shorter than the scrape interval | `node.metrics.exporter.linger_ms` | crates/metrics/src/exporter.rs:97 |
| node-alert-retry | warn | pgd::alert::delivery | alert delivery failed, retrying | degraded | transport, reason | A transient delivery failure; the queue holds, and drops follow if it fills | the network, the transport's rate limit | `pgd_alerts_total` by outcome | crates/alert/src/delivery/pump.rs:146 |
| node-alert-fatal | error | pgd::alert::delivery | alert delivery failed permanently, dropping | degraded | transport, reason | An alert was discarded for good: nobody was told | a bad token or chat | the `pgd::alert::alerts` line it would have carried | crates/alert/src/delivery/pump.rs:163 |
| node-recovery-not-up | warn | pgd::connectivity::recovery | recovery reported ready with the source not up | degraded | source | A venue said its recovery is ready while its liveness is not Up; the duty waits. Seen at the start of an outage | a leg dropped during or just before recovery | eng-source-moved; the venue's lines | crates/connectivity/src/duty.rs:130 |
| node-start-lost | warn | pgd::node::boot | engine finished before the start command landed | degraded | none | `--start` was sent after the engine loop had already ended; the exit line that follows decides the exit code | the engine ended in its first cycle, such as a failed `on_init` | node-engine-failed or node-engine-stopped-cleanly next | crates/node/src/entry/mod.rs:355 |
| node-sig-listen | error | pgd::node::signal | cannot listen for | degraded | error | The signal bridge returned. On SIGTERM's line no handler is installed, so a SIGTERM kills the process at once with no drain and orders stay at the venue; on SIGINT's line the SIGTERM handler is left with nobody reading it, so a SIGTERM may be swallowed with no drain at all | resource limits at boot | stop the node with `node.stop` before any signal | crates/node/src/entry/signal.rs:37 |
| node-sig-thread | error | pgd::node::signal | signal bridge thread could not be spawned | degraded | error | No signal bridge: a SIGTERM, which is what a service stop sends, kills the process at once with no drain, and orders stay at the venue | thread limits at boot | stop the node with `node.stop` before any signal | crates/node/src/entry/signal.rs:76 |
| node-control-unadopted | error | pgd::control::server | control server could not adopt its listener | degraded | none | The listener is dropped and the control port closed: a connect is refused, the node can never be commanded over the wire, and a node without `--start` can never start | the sidecar runtime refused the socket | a connect to the port is refused; a signal still drains it | crates/control/src/server/mod.rs:255 |
| node-exporter-stopped | error | pgd::metrics::exporter | metrics exporter stopped | degraded | error | The exporter's server failed; `/metrics` no longer answers, so every series goes absent and a scraper reads the node as gone while it trades | INFERRED: a listener error | the node's own log carries on; read state from the control plane | crates/metrics/src/exporter.rs:509 |

## How a process death looks

| Death | What stderr holds | What did not happen |
| --- | --- | --- |
| panic on the engine thread | a `panic` line under `pgd::node::signal` with `panic=`, `location=` and a multi-line `backtrace=`, then `engine failed` with `error=engine thread terminated abnormally: ...`; exit 1 | no stop edge, no cancel, no `on_stop`; orders rest at the venue |
| a strategy's `on_init` refusing | `engine failed` with `error=the strategy's on_init failed: ...`; exit 1 | no start, no order, no cancel: nothing was sent |
| panic on a venue's duty thread | the `panic` line, `connectivity duty ended without being asked to`, a page, then the ordinary drain and `engine stopped cleanly`; exit 0 | nothing skipped; but exit 0 hides that a thread died |
| fatal signal (`SIGSEGV`, `SIGBUS`, `SIGILL`, `SIGFPE`, `SIGABRT`) | one raw line, no stamp: `<binary> <version> pid <pid> fault: SIGSEGV at 0x<hex>`; the process then dies by that signal | no drain at all |
| `SIGKILL`, out-of-memory kill, host loss | nothing: the log ends on an ordinary line | no drain at all |

- The panic hook replaces the standard one, so `thread '...' panicked at`
  never appears in a node log. Release builds strip symbols: frames read
  `<unknown>`, and `location=` is still exact.
- The fault line is written with bare `write(2)` in pieces and can
  interleave with another line; match it unanchored on `pid <n> fault:`.
- A silent death is told from a clean stop by the series, not the log: a
  clean stop leaves `pgd_up` at 0 for one scrape, every other death,
  `engine failed` included, leaves its last value at 1 and then the
  series absent. A rule on `up == 0` misses the second; STRATEGY.md "What
  to watch" gives the expression that pages it. The kernel log and the
  supervisor's exit status (137 for a kill) say which kind.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | a clean join, also after a duty death; `--dry-boot`, `--init-store`, `--migrate-store` succeeding |
| 1 | every refusal and failure, a panic on the engine thread and a failed `on_init` included: one ERROR line under `pgd::node::boot` with `error=` says which |
| 2 | a command-line usage error; a plain `error:` and `Usage:` text, not a log line |
| 128 + signal | a fatal signal (fault line) or a kill (nothing) |

Exit-1 messages beyond the table rows: `strategy methods refused`, `store
init failed`, `store carry failed`, `store carry refused`, `the store carry
could not be printed`, `live clock unavailable`.

## Series to log map

The workspace ships no dashboards and no alert rules: they belong to
whoever runs the Prometheus that scrapes the node. The series are declared
in `crates/metrics/src/registry.rs`, and
`crates/tests-e2e/tests/metrics_contract.rs` says which a node serves and
when. For each series an alert is usually built on, what to look for in
the node's stderr near the time it moved. A rule fires after its `for`,
so the event is earlier by that much.

| Series | Moves when | Look for in the log |
| --- | --- | --- |
| `pgd_up` absent with a last value of 1 | the node died other than by a clean stop | a death from the table above; or a clean stop whose zero nothing scraped (`no scrape read the stopped node`) |
| `pgd_up` at 0 | a clean stop | `shutdown signal`, `engine stopped cleanly`; also a duty death |
| `pgd_heartbeat_timestamp_seconds` stale | the engine loop stopped turning | a wedged loop logs nothing; sidecar lines may continue. If the process is gone, as a death |
| `pgd_clock_offset_seconds` | the node clock against the host's | eng-clock-step; otherwise metric only |
| `pgd_session_state` | a venue leg went down | the venue's login and drop lines; eng-source-moved; the connectivity pages |
| `pgd_order_rejects_total` | orders refused | the venue module's refusal lines; engine-side rejects are silent at info: read the `reason` label |
| `pgd_account_drift_alerts_total` | a position break was paged | eng-position-break |
| `pgd_wallet_drift_alerts_total` | a balance drift was raised | eng-balance-drift |
| `pgd_account_statements_skipped_total` | statements went unjudged | none: metric only. The drift check is blind while it rises |
| `pgd_wire_ids_collisions_total` | two programs share an id series | apex-id-series-refused; cs-ord-refused with `code=ORDER_ID_DUPLICATE` |
| `pgd_backpressure_episodes_total` | the engine's sends found a ring full | eng-egress-full |
| `pgd_book_gaps_total` | a book stopped being trusted | eng-book-gapped; the venue's feed-drop lines |
| `pgd_md_books_unheard` | an instrument has had no data since its feed came up | apex-book-unheard, cs-md-unheard, okx-no-frame, dbn-no-tick |
| `pgd_reconnects_total` | a leg came back | the venue's login and drop lines; eng-source-moved repeating |
| `pgd_callback_latency_seconds` | the strategy's handlers slowed | none: metric only. Then the strategy's callbacks and the thread's core (`low-latency-threading`) |
| `pgd_alerts_total` by outcome | alerts throttled, dropped or undelivered | node-alert-retry and node-alert-fatal; or no `telegram alert sink running` at boot |
| `pgd_md_anomalies_total` | feed anomalies: drops, chain breaks, a wedged agent, relay losses | the venue's market-data rows: cs-md-wedged, cs-md-drop, okx-relay-lost |
| `pgd_venue_refusals_total` | the venue module refused requests | cs-ord-refused and the per-reason CryptoStruct rows |

## Healthy sequences

**Boot with a store and every sidecar.** `starting engine`; the engine's
build lines; `stream store attached`, `order store attached`, `position
store attached`, `account store attached`, `wallet store attached`,
`funding store attached`; `metrics exporter listening`; `telegram alert
sink running`; `control server listening`; `control server running on`;
`node is Ready and waits`; then the venue's lines and the engine's
`connectivity source moved`.

**`--dry-boot`.** `starting engine`, the build lines, `dry-boot:
connectivity wired` once per source, `dry-boot: build ok, node is Ready`,
exit 0. No store, sidecar or signal line.

**A signal from Running.** `shutdown signal: draining, then exiting`;
`Running -> Stopping`; `the node stopped` with `cause=shutdown`;
`cancel_all: sweeping every open order in scope`; `Stopping -> Ready`;
`connectivity duty stopped` once per source; `a scrape read the stopped
node` where the exporter lingers; `engine stopped cleanly`.

## Silent at info

| Condition | Evidence that shows it |
| --- | --- |
| the node idles at Ready because nobody started it | no `Ready -> Resuming` after `node is Ready and waits`; `node.status` |
| the engine loop is wedged | nothing is logged; the heartbeat series is stale while `GET /health` still answers and commands return `engine_unreachable` |
| the log filter is quieter than info | no `starting engine` line at all |
| alerts raised with no sink to deliver them | no `telegram alert sink running` at boot; the alert lines are still in stderr |
| a clean stop a scraper will read as a death | no `a scrape read the stopped node` before `engine stopped cleanly` |
| a live node with no store | only the info line node-store-none |

## Said once

Once per process: node-starting-engine, node-ready-waits (a later return
to Ready shows only the edge), node-fault-evidence-missing,
node-sig-bridge-down, node-sig-listen, node-sig-thread,
node-control-unadopted, node-store-none, node-store-orders,
node-store-behind. Once per duty: node-duty-unasked. Once per change of a
source's word: node-recovery-not-up.
