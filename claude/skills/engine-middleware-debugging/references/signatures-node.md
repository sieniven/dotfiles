# Node process signatures

Lines the process shell writes: `pgd::node::*`, `pgd::control::server`,
`pgd::metrics::exporter`, `pgd::alert::delivery`,
`pgd::connectivity::recovery`, and the heads of the recorder and monitor
nodes. Also how a process death looks, the exit codes, and the map from
each fleet alert rule to the log. Stamped at engine-middleware `62003990`
(2.2.2).

Same table rules as `signatures-engine.md`: one row per line, no pipe
character inside a cell.

## Contents

- Line format
- Signature table
- How a process death looks
- Exit codes
- Alert rule to log map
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
  and `middleware` (version and commit, such as `2.2.2-6200399018b8`).
  There is no pid on it.

## Signature table

| id | level | target | match | class | fields | means | usual cause | next check | at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| node-starting-engine | info | pgd::node::boot | starting engine | edge | binary, version, middleware | First line of a run once logging is up; names the build | boot | if absent, a bare level such as `warn` is in the filter | crates/node/src/entry/mod.rs:142 |
| node-config-load-failed | error | pgd::node::boot | config load failed | fault | error | The document did not parse or validate; exit 1 before anything started | a YAML or key error, an unknown field, a bad `node.log` | the `error=` chain names the key; `--dry-boot` on the document | crates/node/src/entry/mod.rs:152 |
| node-conn-unresolved | error | pgd::node::boot | connectivity could not be resolved | fault | error | The instruments name a venue the document has no usable block for; exit 1 | a missing venue block | the document's `node.connectivity` | crates/node/src/entry/mod.rs:191 |
| node-conn-unbuilt | error | pgd::node::boot | connectivity could not be built | fault | error | A venue's builder refused its block; exit 1. An APEX library that will not load ends here | bad venue keys, a missing directory or library | the venue's page under docs/venues | crates/node/src/entry/mod.rs:197 |
| node-build-failed | error | pgd::node::boot | build failed | fault | error | The engine build refused the document: components, cores or profile; exit 1 | what the strategy requires against what is wired; the core map | `--dry-boot` | crates/node/src/entry/mod.rs:207 |
| node-launch-refused | error | pgd::node::boot | launch refused | fault | error | No control block and no `--start`: nothing could ever start the node; exit 1 | the document lacks `node.control` | the document | crates/node/src/entry/mod.rs:300 |
| node-launch-failed | error | pgd::node::boot | launch failed | fault | error | The launch failed: a store refused, a port could not be bound, a thread could not be pinned; exit 1. The node never traded | a store missing or mid-carry; a port already taken | the `error=` chain; `pgd-store verify` | crates/node/src/entry/mod.rs:318 |
| node-launch-spawn-guard | error | pgd::node::boot | launch failed after spawning; stopping what started | fault | duties | Threads had started when the launch failed; they are joined before the exit line | a pin or spawn failure partway | the `launch failed` line after it | crates/node/src/launcher.rs:505 |
| node-failed-to-start | error | pgd::node::boot | failed to start node | fault | error | `--start` could not hand the start to the engine; exit 1 | INFERRED: the engine wedged at boot | the heartbeat series | crates/node/src/entry/mod.rs:361 |
| node-start-live | warn | pgd::node::boot | the binary starts the node itself | benign | instruments | `--start` with dry run off: orders go out as soon as the venue is up, with no operator's start | a deployment choice | confirm it is intended | crates/node/src/entry/mod.rs:344 |
| node-ready-waits | info | pgd::node::boot | node is Ready and waits | edge | none | Launch finished; the node waits for `node.start`. Once per process | boot without `--start` | a `Ready -> Resuming` edge later | crates/node/src/entry/mod.rs:365 |
| node-engine-stopped-cleanly | info | pgd::node::boot | engine stopped cleanly | edge | ticks | The engine thread joined without error; exit 0. Also printed after a duty death | a stop or a signal | the lines before it; exit 0 is not proof of flat | crates/node/src/entry/mod.rs:374 |
| node-engine-abnormal | error | pgd::node::boot | engine terminated abnormally | fault | error | The engine thread panicked; exit 1. No cancel was sent and `on_stop` did not run: orders rest at the venue | a panic in a strategy callback or the loop | the `panic` line before it; the venue's open orders | crates/node/src/entry/mod.rs:381 |
| node-panic | error | pgd::node::signal | panic | fault | panic, location, backtrace | The panic hook fired on some thread. The lines after it say which thread and what followed | a bug | node-engine-abnormal, node-duty-abnormal, or nothing (a sidecar task) | crates/node/src/entry/signal.rs:126 |
| node-duty-unasked | error | pgd::node::boot | connectivity duty ended without being asked to | fault | source | A venue's duty thread returned or unwound. Its source is set Fatal, a page is raised, and the node drains and exits, with code 0 | a panic or an early return in the venue module | the `panic` line before it; the venue's last lines | crates/node/src/launcher.rs:453 |
| node-duty-abnormal | error | pgd::node::boot | connectivity duty terminated abnormally | fault | duty | At the join, a duty thread had panicked | a duty panic | node-duty-unasked | crates/node/src/launcher.rs:737 |
| node-fault-evidence-missing | warn | pgd::node::signal | fault evidence not installed | degraded | error | The fault handler could not be installed; a fatal signal will leave no line | sigaction refused | none | crates/node/src/entry/signal.rs:98 |
| node-sig-shutdown | info | pgd::node::signal | shutdown signal: draining, then exiting | edge | none | The first SIGTERM or SIGINT asked for a drain and exit | a service stop | `Running -> Stopping` | crates/node/src/entry/signal.rs:65 |
| node-sig-repeat | warn | pgd::node::signal | shutdown already in progress | benign | none | Another signal during the drain; nothing escalates | an impatient supervisor | eng-drain-timeout | crates/node/src/entry/signal.rs:60 |
| node-sig-bridge-down | error | pgd::node::signal | signal bridge unavailable | degraded | error | SIGTERM will not drain this node; it keeps trading | resource limits at boot | stop it through `node.stop` | crates/node/src/entry/signal.rs:23 |
| node-store-none | info | pgd::node::store | no store: the node is mirrored on the heap | degraded | none | No `node.store`, or a dry run. A restart starts with no orders, flat, with no marks or peaks | the document has no store | on a live node this is a finding: confirm it is intended | crates/node/src/store/mod.rs:127 |
| node-store-orders | info | pgd::node::store | order store attached | edge | loaded, open, discarded | What the order store restored. `open` are orders still live; `discarded` were never acknowledged before the last exit | boot | `discarded` above zero: the venue's open orders | crates/node/src/store/mod.rs:150 |
| node-store-behind | warn | pgd::node::store | slots read one publish behind their last | degraded | dir, orders, positions | Slots read one write stale, as a disk that lost writes leaves them; loaded as read | a power cut or host crash | `pgd-store verify`; the venue's statement after login | crates/node/src/store/mod.rs:198 |
| node-exporter-open | warn | pgd::node::sidecar | metrics exporter has no authentication | benign | addr | The exporter is bound beyond loopback | configuration | none | crates/node/src/sidecar.rs:229 |
| node-control-timeout | warn | pgd::control::server | control request exceeded its timeout | degraded | timeout_ms | A control request ran past its whole-request timeout. A stalled engine alone answers `engine_unreachable` at 2 s and logs nothing | INFERRED: the sidecar runtime stalled | `GET /health`; the heartbeat series | crates/control/src/server/http.rs:53 |
| node-control-stopped | error | pgd::control::server | control server stopped | degraded | error | The control server's loop failed. Trading is unaffected; the node can no longer be commanded over the wire | INFERRED: a listener error | a signal still drains it | crates/control/src/server/mod.rs:265 |
| node-scrape-read | info | pgd::metrics::exporter | a scrape read the stopped node | benign | held_ms | A clean stop's zero was scraped | a clean stop | none | crates/metrics/src/exporter.rs:92 |
| node-no-scrape | warn | pgd::metrics::exporter | no scrape read the stopped node within the linger | degraded | linger_ms | The clean stop's zero was never scraped, so the fleet will page it as a vanish | the linger shorter than the scrape interval | `node.metrics.exporter.linger_ms` | crates/metrics/src/exporter.rs:97 |
| node-alert-retry | warn | pgd::alert::delivery | alert delivery failed, retrying | degraded | transport, reason | A transient delivery failure; the queue holds, and drops follow if it fills | the network, the transport's rate limit | `pgd_alerts_total` by outcome | crates/alert/src/delivery/pump.rs:146 |
| node-alert-fatal | error | pgd::alert::delivery | alert delivery failed permanently, dropping | degraded | transport, reason | An alert was discarded for good: nobody was told | a bad token or chat | the `pgd::alert::alerts` line it would have carried | crates/alert/src/delivery/pump.rs:163 |
| node-recovery-not-up | warn | pgd::connectivity::recovery | recovery reported ready with the source not up | degraded | source | A venue said its recovery is ready while its liveness is not Up; the duty waits. Seen at the start of an outage | a leg dropped during or just before recovery | eng-source-moved; the venue's lines | crates/connectivity/src/duty.rs:130 |
| node-rec-lane-full | error | pgd::recorder::journal | journal lane is full: the core ends | fault | seq | Recorder: the journal fell too far behind; exit 71 | the database slow or down | `a journal batch could not be written` | crates/recorder/src/recorder/mod.rs:275 |
| node-rec-batch-retry | error | pgd::recorder::journal | a journal batch could not be written | degraded | rows | Recorder: a batch failed and is retried; `the journal writes again` clears it | the database down | the database | crates/recorder/src/journal.rs:318 |
| node-rec-dead-letter | error | pgd::alert::alerts | key:recorder-journal-dead-letter | degraded | alert.key | Recorder: rows the database refused were set aside | a schema or row mismatch | the `dead_letters` table | crates/recorder/src/journal.rs:275 |
| node-core-panicked-71 | error | pgd::recorder::host | the core thread panicked; exiting 71 | fault | none | Recorder: its core died; exit 71. The monitor writes the same under `pgd::monitor::host` | a bug | the `panic` line before it | crates/recorder/src/host/launch.rs:207 |
| node-mon-poll-ended | warn | pgd::monitor::poll | poll session ended | degraded | account | Monitor: a poller's session dropped and it redials | the venue or the network | `poll failed` under `pgd::monitor::core` | crates/monitor/src/host/poll.rs:86 |

## How a process death looks

| Death | What stderr holds | What did not happen |
| --- | --- | --- |
| panic on the engine thread | a `panic` line under `pgd::node::signal` with `panic=`, `location=` and a multi-line `backtrace=`, then `engine terminated abnormally`; exit 1 | no stop edge, no cancel, no `on_stop`; orders rest at the venue |
| panic on a venue's duty thread | the `panic` line, `connectivity duty ended without being asked to`, a page, then the ordinary drain and `engine stopped cleanly`; exit 0 | nothing skipped; but exit 0 hides that a thread died |
| fatal signal (`SIGSEGV`, `SIGBUS`, `SIGILL`, `SIGFPE`, `SIGABRT`) | one raw line, no stamp: `<binary> <version> pid <pid> fault: SIGSEGV at 0x<hex>`; the process then dies by that signal | no drain at all |
| `SIGKILL`, out-of-memory kill, host loss | nothing: the log ends on an ordinary line | no drain at all |

- The panic hook replaces the standard one, so `thread '...' panicked at`
  never appears in a node log. Release builds strip symbols: frames read
  `<unknown>`, and `location=` is still exact.
- The fault line is written with bare `write(2)` in pieces and can
  interleave with another line; match it unanchored on `pid <n> fault:`.
  Only the trading node installs it: a recorder or monitor dies on a fatal
  signal without a line.
- A silent death is told from a clean stop by the fleet, not the log: a
  clean stop leaves `pgd_up` at 0 for one scrape (`PgdNodeStopped`, a
  warning), every other death leaves its last value at 1
  (`PgdNodeVanished`, a page). The kernel log and the supervisor's exit
  status (137 for a kill) say which kind.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | a clean join, also after a duty death; `--dry-boot`, `--init-store`, `--migrate-store` succeeding |
| 1 | every refusal and failure: one ERROR line under `pgd::node::boot` with `error=` says which |
| 2 | a command-line usage error; a plain `error:` and `Usage:` text, not a log line |
| 71 | recorder and monitor only: the core or journal thread ended unasked |
| 128 + signal | a fatal signal (fault line) or a kill (nothing) |

Exit-1 messages beyond the table rows: `strategy methods refused`, `store
init failed`, `store carry failed`, `store carry refused`, `the store carry
could not be printed`, `live clock unavailable`.

## Alert rule to log map

The rules are generated into `etc/prometheus/rules/alerts.yaml`. For each,
what to look for in the node's stderr near the time it fired. A rule fires
after its `for`, so the event is earlier by that much.

| Rule | Severity | Series | For | Look for in the log |
| --- | --- | --- | --- | --- |
| `PgdNodeVanished` | page | `pgd_up` | 2m | a death from the table above; or a clean stop whose zero nothing scraped (`no scrape read the stopped node`) |
| `PgdNodeStopped` | warn | `pgd_up` | 5m | `shutdown signal`, `engine stopped cleanly`; also a duty death |
| `PgdHeartbeatStale` | page | `pgd_heartbeat_timestamp_seconds` | 2m | a wedged loop logs nothing; sidecar lines may continue. If the process is gone, as vanished |
| `PgdClockOffset` | warn | `pgd_clock_offset_seconds` | 10m | eng-clock-step; otherwise metric only |
| `PgdSessionDown` | warn | `pgd_session_state` | 2m | the venue's login and drop lines; eng-source-moved; the connectivity pages |
| `PgdOrderRejectsElevated` | warn | `pgd_order_rejects_total` | 5m | the venue module's refusal lines; engine-side rejects are silent at info: read the `reason` label |
| `PgdAccountDrift` | page | `pgd_account_drift_alerts_total` | 10m | eng-position-break |
| `PgdWalletDrift` | warn | `pgd_wallet_drift_alerts_total` | 0m | eng-balance-drift |
| `PgdAccountStatementsSkipped` | warn | `pgd_account_statements_skipped_total` | 10m | none: metric only. The drift check is blind while it rises |
| `PgdWireIdCollision` | page | `pgd_wire_ids_collisions_total` | 0m | apex-id-series-refused; the CryptoStruct id rows |
| `PgdBackpressureEpisodes` | warn | `pgd_backpressure_episodes_total` | 5m | eng-egress-full |
| `PgdBookGaps` | warn | `pgd_book_gaps_total` | 10m | eng-book-gapped; the venue's feed-drop lines |
| `PgdBooksUnheard` | warn | `pgd_md_books_unheard` | 1m | apex-book-unheard; the CryptoStruct unheard row |
| `PgdReconnectsElevated` | warn | `pgd_reconnects_total` | 15m | the venue's login and drop lines; eng-source-moved repeating |
| `PgdCallbackLatencyHigh` | warn | `pgd_callback_latency_seconds` | 10m | none: metric only. Then `os-jitter-diagnosis` and the strategy's callbacks |
| `PgdAlertsDropped` | page | `pgd_alerts_total` | 5m | node-alert-retry before it; or no `telegram alert sink running` at boot |
| `PgdMarketDataThreadWedged` | page | `pgd_md_anomalies_total` | 1m | the CryptoStruct market-data agent rows |
| `PgdVenueRefusalsElevated` | warn | `pgd_venue_refusals_total` | 10m | the CryptoStruct per-reason refusal rows |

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

**Recorder.** `starting recorder`, `journal database open`, `source wired;
no egress` per source, `recorder launched`; at a stop `core stopped`,
`journal thread stopped`.

## Silent at info

| Condition | Evidence that shows it |
| --- | --- |
| the node idles at Ready because nobody started it | no `Ready -> Resuming` after `node is Ready and waits`; `node.status` |
| the engine loop is wedged | nothing is logged; the heartbeat series is stale while `GET /health` still answers and commands return `engine_unreachable` |
| the log filter is quieter than info | no `starting engine` line at all |
| alerts raised with no sink to deliver them | no `telegram alert sink running` at boot; the alert lines are still in stderr |
| a clean stop the fleet will page as a vanish | no `a scrape read the stopped node` before `engine stopped cleanly` |
| a live node with no store | only the info line node-store-none |

## Said once

Once per process: node-starting-engine, node-ready-waits (a later return
to Ready shows only the edge), node-fault-evidence-missing,
node-sig-bridge-down, node-store-none, node-store-orders,
node-store-behind. Once per duty: node-duty-unasked. Once per change of a
source's word: node-recovery-not-up.
