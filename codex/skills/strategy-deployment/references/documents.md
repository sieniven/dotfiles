# Documents and strategy directories

What a deployed node document must hold, what each strategy directory
carries, and how a strategy or a document is added. The document schema
itself is engine-middleware's `docs/STRATEGY.md` under "Configuration", and
a venue's block is that venue's page under `docs/venues/` there.

## Contents

- [A strategy directory](#a-strategy-directory)
- [What a deployed document holds](#what-a-deployed-document-holds)
- [Before a live document runs](#before-a-live-document-runs)
- [The strategies](#the-strategies)
- [Quote-wide windows](#quote-wide-windows)
- [Adding a strategy](#adding-a-strategy)
- [Bringing a document across](#bringing-a-document-across)

## A strategy directory

```
strategy/<strategy>/
  node.example.yaml   the model for node.yaml, committed
  node.yaml           the recipes' default document; none is committed
  node.yaml.<host>    a host's own document, committed; live configuration
  .env.example        every variable the documents read, all blank, committed
  .env                the values: git-ignored, never read by an agent
  quote-wide.json     a maker's windows, which its state file is made from
  examples/<name>/    whole example documents, each with the files it reads
  README.md           what the strategy's documents are, where they run
```

A directory holds what its strategy needs of these. A document holds no
secret, only the names of the variables that do, so every document is
committed and reviewed like code. The tests hold each directory to this:
every YAML file, and every `node.yaml.<host>`, with a top-level `engine:` or
`node:` loads through the launcher, every `!env` name it reads is in
`.env.example`, every value there is blank, and `NODE_BIN` is present. A
`quote-wide.json` sits beside a document and holds whole weeks, and no
document sets the windows itself.

A host document, `node.yaml.prod` or `node.yaml.uat`, is authored in this
repository and is what a host runs: the recipes name it
(`just run strategy-mm-mena node.yaml.prod`), or the host copies it to
`node.yaml`, the recipes' default, as `strategy/strategy-hedge-unwind/README.md`
has it. `.claude/settings.json` asks before an edit of a `.prod` document.

## What a deployed document holds

A document has `engine:` and `node:`, which are the middleware's, and the
strategy's own top-level blocks; an unknown key fails the boot.

| Key | What deployment needs of it |
| --- | --- |
| `engine.dry_run` | `true` in every example; `false` in every host document. `false` is one of the two keys to live trading and is the operator's edit |
| `engine.profile` | `shared`, or `!dedicated { engine: N, connectivity: [N, ...] }`. Under `!dedicated` every configured source needs its `core`, each a core `connectivity` lists; under `shared` none may be set |
| `engine.instruments[].risk` | `price_band_ticks` and `max_order_notional` on every traded instrument once `dry_run` is false; the build refuses without them, so a dry boot catches it |
| `engine.instruments`, `engine.accounts`, `engine.assets` | their order is part of the store once it is created; a change is carried (`store-migrate`), and `engine.assets` only grows at its end |
| `node.instance_name` | the label on every metric and the prefix on every alert: one per node across the fleet |
| `node.control` | absent means nobody can send `node.start`, and the launch is refused without `--start`. A loopback bind may run without a token; a routable bind, which no `bind` at all is, refuses to start without one (`token: !env PGD_CONTROL_TOKEN`) |
| `node.metrics.exporter` | Prometheus text, port 9464 by default, no auth: bind it to loopback unless a scraper needs it |
| `node.alerts` | `enabled: true` needs `bot_token`, `chat_id` and `message_thread_id` |
| `node.store.dir` | under the tmpfs mount (`/var/lib/pgd` by default); created by `just store-init`, never by a boot. A document with no `node.store` has no store: `store-migrate-dry`, `store-migrate`, `store-reinit` and `state-reinit` refuse it |
| `node.log` | merged with `RUST_LOG`, the most verbose level winning per target |
| `node.connectivity.<venue>` | the venue's own block: `docs/venues/` in engine-middleware |
| every credential, account id and venue coordinate | `!env NAME`, never a literal. The host documents give the OKX relay's `bind` and `from` addresses as `!literal`, which the launcher does not read as variables |

Relative paths in a document resolve against the document's own directory,
because the launcher execs the node from there. Two nodes on one host need
their own `instance_name`, control port, exporter port and store directory,
and may not name the same pinned core.

The cores a `!dedicated` profile names are a host decision: `just cores`
prints the list to isolate with the SMT siblings, and choosing them (which
physical cores, what stays housekeeping, what the siblings do) is
`linux-cpu-isolation`. A dry boot logs one placement line per pinned thread
under `pgd::engine::state`, so the layout is read before a launch; it pins
nothing itself.

## Before a live document runs

A checklist for the review of a document with `dry_run: false`. Each line
is a question for the operator, not an edit to make unasked.

1. The binary in `NODE_BIN` reads this document: a binary refuses a key it
   does not know and one it requires that is missing, and `just dry-boot`
   says which.
2. `just dry-boot` passes, so the risk bounds the build requires are present
   on every traded instrument.
3. Every instrument's `tick`, `lot` and `multiplier` are the venue's, as
   decimal text.
4. The accounts are the ones meant, each a different venue account, and no
   other program trades the same instruments on them.
5. Where the document sets `node.store`, the store matches it: `just store-init`
   has run since the last reboot, and `just store-migrate-dry` finds nothing to
   carry.
6. `node.alerts` is on and reaches the desk's channel, and the exporter is
   scraped: a tripped kill switch shows only in a metric.
7. The control token is set if the bind is routable.
8. `just preflight` prints the launch summary with `dry_run  false`, the
   expected profile and mask, and the expected binary sha256.
9. The strategy's own blocks pass the strategy's validation (the strategy
   repository's documents say what a live document needs).
10. Who sends `just start`, and when.

## The strategies

| Directory | Runs | Venues | Documents |
| --- | --- | --- | --- |
| `strategy-mm-bitget` | strategy-market-maker, making on Bitget | CryptoStruct sources, Databento | `node.example.yaml`; examples `mock`, `deploy`, `prod`; `no-quote.json`, no `quote-wide.json` |
| `strategy-mm-mena` | strategy-market-maker, making on HashKey MENA | CryptoStruct sources, the OKX relay | `node.yaml.prod`, `node.yaml.uat`, `quote-wide.json` |
| `strategy-mm-apex` | strategy-mm-apex | APEX | `node.example.yaml` only |
| `strategy-hedge-unwind` | strategy-mm-hedge-unwind's `unwind` node | CryptoStruct (HashKey MENA, OKX), the OKX relay | `node.yaml.prod`, `node.yaml.uat`, its `README.md`; no store |

The maker's examples:

| Example | Shape | Needs |
| --- | --- | --- |
| `examples/mock/node.yaml` | the venue double, no coordinates, opens nothing real | `NODE_BIN` alone |
| `examples/prod/node.yaml` | one symbol, unpinned (`shared`), fair price from OKX | the CryptoStruct, Databento and alert variables |
| `examples/deploy/node.yaml` | the same node on four isolated cores (`!dedicated`), fair price from Binance | the same, and a host isolated for cores 1-4 |

In the examples the maker's block is `hedger:`, which lists symbol files
under `symbols/` beside the document; the examples' comments say the
strategy's own `hedgerctl sync` brings a running node to an edited symbol
list. Beside the `deploy` and `prod` examples sits `no-quote.json`, and their
comments say `mm.state` is made from it, but the launcher looks only for
`quote-wide.json`: there `store-init` makes no state file and `state-reinit`
refuses. strategy-market-maker's README says a node with `node.store` that is not
a dry run does not boot without `mm.state`; both examples are dry runs.
`strategy-mm-mena`'s host documents carry the block as `strategy:`,
each symbol inline under `strategy.symbols`, with their quote-wide windows
in `quote-wide.json`.

`strategy-hedge-unwind`'s documents carry `strategy:`, `hedger:` and
`runaway:`. Prod's says `arm: true`; UAT's says `arm: false` and is armed at
run time. Its README asks for strat-monitor's watchdog for the host to be
disarmed before the node restarts, since the restart trips it. Every key is
documented in strategy-mm-hedge-unwind's README.

A node that reads the OKX relay asks for an 8 MB receive buffer, which the
host grants only when `net.core.rmem_max` is at least that: `README.md`
under "Receiving the market-data relay".

APEX specifics: `APEX_SDK_DIR` is an absolute path to the vendor's two
shared objects, Linux x86-64 only, and a session refuses a library version
it does not certify. Each session has a `flow_dir` that holds the venue's
resume position; the example puts both under `/var/lib/pgd`, which on the
default tmpfs mount survives a restart and not a reboot. A session with no
market-data topic receives nothing while looking healthy, so the boot
refuses an empty `APEX_MD_TOPIC`. engine-middleware's `docs/venues/` holds
the block; read `quant-trading-apex` before touching it.

## Quote-wide windows

A strategy-market-maker node keeps each symbol's quote-wide windows in its state
file, `mm.state` in `node.store.dir`. `quote-wide.json` beside the document is
what the file is made from: an object keyed by the symbol's name in the
document, each holding `quote_wide_utc` alone, which holds all seven days, `mon`
to `sun`, each a list of `HH:MM-HH:MM` windows in UTC. `README.md` under
"Quote-wide windows" gives the format and what a window does.

- `just store-init` makes the state file when it is not there, and leaves
  one that is; after a reboot empties the store, it makes both again.
- A week set over the control server
  (`just control <s> strategy set_quote_wide`) is the state file's alone: write
  it into `quote-wide.json` too, or the next file made from it goes back to the
  old week.
- `just state-reinit` makes the file afresh, losing each symbol's day start
  and every week set since.
- The windows are fixed UTC times: at each daylight-saving change of a
  market they follow, `quote-wide.json` is edited and each symbol's new week
  set over the control server.

## Adding a strategy

1. Name the directory for what it runs, matching
   `^[A-Za-z0-9][A-Za-z0-9_-]*$`: it becomes the service name.
2. Bring `node.example.yaml` and any examples across from the strategy
   repository, with the files they read (symbol files and the like), or
   write the host documents `node.yaml.<host>` here.
3. Write `.env.example`: every `!env` name any of the documents reads, plus
   `NODE_BIN`, each blank, each with a comment saying what it is and its
   format.
4. Add the row to the Strategies table in `README.md`.
5. Run the repository's gate. `tests/test_strategy.py` then holds the new
   directory to the rules above without being edited.
6. The `.env` is created on the host by the operator.

Never commit a `.env`, a `run/` record, a `logs/` file or a literal
credential, and never put a wrapper script in `NODE_BIN`: `term` refuses a
pid that is not the binary it launched.

## Bringing a document across

An example document is its strategy repository's: its YAML matches the
original byte for byte and only comments change, to name the recipes here
instead of the strategy repository's own. The README's Strategies table
names the source repository; its checkout under `~/dev/strategy` may carry
another name. A copy falls behind as its original moves on:
compare before relying on an example, and report each value that differs.
So a change to an example's value is made in the strategy repository first,
reviewed there, and then copied. State the source commit in the commit
message here. After copying:

- compare the YAML with comments stripped against the original;
- check `.env.example` still covers every `!env` name (the test does);
- ask whether the change reaches a running node's store (instruments,
  accounts, assets, `order_slots`, sources): if it does, the restart needs
  a store carry (see runbooks).

A host document is edited here, and `.claude/settings.json` asks before an
edit of a `.prod` one; the same store question applies to it.
