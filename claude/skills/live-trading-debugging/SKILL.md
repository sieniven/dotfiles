---
name: live-trading-debugging
description: Debugging a strategy or trading system that is live, or was when it failed. What comes before diagnosis (exposure, who decides to stop, preserving evidence before a restart), the read-only rule on trading hosts and how evidence is collected under it, the evidence ladder from alerts to the venue's own statement, a symptom taxonomy for trading (not quoting, stale or wrong quotes, rejects, stuck orders, unexpected position, PnL jump, disconnects, halts, crashes, latency), attribution across strategy, engine, venue adapter, venue, host, data and deployment, reconstructing one order's life across clocks, comparing instances for deployment drift, the excuses that make incidents worse, and the incident report. Routes to the system's own skill for what its logs mean. Use for any incident, page, anomaly or "why did it do that" on a running or recently stopped strategy, hedger, market maker, monitor or engine node, in production or UAT, and for writing the postmortem afterwards.
---

# Debugging live trading systems

An incident on something that holds orders and positions. The method of
finding a cause is `debugging`; reading its logs is `log-analysis`; the
trading rules it is supposed to keep are `quant-trading`. What a
particular system's lines mean belongs to that system's skill (see
Routing). This skill is what is different because the system is live.

## Rules that come first

1. **Exposure before cause.** The first answer owed is what the system
   has open and holds now, and whether it is still trading. Why it broke
   comes second.
2. **A person decides every action.** Stop, restart, cancel, flatten,
   trip, clear, redeploy, change a limit, change a log level: each is the
   operator's decision, stated to them as an option with its side effect.
   A debugging session takes none of them.
3. **Read-only on every host that trades.** Configs and logs only, by any
   route. No new tool installed or run there, no command that writes,
   starts or stops. A control or status call on a live process is one
   action, asked for by name.
4. **Evidence before restart.** A restart erases in-memory state and
   often the log position. If a restart is the right way to stop damage,
   it is still the operator's call; say what should be copied out first.
5. **The venue is the record.** What the system believes about its orders
   and position is a claim; the venue's statement is the fact.
6. **A fix under pressure is a second incident waiting.** No change goes
   to a live system on a guess. A rollback is a change too: say what it
   rolls back to and what that build does with the current state.

## The first five minutes

State these, with the source of each, before anything else:

| Question | Typical source |
| --- | --- |
| Is it still running, and trading? | process or container state, the system's status call, its last log line's age |
| What does it have open? | its own order list; then the venue's |
| What position does it hold, against what limit? | its status or monitor; then the venue's |
| Is it still sending? | order rate on the dashboard, the venue's order history |
| Is the hedge leg alive while the maker leg is not, or the reverse? | each leg's own state |
| Who else is affected? | the same strategy on other symbols, other strategies on the same venue or host |
| What can stop it, and what does each way leave behind? | the system's stop, its kill switch, the venue's cancel-all, cancel-on-disconnect |
| Is anyone already acting on it? | the alert channel, the operator |

If the answer to "what is open" is "unknown", say so first and say what
would make it known. Then offer the operator the options. Then diagnose.

## Collecting evidence under the read-only rule

- Reach the host by this machine's own route. Which host is which, and
  whether it is production, is the machine's `ssh-hosts` skill; the route
  is `~/.claude/scripts/remote.py HOST 'COMMAND'`, over ssh or AWS SSM as
  `~/.claude/local/remote-hosts` says (`--list` prints it). On a machine
  with ssh aliases, `ssh HOST 'COMMAND'` does the same.
- The bash guard passes a bounded read of configs and logs and asks the
  user for everything else, a status command such as `ps` or `systemctl
  status` included. The prompt is the permission: never reshape a command,
  or put it in a script, to avoid it.
- Size a log before reading it (`ls -l`): a node at debug level writes
  gigabytes a day. Take a bounded `tail -n`, or `journalctl` between two
  times.
- Pull, do not push: copy logs and configs off the host to a scratch
  directory named for the incident and work on the copies.
- Filter on the host only with read commands (`grep`, `tail`, `sed -n`,
  `journalctl`, `docker logs`), and bring back the result.
- Take the whole run: from the process's start-up banner to its last
  line, plus the end of the previous run.
- Record with every artefact: host, path, the time it was copied, and the
  clock it is stamped in.
- Subagents work on local paths. A log or config that is missing they may
  pull read-only to scratch; anything else (a control-plane read, a venue
  statement) they return as the exact read-only command for a person to run.
- Credentials, tokens and keys in a config or log are never copied into a
  report. Order ids and account names are evidence and stay.

## Evidence ladder

Cheapest and safest first; stop climbing when the question is answered.

1. **Alerts and pages**: what fired, when, and what did not fire that
   should have. An alert nobody read is a finding.
2. **Dashboards and metrics**: when the number first moved. This dates
   the incident better than the page does.
3. **The system's log**, digested (`log-analysis`), then the system's own
   signatures.
4. **Status and control reads** on the live process: one named call at a
   time, with the operator's agreement.
5. **Persistent state**: its store or database, on a copy.
6. **Monitors and recorders**: independent processes that watched the
   same account.
7. **The venue's own records**: orders, fills, positions, funding,
   announcements and status pages.
8. **The host**: kernel log, supervisor, resource graphs.
9. **The change record**: deploys, config edits, credential rotations,
   venue-side changes, in the hours before.

## Attribution

Decide which layer is at fault from evidence, and say what would move the
verdict to a neighbouring layer.

| Layer | Points here when | Discriminating evidence |
| --- | --- | --- |
| strategy logic | the engine did exactly what it was told | the strategy's decision lines against its inputs at that time |
| configuration | one instance or symbol differs from its siblings | a diff of the documents; the config as loaded, not as committed |
| deployment | behaviour changed at a deploy; instances disagree on version | the version banner per instance; image digests |
| engine or middleware | the strategy asked for one thing and something else was sent or booked | the engine's order and position records against the strategy's requests |
| venue adapter | the engine's view and the venue's differ after a reconnect, or one venue's sessions misbehave | the adapter's session lines; other venues unaffected |
| venue | every client of the venue saw it; the venue says so | other nodes on the venue; the venue's status; reject texts |
| market data | decisions were right for the book the strategy saw, and the book was wrong or stale | book age, gap markers, a second source for the same instrument |
| host or network | several unrelated processes on the host were hit together | kernel log, steal, disk, a link flap; `os-jitter-diagnosis` |
| reference data | prices or sizes off by a factor, rejected for tick or lot | the instrument definition against the venue's listing |

One instance alone suggests config, deployment or host. Every instance on
one venue suggests the venue or its adapter. Every instance everywhere
suggests a deploy or shared infrastructure.

## One order's life

For "what happened to this order" and most position questions:

1. Collect every id the order carries: the strategy's or engine's client
   id, the wire id sent to the venue, the venue's order id. Find where the
   log maps one to the next.
2. Lay out its events in order: decided, risk-checked, sent, acknowledged,
   each fill, each amend, cancel requested, cancel confirmed or refused,
   terminal.
3. Put each event on a named clock: the process's log stamp, the process's
   own monotonic stamps, the venue's event time. Do not subtract across
   clocks without saying so.
4. Mark the gaps: a send with no acknowledgement, a cancel with no answer,
   a fill after a cancel request. Each gap is a race or a loss, and the
   venue's history says which.
5. Compare the end state on both sides: the system's final record against
   the venue's.

## Symptoms

| Symptom | First split |
| --- | --- |
| not quoting | stopped, held, refused by its own risk, refused by the venue, or choosing not to |
| quotes stale or far from market | data stale, pricing input wrong, amends refused or throttled, cancel not landing |
| rejects | whose refusal: own risk gate, adapter, venue; then the reason text |
| orders stuck or unknown | request unanswered, session dropped mid-request, cancel lost |
| position not what was expected | missed or doubled fill, manual trade, another program on the account, recovery after reconnect |
| PnL jump | a real fill at a bad price, a mark or reference price change, funding or fees, a booking error |
| disconnect loop | venue side, credentials, rate limits, a second session on one login, network |
| halted by its own risk | which limit, whether the inputs to the limit were right |
| crashed or vanished | how it ended; what it left open |
| slow | which leg of the path; host or code |
| hedge leg and maker leg disagree | one leg down or refused while the other trades |

Each row, with the questions and evidence that settle it, is in
[references/symptoms.md](references/symptoms.md).

## Routing

| System | Its skill | Known facts |
| --- | --- | --- |
| a node on `engine-middleware` (targets starting `pgd::`) | `engine-middleware-debugging` | stderr only; states and stops are logged; a triage script |
| the venue behind it | `quant-trading-crypto-struct`, `quant-trading-apex` | what the venue's sessions, ids and backstops do |
| the Rust maker and hedger bot | its README, the safeguards catalogue | one container per asset, log appended to `logs/<asset>.log`; a trading-stream disconnect is fatal by design and the supervisor restarts it; state is rebuilt from the venue at login |
| the Python engine stack | `quant-trading-crypto-struct`, its legacy-stack reference | callbacks on `StrategyBase`; its own log format |
| a monitor or its alerts | `prometheus-observability` | what a rule measures and its hold time |
| a strategy's own logic | that strategy's skill, where one exists | see below |

**A strategy's own skill.** A strategy that has one names it
`<strategy>-debugging` and gives: its log lines and what each decision
line means, its status call and how to read it, its limits and what
trips each, its known failure modes, and what its legs do when one is
down. Load it beside this skill. Where none exists, read the strategy's
README and design document, and say in the report that the strategy's
lines were read without a reference.

## Excuses

| Thought | Why it makes things worse |
| --- | --- |
| "The market is open, just restart it." | The restart erases the state that explains it, and the same input restarts the same failure with new orders |
| "Roll back first, look later." | The old build meets state written by the new one; undoing part of a change is a new change |
| "It's the venue again." | Sometimes. The other nodes on that venue say whether it is |
| "It recovered by itself." | Then it will do it again; and what did it leave open while it was down |
| "Exit code 0, so it shut down fine." | Clean exit and flat are different facts |
| "The position page is noise." | It is the system saying it does not know its own position |
| "Turn on debug logging in prod." | A change to the timing of a live system, usually needing a restart |
| "Nobody was paged, so it was not serious." | The alert that should have fired is part of the incident |
| "Same symptom as last month." | Check before reusing last month's cause |

## Report

- **Status** on the first line: ONGOING, CONTAINED or RESOLVED, and the
  verdict: ROOT CAUSE FOUND, LIKELY CAUSE, UNDETERMINED or NO FAULT FOUND.
- **Exposure**: open orders and position now, confirmed by whom; what the
  operator should verify at the venue.
- **Impact**: the time window, instruments and accounts, fills made in a
  bad state, estimated cost, time unhedged or unquoted.
- **Timeline** in UTC: detection, each event with its source, each human
  action.
- **Attribution**: the layer, the evidence, and what would move it.
- **Cause and trigger**, separately.
- **Options for the operator**, each with its side effect. No action
  taken by the session.
- **Not established**, and the evidence that would establish it.

The written postmortem follows
[references/postmortem.md](references/postmortem.md).

## Sources

Stop the bleeding before diagnosing and the blameless postmortem follow the
Google SRE book (https://sre.google/sre-book/effective-troubleshooting/,
https://sre.google/sre-book/postmortem-culture/). That a rollback under
pressure can worsen an incident, that unread alerts are part of it, and that
instances can silently differ in what they run are the lessons of the Knight
Capital order, SEC Release 34-70694
(https://www.sec.gov/litigation/admin/2013/34-70694.pdf).

## Gotchas

1. Diagnosing for twenty minutes before anyone has said what is open.
2. Timestamps from the host, the process and the venue treated as one
   clock.
3. The page time used as the start of the incident.
4. A hedger debugged alone when the maker it hedges had stopped.
5. UAT evidence used for a production claim, or a mock-venue run read as
   live.
6. The committed config read when the deployed one differs.
7. One instance's log read when four instances run the strategy.
8. A cancel-on-disconnect assumed to have fired. It is a backstop with
   gaps; the venue's order list says whether it did.
9. Running a helper script on the trading host because it is quicker.
10. A report that says "fixed" where the measurement that showed the
    symptom was never taken again.
