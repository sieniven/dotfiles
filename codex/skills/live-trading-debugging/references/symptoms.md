# Symptoms

For each symptom: the questions that split it, in order, and the evidence
that answers each. System-specific lines and calls are in the system's
own skill; this is the path through them. The method is in
[../SKILL.md](../SKILL.md).

## Contents

- Not quoting
- Quotes stale or far from market
- Rejects
- Orders stuck or unknown
- Position not what was expected
- PnL jump
- Disconnect loop
- Halted by its own risk
- Crashed or vanished
- Slow
- Hedge and maker legs disagree

## Not quoting

1. Is the process up and in its trading state? A system resting after a
   stop, or waiting to start, is not a quoting problem.
2. Is it a dry run or a paper mode? Check the mode flag before anything.
3. Did its own risk stop it: a kill switch, an inventory or loss limit, a
   volatility or jump guard, a cool-down after a fill? These are designed
   silences; the question becomes whether the inputs were right.
4. Is its market data usable: connected, not gapped, not stale, both legs
   it prices from? A maker that prices from a second venue is silent when
   that venue's feed is.
5. Is it sending and being refused? Then Rejects.
6. Is it sending and cancelling at once? A quote that fails its own
   post-check every cycle looks like no quote.
7. Is the session window closed? Market hours, a venue maintenance
   window, an instrument halted or delisted.
8. Is the account able to trade: margin, balance, a venue-side freeze?

Evidence: state and status call; the risk state; book age per input;
order and reject counters; the strategy's decision lines.

## Quotes stale or far from market

1. Is the price input stale? Compare the book time the strategy last
   used with wall time, per input venue.
2. Is the reference or fair value wrong: a mark, an index, an FX rate, a
   hedge-venue mid frozen at an old value?
3. Are amends or cancels failing or throttled, leaving old quotes at the
   venue while the strategy believes it moved them?
4. Does the strategy know the orders exist? An order the system lost
   track of after a reconnect is neither amended nor cancelled.
5. Is it the venue's display: its own feed delayed?

Evidence: last update time of each book; amend and cancel outcomes for
the resting orders; the venue's open orders against the system's.

## Rejects

1. Who refused: the system's own pre-trade checks, its venue adapter, or
   the venue. The three leave different traces.
2. What is the reason text or code, exactly?
3. Is it every order or one kind: one side, one instrument, one size?
4. Did it start at a time: a deploy, a session boundary, a limit reset,
   a venue rule change?

| Reason family | Usual meaning |
| --- | --- |
| price band or limit | the quote is outside the venue's band: a stale or wrong reference |
| tick or lot | reference data: the instrument's grid changed or is misconfigured |
| margin or balance | the account: collateral moved, a position grew elsewhere |
| rate limit | too many requests: a loop, a requote storm, a shared limit with another program |
| post-only would cross | pricing against a book that moved or is stale |
| duplicate id | two programs on one id series, or lost id state |
| market closed or halted | session hours, a halt, a circuit breaker |
| unknown order | cancel or amend of an order the venue has already finished |

## Orders stuck or unknown

1. Which state does the system hold it in: sent and unanswered, cancel
   requested and unanswered, or in doubt after a session drop?
2. Did the session drop between the request and its answer?
3. What does the venue say: never arrived, working, filled, cancelled?
4. Does the system reconcile at reconnect, and did that reconciliation
   run and finish?
5. Is there a bound after which the system gives up, and what does it do
   then?

The venue's order history, queried by the wire id, settles 3. Until it
is known, treat the order as live exposure.

## Position not what was expected

1. Whose figure is being compared with whose, and as of when on which
   clock?
2. Fill by fill over the window: the system's fills against the venue's.
   A venue fill the system lacks is a missed fill; a system fill the
   venue lacks is a doubled or phantom fill.
3. Did the difference appear at a reconnect or restart?
4. Is another program or a person trading the account?
5. Are transfers, funding, expiry or settlement moving it without a
   fill?
6. Is it units: contracts against coins, a multiplier, the sign
   convention?

## PnL jump

Split the jump into its parts before explaining any of it:

| Part | Check |
| --- | --- |
| trading: fills against fair value at the time | each fill's price against the book then |
| inventory: position times price move | the mark used, and whether it moved or was replaced |
| funding and fees | settlement times; a fee tier change |
| booking | a fill counted twice or not at all; a position reset to the venue's figure |
| valuation input | an FX or index rate that jumped, stalled or changed source |

A jump with no fill and no market move is a valuation or booking change.

## Disconnect loop

1. Who closes the connection: the venue, the adapter, or the client
   timing out? The close reason says.
2. Is the login refused, and why: credentials, permissions, a second
   session on the same login, an IP allowlist?
3. Is it rate limiting: reconnects themselves count against a limit?
4. Is it one session kind (orders but not data, or the reverse)?
5. Is it one host?
6. What does each reconnect do to open orders: cancel-on-disconnect, a
   restatement, nothing?

A design where a disconnect exits the process and a supervisor restarts
it turns this into a restart loop: count the starts.

## Halted by its own risk

1. Which limit, with what value against what threshold?
2. Were the inputs right: the position, the mark, the PnL figure?
3. Right inputs: the halt worked. The incident is what moved the inputs.
4. Wrong inputs: the incident is the input. Trace it back.
5. What does clearing it require, and what would the system do the moment
   it is cleared?

## Crashed or vanished

1. How did it end: a clean stop, an error exit, a panic or exception, a
   fatal signal, or killed with no line?
2. What ran no cleanup as a result: cancels, flatten, state save?
3. What is left at the venue?
4. What restarted it, when, and what did the new run find?
5. Why: the last lines before the end, the host's records, the change
   record.

## Slow

1. Which leg: data arrival, decision, send, venue acknowledgement.
2. When did it change, and what else changed then?
3. One instance or all: host or code.
4. Tail or median: a tail on a pinned thread is the host
   (`os-jitter-diagnosis`); a shifted median is code, data volume or the
   network path.

## Hedge and maker legs disagree

1. State of each leg separately: up, connected, permitted to trade.
2. Which stopped first, and did the other know?
3. Exposure accumulated while they disagreed: fills on one side with no
   offset on the other.
4. What the design says each leg does when the other is down, against
   what it did.
