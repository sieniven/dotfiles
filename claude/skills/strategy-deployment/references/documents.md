# Documents and strategy directories

What a deployed node document must hold, what each strategy directory
carries, and how a strategy or a document is added. Checked against
strategy-deployment `c41d1ef` and engine-middleware 2.2.3; the document
schema itself is engine-middleware's `docs/STRATEGY.md` under
"Configuration", and a venue's block is that venue's skill.

## Contents

- [A strategy directory](#a-strategy-directory)
- [What a deployed document holds](#what-a-deployed-document-holds)
- [Before `dry_run: false`](#before-dry_run-false)
- [The strategies](#the-strategies)
- [Adding a strategy](#adding-a-strategy)
- [Bringing a document across](#bringing-a-document-across)

## A strategy directory

```
strategy/<strategy>/
  node.example.yaml   the model for node.yaml, committed
  node.yaml           the live document, committed with the files it reads
  .env.example        every variable the documents read, all blank, committed
  .env                the values: git-ignored, never read by an agent
  examples/<name>/    whole example documents, each with the files it reads
```

A document holds no secret, only the names of the variables that do, so
`node.yaml` is committed and reviewed like code. The tests hold each
directory to this: every YAML file with a top-level `engine:` or `node:`
loads through the launcher, every `!env` name it reads is in
`.env.example`, every value there is blank, and `NODE_BIN` is present.

## What a deployed document holds

| Key | What deployment needs of it |
| --- | --- |
| `engine.dry_run` | `true` in every example. `false` is one of the two keys to live trading and is the operator's edit |
| `engine.profile` | `shared`, or `!dedicated { engine: N, connectivity: [N, ...] }`. Under `!dedicated` every configured source needs its `core`, each a core `connectivity` lists; under `shared` none may be set |
| `engine.instruments[].risk` | `price_band_ticks` and a per-order cap on every traded instrument once `dry_run` is false; the build refuses without them, so a dry boot catches it |
| `node.instance_name` | the label on every metric and the prefix on every alert: one per node across the fleet |
| `node.control` | absent means nobody can send `node.start`, and the launch is refused without `--start`. A loopback bind may run without a token; a routable bind refuses to start without one (`token: !env PGD_CONTROL_TOKEN`) |
| `node.metrics.exporter` | Prometheus text, port 9464 by default, no auth: bind it to loopback unless a scraper needs it |
| `node.alerts` | `enabled: true` needs `bot_token`, `chat_id` and `message_thread_id` |
| `node.store.dir` | under the tmpfs mount (`/var/lib/pgd` by default); created by `just store-init`, never by a boot |
| `node.log` | merged with `RUST_LOG`, the most verbose level winning per target |
| `node.connectivity.<venue>` | the venue's own block: its skill and `docs/venues/` in engine-middleware |
| every address, account id, token | `!env NAME`, never a literal; `!literal` is for development and tests |

Relative paths in a document resolve against the document's own directory,
because the launcher execs the node from there. Two nodes on one host need
their own `instance_name`, control port, exporter port and store directory,
and may not name the same pinned core.

The cores a `!dedicated` profile names are a host decision: `just cores`
prints the list to isolate with the SMT siblings, and choosing them (which
physical cores, what stays housekeeping, what the siblings do) is
`linux-cpu-isolation`. A dry boot prints one placement line per pinned
thread under `pgd::engine::state`, so the layout is read before a launch;
it pins nothing itself.

## Before `dry_run: false`

A checklist for the review of a live document. Each line is a question for
the operator, not an edit to make unasked.

1. The document is the strategy repository's own at a named commit, and the
   binary in `NODE_BIN` was built from the same commit.
2. `just dry-boot` passes with `dry_run: false` written, so the risk bounds
   the build requires are present on every traded instrument.
3. Every instrument's `tick`, `lot` and `multiplier` are the venue's, as
   decimal text.
4. The accounts are the ones meant, each a different venue account.
5. `node.store.dir` exists and `just store-init` has run since the last
   reboot.
6. `node.alerts` is on and reaches the desk's channel, and the exporter is
   scraped: a tripped kill switch shows only in a metric.
7. The control token is set if the bind is routable.
8. `just preflight` prints the launch summary with `dry_run  false`, the
   expected profile and mask, and the expected binary sha256.
9. The strategy's own block passes the strategy's validation (the strategy
   repository's documents say what a live document needs).
10. Who sends `just start`, and when.

## The strategies

| Directory | Runs | Venues | Notes |
| --- | --- | --- | --- |
| `strategy-mm-bitget` | strategy-mm-exchange, making on Bitget | CryptoStruct sources, Databento | examples `mock`, `deploy`, `prod` |
| `strategy-mm-mena` | strategy-mm-exchange, making on MENA | the same | holds the same files as `strategy-mm-bitget`, name substituted, until the venue has a document of its own; a test holds the two equal |
| `strategy-mm-apex` | strategy-mm-apex | APEX | `node.example.yaml` only; no `examples/` |

The maker's examples:

| Example | Shape | Needs |
| --- | --- | --- |
| `examples/mock/node.yaml` | the venue double, no coordinates, opens nothing real | `NODE_BIN` alone |
| `examples/prod/node.yaml` | one symbol, unpinned (`shared`), fair price from OKX | the CryptoStruct, Databento and alert variables |
| `examples/deploy/node.yaml` | the same node on four isolated cores (`!dedicated`), fair price from Binance | the same, and a host isolated for cores 1-4 |

The maker's third block is `hedger:`, which lists symbol files under
`symbols/` beside the document. The strategy's own `hedgerctl sync` brings
a running node to an edited symbol list; that tool and its effects are the
strategy repository's.

APEX specifics: `APEX_SDK_DIR` is an absolute path to the vendor's two
shared objects, Linux x86-64 only, and a session refuses a library version
it does not certify. Each session has a `flow_dir` that holds the venue's
resume position; the example puts both under `/var/lib/pgd`, which on the
default tmpfs mount survives a restart and not a reboot. A session with no
market-data topic receives nothing while looking healthy, so the boot
refuses an empty `APEX_MD_TOPIC`. Read `quant-trading-apex` before touching
the block.

One stale line at the stamped commit: a comment in
`strategy-mm-apex/node.example.yaml` writes the pinned profile as
`!dedicated { pins: [2, 3] }`. The engine and the launcher accept only
`{ engine: N, connectivity: [N, ...] }`, and the launcher refuses the
comment's form.

## Adding a strategy

1. Name the directory for what it runs, matching
   `^[A-Za-z0-9][A-Za-z0-9_-]*$`: it becomes the service name.
2. Bring `node.example.yaml` and any examples across from the strategy
   repository, with the files they read (symbol files and the like).
3. Write `.env.example`: every `!env` name any of the documents reads, plus
   `NODE_BIN`, each blank, each with a comment saying what it is and its
   format.
4. Add the row to the Strategies table in `README.md`.
5. Run the repository's gate. `tests/test_strategy.py` then holds the new
   directory to the rules above without being edited.
6. `node.yaml` is written from `node.example.yaml` when the deployment is
   decided, and committed. The `.env` is created on the host by the
   operator.

Never commit a `.env`, a `run/` record or a literal credential, and never
put a wrapper script in `NODE_BIN`: `term` refuses a pid that is not the
binary it launched.

## Bringing a document across

The YAML matches the strategy repository's byte for byte; only comments
change, to name the recipes here instead of the strategy repository's own.
The README's Strategies table names the source repository; its checkout
under `~/dev/strategy` may carry another name (the maker's examples match
`strategy-mm-maker` at `628fc4a`). A copy falls behind as its original moves on:
compare before relying on an example, and report each value that differs.
So a change to a value is made in the strategy repository first, reviewed
there, and then copied. State the source commit in the commit message
here. After copying:

- compare the YAML with comments stripped against the original;
- check `.env.example` still covers every `!env` name (the test does);
- for `strategy-mm-bitget`, make the same change in `strategy-mm-mena`
  while the two are held equal;
- ask whether the change reaches a running node's store (instruments,
  accounts, `order_slots`, sources): if it does, the restart needs a store
  carry (see runbooks).
