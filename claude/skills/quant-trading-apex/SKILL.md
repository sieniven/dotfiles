---
name: quant-trading-apex
description: >-
  The APEX venue's own facts (Asia Pacific Exchange), read against the vendor
  manuals under engine-middleware's manuals/apex/: its CTP-style C++ SDK
  (TraderAPI and MdUserAPI, two sessions with two logins and flow
  directories, name servers, topics and resume types, 12-char local ids
  compared as text, GFD/FAK/FOK/market, modify as absolute price plus signed
  volume, error codes, conformance cases), its data centres and UAT
  behaviour, the venue's own answers, and where the manuals and the module
  disagree. Use when working in crates/connectivity/src/apex or
  crates/apex-sys of engine-middleware, in a strategy or monitor repo that
  names the apex feature or a connectivity.apex block, on an APEX UAT or
  production run, or with the vendor SDK and documents under
  ~/dev/apex/connectivity. engine-middleware's `apex` module as built is its
  docs/venues/APEX.md.
---

# APEX venue

The vendor's side of APEX, so the foreign boundary is read against APEX's own
documents rather than memory. engine-middleware's `apex` module as built —
how it keeps the connectivity contract, its document keys, its recipes and
its live-safety rules — is engine-middleware's `docs/venues/APEX.md`, in its
checkout or in the cargo checkout a strategy repository pins, the only
description of it; read that first. Domain principles live in
`quant-trading`. Where a manual or that document disagrees with this skill,
the source wins: say so, and propose the fix to this skill with `/learn`.

## Manuals

engine-middleware's `manuals/apex/` holds three releases of one API, each a
strict superset of the one before; its `lib/apex/README.md` lists what
changed between them. The same PDFs sit under `~/dev/apex/connectivity/*/doc`
where that directory exists.

| Set | Release | Documents |
| --- | --- | --- |
| `PerpertualContracts/` | qte 1.3.1, the SDK engine-middleware vendors in `lib/apex` | TradeAPI v1.07 and v1.08, MdUserAPI v1.02, Development Guide v1.4, Conformance v1.14 and v1.15 |
| `SpreadTrading/` | 1.3.0 | TradeAPI v1.06, MdUserAPI v1.02, Development Guide v1.4, Conformance v1.13 |
| `Trading/` | 1.2.6 | TradeAPI v1.05, MdUserAPI v1.01, Development Guide v1.3, Conformance v1.10 |
| `Connectivity to APEX (Combined).pdf` | — | data centres, network providers, source NAT, failover |

Cite the `PerpertualContracts/` set unless the question is about an older
release; `references/vendor-api.md` uses TA = TradeAPI v1.08, MD = MdUserAPI
v1.02, DG = Development Guide v1.4, CF = Conformance v1.15 and CB = the Combined
deck, with page numbers. The PDFs are Git LFS objects: where a clone holds only
pointer files, `git lfs pull --include='manuals/**'` fetches them. Read one page
with `pdftotext -f N -l N <file> -` or the Read tool's `pages`. The session
structure is in DG p.6–7 and CF 3.6.11: night orders carry into the trading
day's morning and afternoon, and the end-of-day cycle deletes the rest; no
manual gives clock times.

## The venue in one paragraph

A Singapore derivatives exchange (gold perpetuals `AUP1`, `AUP10`, `AUP100`
on UAT) reached through FTD/CTP-style C++ libraries rather than a wire
protocol: there is nothing to encode, every request is a foreign call and
every reply a callback on a thread the library owns. Order entry
(`libapextraderapi.so`) and market data (`libapexmduserapi.so`) are separate
libraries with separate logins and separate flow directories, and streaming
quotes cannot be had from the order-entry session. Gateways are registered
as **name servers**, never as a front: a front takes priority, silently
defeats failover, and the venue deprecates it. Vocabulary: member =
participant, seat = user, client id = account; the seat is the unit the
per-second send quota is counted against, and one seat trades several
clients. The libraries are Linux x86-64 ELF against glibc and GNU libstdc++,
so on a Mac everything that loads them runs in the `linux/amd64` container,
emulated on Apple silicon — fine for "does it work", worthless for "how
fast". Natively, they load on a Linux x86-64 dev box: where this machine has
one, the machine-local `ssh-hosts` skill names it and its APEX steps. Two
data centres in Singapore, Equinix SG3 primary and Singtel KC2 for DR;
production has four name servers, two primary and two DR.

## Beyond the manuals

No manual covers these. The venue answered the first group directly in
October 2026:

- A `NET` position row is signed; the seat has only ever answered flat.
- `IsAutoSuspend` is suspend-on-disconnect: after a re-login the seat
  re-activates or deletes each suspended order.
- Market data is topic 111, `scope: single`.
- The orders query filters on `InsertTime`.
- Amend is unsupported in production, whatever TradeAPI v1.08 and the
  conformance document say about `AF_Modify`.

Observed on UAT:

- UAT quotes nothing: every instrument reads the absent sentinel on both
  sides.
- The UAT clock runs about 35 s slow and keeps drifting.
- An order flagged `IsAutoSuspend` stayed queueing through a session closed
  without a logout and a login ten seconds later.

## Rules when changing the module

- Never link the libraries, never register a front, never share a flow
  directory between sessions; `build` opens no socket, the first slice does.
- `dry_run` first on every kind of request; the rate token before the id;
  places and amends stop at the cancel reserve, and cancels may spend it.
- Date a venue row from its own fields and the document's hours, never from
  receipt on the node's clock: a row replayed after an outage or by the
  orders query must stamp exactly as it did live.
- Every id across the seam is a `NonZeroU64` under a restart-stable mapping;
  a wire id is bound before the send and resolvable after a terminal.
- A callback never waits, never allocates in steady state, and never logs
  per record at `debug`. Market data is decoded on the arriving thread.
- `Down` at the first sign, `Fatal` only when the source cannot recover
  alone. Order entry says `Up` only once its ladder has settled with
  positions stated, whatever the feed reads; the feed says `Up` only on an
  accepted market-data login; recovery returns `Ready` only with both.
- Read a run with `--nocapture`: the venue's error code appears only in the
  log, and `pgd_apex_sys::lookup` holds the table. On this machine the
  test-running rules in `~/.claude/CLAUDE.local.md` and the repo's own
  `CLAUDE.local.md` decide how a test binary may run, and a refused binary is
  unverified, not failing.
- A change in described behaviour changes `docs/venues/APEX.md` in the same
  PR; open work and questions for the venue are checkboxes in the venue's
  roadmap issue on GitHub, never a list in a document or in this skill.

## References

| File | Read it when |
| --- | --- |
| [references/vendor-api.md](references/vendor-api.md) | Touching the foreign boundary or a callback; mapping an error code; reading a conformance case; the login, query, topic and resume semantics; the network and DR facts; where the manuals and the module disagree (its closing table) |
| engine-middleware's `docs/venues/APEX.md` | Anything about the `apex` module as built: the document block and its keys, threads, status mapping, recovery, the rate budget, the recipes and the live-safety facts |
| engine-middleware's `manuals/apex/` | A fact the reference marks UNCONFIRMED, a page it does not cite, or an older release |
