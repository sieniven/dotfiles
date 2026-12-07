---
name: log-analysis
description: Reading large application logs without loading them into context, and turning them into evidence. Measure before reading (size, span, format, level it ran at), filter first by time, level, target or id, reduce lines to message templates and count them, find the first occurrence and what preceded it, find silences and bursts, compare a bad run with a good one, follow one id across files, and quote lines with their line numbers. Ships logdigest.py, which does each of these with bounded output on tracing (Rust), Python logging and JSON-lines logs, behind docker compose or journald prefixes. Also the traps, such as levels that hide lines, lines written once, rotation, clocks and time zones, interleaved processes, buffered or dropped output, and absence read as evidence. Use whenever a log file, a journal or container output has to be read to answer a question, when a log is too big to open, or when handing log reading to a subagent.
---

# Log analysis

Turning a log into a small number of quoted lines that answer a question.
The debugging method those lines feed is `debugging`; what a particular
system's lines mean is that system's own skill (`engine-middleware-debugging`
for the middleware).

**Never open a log whole.** A log is read through filters that bound their
own output. A raw `cat`, or a `Read` of a file nobody has measured, fills
the context with lines that answer nothing and pushes out the ones that do.

## The tool

`scripts/logdigest.py` beside this file: Python standard library only,
read-only, every list capped (60 rows by default, and it says how many it
left out). Run it; do not read it.

```sh
D=~/.claude/skills/log-analysis/scripts/logdigest.py
python3 $D summary node.log                       # always first
python3 $D templates node.log --min-level warn    # each distinct message, counted
python3 $D templates bad.log --baseline good.log  # only what the good run lacks
python3 $D window node.log --around 09:14:07 --before 20s --after 5s
python3 $D window node.log --line 48211           # the same, centred on a line
python3 $D follow node.log recorder.log --id 65260
python3 $D gaps node.log --min-gap 2s
python3 $D grep node.log --grep 'kill switch' --min-level warn
```

Every subcommand takes `--from`, `--to`, `--min-level`, `--target`, `--grep`
and `--max-lines`. Times are ISO stamps or `HH:MM[:SS]` on the log's first
day, in UTC. `.gz` files are read directly.

It reads tracing's fmt lines, Python logging's usual layouts and JSON
lines, with or without a `docker compose` or journald prefix, and strips
ANSI colour. A line with no timestamp is counted as a continuation of the
record above, so a traceback stays attached to its error. When `summary`
reports few records with a timestamp, the format is one it does not know:
fall back to `grep -n`, `head`, `sed -n 'A,Bp'` and `sort | uniq -c`, with
the same discipline.

## Method

1. **Write the question down.** "What happened to order 65260", "why did
   it stop at 09:14", "is this run different from yesterday's". A log read
   without a question produces a tour, not an answer.
2. **Measure.** `ls -la` for size and modification time, then `summary`:
   the span the file covers, the level counts, the first error, the
   silences. Check the span contains the moment asked about, and which
   levels are present at all.
3. **Find the anchor.** The first line of the symptom: the first error,
   the first occurrence of a template, the state change, the id's first
   appearance. `templates` ordered by first appearance shows what was new.
4. **Read around the anchor, earlier first.** `window` with more time
   before than after. The cause precedes the first error; what follows it
   is mostly consequence.
5. **Count, then compare.** A line that looks alarming and occurs at the
   same rate on a healthy day is not the finding. Use `--baseline` against
   a good run, or the same file's earlier hours via `--from/--to`.
6. **Follow the id.** One order, session or request through every file it
   touches, with `follow`, merged by time.
7. **Quote.** Every claim leaves with the file, the line number and the
   line itself, trimmed but not paraphrased.
8. **Say what the log cannot show.** The levels that were off, the hours
   that are missing, the process that logs elsewhere.

## What to extract

| Question | Reduction |
| --- | --- |
| what went wrong first | first record at error, then the 30 s before it at every level |
| what is new | templates by first appearance; templates absent from a baseline |
| how bad | count and rate per template, per minute |
| when did it stall | `gaps`: a silence in a log that normally talks is an event |
| one order's life | `follow --id` on every id it carries (client, venue, wire) |
| did it restart | the start-up banner template: count and times |
| which component | counts by target or logger name |
| is it still happening | last occurrence against the end of the span |

## Reading it right

- **Level.** The log shows only what its level let through. Before
  concluding a thing did not happen, establish that its line exists at
  that level in that version, from the source or the system's own skill.
- **Said once.** Many systems log a condition the first time and never
  again; the condition can hold for hours behind one line.
- **Clocks.** A log line's stamp is when it was written, by the host's
  wall clock. Timestamps inside the message (an exchange time, a monotonic
  nanosecond count) are other clocks. State which one each time is on, and
  convert before comparing two files.
- **Time zone.** A stamp with no zone is local to something. Find out what
  before ordering two logs against each other.
- **Order.** Lines from several threads or processes interleave in write
  order, not event order; equal or near-equal stamps do not order events.
- **Rotation and truncation.** The file may start after the incident
  began. Check for `.1`, `.gz` and dated siblings, and for a first line
  that is not a start-up banner.
- **Loss.** A crash can lose buffered output; a killed process logs
  nothing about its death. A log that ends without a shutdown sequence is
  a finding in itself.
- **Multiline.** Tracebacks, panics and dumped structures span lines with
  no stamp of their own.
- **Rate limits.** A logging or alerting layer that dedupes will show one
  line for many events; its counters, where it has them, show the rest.

More, with examples, in [references/reading-traps.md](references/reading-traps.md).

## Handing log reading to a subagent

The `logs-reader` agent exists for this. Give it the question, the paths,
the time window if one is known, and what the answer is for. Ask for
quoted lines with line numbers and counts, not for a diagnosis. Its report
should fit in one or two thousand tokens; the raw log stays out of the
main context.

## Report

- **Scope**: files, their span, the levels present, what was searched.
- **Findings**: each as `file:line`, the quoted line, and a count or rate
  where one applies; in time order.
- **Anchor**: the earliest line of the symptom, and what preceded it.
- **Not in the log**: what was looked for and not found, with the reason
  it could or could not have been there.
- No cause is asserted beyond what a line states.

## Sources

Filter first and normalise before counting follow rileyhilliard's
`log-reader` agent
(https://github.com/rileyhilliard/claude-essentials/tree/main/plugins/ce/agents).
A search that returns only relevant lines with context, bounded output and
a compact report from a reading subagent follow Anthropic's "Writing tools
for agents" and "Effective context engineering for AI agents"
(https://www.anthropic.com/engineering).

## Gotchas

1. Grepping for `error` and reading the hits: the cause is usually at
   `warn` or `info`, earlier.
2. The loudest template taken for the cause. Loud is usually a consequence.
3. A window centred on the alert time: the alert fired after a `for`
   delay, and the event is earlier by that much.
4. Two files compared without converting their clocks.
5. Paraphrasing a line: the exact field values are the evidence.
6. Counting lines when records span lines.
7. Concluding from a tail: the last lines are the death, not the illness.
8. A secret in a log line copied into a report. Redact tokens, keys and
   account credentials; keep ids that identify orders.
