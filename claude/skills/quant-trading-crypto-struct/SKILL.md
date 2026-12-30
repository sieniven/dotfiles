---
name: quant-trading-crypto-struct
description: >-
  The CryptoStruct venue's own facts, read against the vendor manuals under
  engine-middleware's manuals/cryptostruct/: the internal market-data adapter
  (SBE schema 1 version 6 over WebSocket or Unix socket, one feed per
  exchange) and the Trading Adapter (JSON frames, one per account, holding
  the exchange keys) that front Binance, Bybit, OKX, Gate.io and the perp
  DEXes — login answers, account statuses, order and fill ids, wallets,
  framing and the adapters' own clocks. Also the legacy stack trading on the
  same adapters today (the Python tradingenginecs engine and its StrategyBase
  callbacks, engine-backtesting parity, the Rust mm/hedger bot, money
  conventions). Use when working in the engine/, strategy/, monitor/ or
  system/ repos under ~/dev, or on anything naming the cryptostruct feature
  or a connectivity.cryptostruct block. engine-middleware's `cryptostruct`
  module as built is its docs/venues/CRYPTOSTRUCT.md.
---

# CryptoStruct venue and the platform on it

CryptoStruct is not an exchange: it is the pair of internal adapters every
crypto venue is reached through. This skill holds the vendor's side and the
legacy stack. engine-middleware's `cryptostruct` module as built — one source
per exchange, its document block, recovery, rate windows, the sim and running
against the adapters — is engine-middleware's `docs/venues/CRYPTOSTRUCT.md`,
in its checkout or in the cargo checkout a strategy repository pins, the only
description of it; read that first. Pinning is Linux-only, so a document
that pins a core is verified on a Linux dev box, the machine-local
`ssh-hosts` skill's, never on the Mac. Domain principles live in
`quant-trading`. Where a manual or that document disagrees with this skill,
the source wins: say so, and propose the fix to this skill with `/learn`.

## Manuals

| File under engine-middleware's `manuals/cryptostruct/` | Version | Read it for |
| --- | --- | --- |
| `trading-adapter-manual.pdf` | 2.137.1 | the Trading Adapter: endpoint, heartbeat, the order-entry protocol (ids, tracing, transactions, requests, the rate-limit error, events, an example flow), and wallet types and margin trading per exchange |
| `orderentry-specification.pdf` | 3.72.1 | the order-entry protocol on its own: order and fill ids, timestamps, tracing, transactions, requests, the internal rate-limit error, events |
| `marketdata-specification.pdf` | 3.79.0 | master data, subscribing, protocols and encodings, Unix domain sockets, SBE, capabilities, recorded files, the request and event protocol |
| `marketdata-sbe-schema.xml` | schema 1, version 6 | the SBE message schema |
| `trading-system-manual-4.52.0.pdf` | 4.52.0 | the whole platform: components, market data, the Strategy Server API and the SDK the legacy stack runs on |
| `APIs_CryptoStruct_112025.pdf` | 2025-11 | commercial and colocation points, no protocol |

The Trading Adapter manual carries the order-entry protocol as its section 2;
when it and the order-entry specification disagree, say which one you read.
The module's test copy of the schema,
`crates/connectivity/src/cryptostruct/testdata/marketdata-sbe-schema.xml` in
engine-middleware, matched the manual's byte for byte when the manuals were
added: a difference means one of them moved. The PDFs are Git LFS objects:
the cargo checkout a strategy repository pins holds only their pointer files,
so read them from a clone of engine-middleware, where
`git lfs pull --include='manuals/**'` fetches them. Read one page with
`pdftotext -f N -l N <file> -` or the Read tool's `pages`.

## The adapters

- **The market-data adapter (MDA)**: one connection per exchange feed, in
  SBE (schema 1, version 6, little-endian) over `ws://host:port/api/v6/sbe`
  or `unix:///path`. The login states an `organization` and an
  `applicationName`; admission is by address, so there is no secret. Topics
  are `depth`, `top_of_book`, `trades` and `mark_price`; a login lists the
  capabilities it serves per topic, each with its `eventIdType`, and deltas
  chain by event id. A subscription cannot limit depth. OKX's 400-level
  depth reaches 30–50 bps on ETH-USDT and far wider on a sparse swap, so a
  check that reads a resting order back from a book proves nothing beyond
  the depth the feed carries. A subscribe's
  `ERROR` is free text, so a transient cause cannot be told from a permanent
  one, nor a feed loss from a delisting.
- **The Trading Adapter (TA)**: one connection per account, in JSON text
  frames over `ws://host:3000/api/v2` or `unix:///path` (the reworked
  domain-socket codec, 2.24.0 or later, with
  `api.use_legacy_domain_socket_codec` unset). It greets with `welcome` and
  a `protocolVersion`, holds the exchange keys and takes an `accountId`
  alone. A login answer lists the account's open orders (omitting
  `PENDING_NEW`) and positions, and its `capabilities`: time-in-force and
  order-type lists, wallets, whether amends are allowed, `rateLimitLoad`
  keys (no exchange lists that capability). `accountStatus` moves between OK, `EXCHANGE_BUSY`, `BLOCKED`,
  `DISCONNECTED`, `BANNED`, `UNASSIGNED`, `MANUAL_SHUTDOWN` and
  `EMERGENCY_SHUTDOWN`; a minimal reconnect mode says orders absent from the
  message may be assumed gone. The normalised protocol has **no order, fill
  or position query**: a login or a status is the whole answer. The
  specification pushes positions only on a change, before the fill they
  contain; live, a push may follow its fill or precede it, and an idle
  account is restated every second or two (engine-middleware's
  `docs/venues/CRYPTOSTRUCT.md`). Its
  own clocks: `tentative_reject_timeout_s` (3), `account_login_timeout_s`
  (28), `unused_account_disconnect_delay_m`. It cancels a session's resting
  orders on client disconnect, best effort and scoped to the orders that
  connection's session placed; engine-middleware's
  `docs/venues/CRYPTOSTRUCT.md` records what live runs showed.
  Exchange-side timeouts (`HTTP_REQUEST_TIMEOUT`, `HTTP_REQUEST_FAILED`,
  `UNEXPECTED_RESPONSE`) mean it could not tell what the exchange did. It
  names an own order by `ownOrderId` (uuid) and `clientOrderId`, the
  exchange's by `exchangeOrderId`, takes batched requests (ten is Bybit's
  documented batch size; the adapter splits a batch past an exchange's cap
  and answers it over several `cancelResponse` messages), and names a
  `retryTimeNs` on an exchange's rate refusal (`RATE_LIMIT_EXCEEDED` or
  `RATE_LIMIT_BLOCKED_AFTER_EXCEEDED`): the earliest the limit may be back,
  reserving nothing. Its own limiter's `RATE_LIMIT_EXCEEDED` names none. Derivatives sit in exchange-specific
  wallets (`derivatives`, `inverse`, `cross_margin`…), the node document's
  to get right. To learn what a push carries, log a read-only `TaSession`
  from engine-middleware's `scripts/cs-judge.py` beside the node rather than
  infer it from the engine's log.
- **Framing**: on a `unix://` connection every message is prefixed by a
  big-endian `u32` whose top bit marks text; a `ws://` connection uses
  ordinary WebSocket frames. On both, order entry writes text and market data
  binary. TLS is not spoken (`wss://` is refused); it is terminated in front
  of the node.
- Historical data for engine-middleware is our own recorder's capture of the
  market-data adapters (`s3://pgd-marketdata/md/`), which its backtest
  replays.

Open questions for the venue and known gaps are the checkboxes of the
CryptoStruct roadmap issue in engine-middleware's GitHub issues; no document
and no skill carries that list.

## Legacy stack, trading today

The Python `tradingenginecs` engine is the centre of gravity: strategies
subclass `MarketStrategyBase` / `TradingStrategyBase` and override callbacks
(`on_orderbook`, `on_trades`, `on_top_of_book`, `on_mark_price`,
`on_funding_rate`, `on_order_update_view`, `on_position_update_view`); fills
arrive via `on_order_update_view`, and there is no `on_tick` or `on_fill`.
`engine-backtesting` runs the same strategies unchanged, deterministically.
The self-contained Rust mm/hedger bot (`strategy-exchange-mm-hedger-bot`)
has no strategy trait, a crash-and-restart failure model and load-bearing
`dry_run`, `reduceOnly` and max-notional checks. Everything is `Decimal`,
normalised to USDT, rounded at order send. Monitors codegen from
`MetricSpec`. The replacement is `engine-middleware`, whose `docs/STRATEGY.md`
copies the callback names so a port is a transcription with four
differences: fills as deltas, integer ticks and lots, `Option` for absence,
positions derived from own fills. strategy-market-maker is its own market maker on
engine-middleware, not that bot's port. The full facts, gaps and the porting
table are in
[references/legacy-python-stack.md](references/legacy-python-stack.md).
The backtester that runs these strategies on recorded data, its fill-model
defaults and the Tardis feeds are `quant-trading-backtesting`'s.

## References

| File | Read it when |
| --- | --- |
| [references/legacy-python-stack.md](references/legacy-python-stack.md) | Working in a `tradingenginecs` strategy, `engine-backtesting`, the Rust mm/hedger bot, or a monitor on the legacy stack; porting a strategy to the middleware |
| engine-middleware's `docs/venues/CRYPTOSTRUCT.md` | Anything about the `cryptostruct` module as built: sources, the document block and its defaults, threads, recovery, rate windows, the sim, running against the adapters |
| engine-middleware's `manuals/cryptostruct/` | Any adapter fact above that a change leans on: the request and event shapes, the wallet types per exchange, the SBE layout |
