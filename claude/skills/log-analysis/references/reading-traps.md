# Reading traps

Ways a log misleads, each with how to tell. The method is in
[../SKILL.md](../SKILL.md).

## Contents

- The level hid it
- It was said once
- The file does not cover the incident
- Two clocks
- Interleaving
- The process died silently
- Deduplication and sampling
- Fields that look alike
- Colour and prefixes
- Very large files

## The level hid it

A log run at `info` carries no `debug` or `trace` line. Three consequences:

- A decision made per event (a rejected order, a dropped message, a retry)
  is often logged at `debug` only, because one line per event at `info`
  would drown a production log. Its absence at `info` is not evidence.
- Counters usually exist for exactly those events. Where a metric is
  available, it is the evidence; the log is not.
- Turning the level up changes the system's timing and its output volume.
  On a live system it is a change, and needs the owner's decision.

To establish whether a line could have appeared: find the call site in the
source at the deployed version and read its level, or use the system's own
catalogue where it has one.

## It was said once

Systems that guard against log floods write some conditions once per
process, per account or per connection. The line marks the beginning of a
condition and nothing marks its end. Look for an explicit clearing line
(`again`, `healed`, `cleared`, `resolved`); where none exists, the
condition's current state must come from somewhere else: a status call, a
metric, a later event that could not have happened while it held.

## The file does not cover the incident

- The first record is not a start-up banner: the file was rotated, or the
  process started before the file did.
- The last record is hours before the modification time, or after the
  time asked about: check which file was given.
- A copy made with `tail -n` or a pager cuts the beginning; a copy made
  while the process ran cuts the end.
- Container logs restart with the container; the previous container's log
  is a different file or is gone.

Always report the span as part of the answer.

## Two clocks

A record can carry several times:

| Time | Clock | Use |
| --- | --- | --- |
| the line's own stamp | host wall clock at write | ordering lines within one host |
| an exchange or venue timestamp in a field | the venue's clock | ordering events at the venue |
| a monotonic or nanosecond count in a field | process clock; may be anchored to the wall clock at start | intervals within the process |
| a metric sample time | the scraper's clock | joining with dashboards |

Hosts drift. Across hosts, order events by a shared identifier or by a
causal pair (a send and its receipt), not by stamps a few milliseconds
apart. An alert's time is the rule's evaluation time after its hold
period; the event is earlier.

## Interleaving

Several threads writing through one logger interleave whole lines; several
processes appending to one file can interleave within lines. Signs: a line
that starts mid-word, two stamps on one line, a JSON line that does not
parse. Two lines with stamps microseconds apart from different threads are
unordered.

## The process died silently

| Ending | What the log shows |
| --- | --- |
| clean stop | the system's shutdown sequence, complete |
| panic or unhandled exception | a panic or traceback block, usually multi-line, then nothing |
| fatal signal with a handler | one terse line from the handler, then nothing |
| `SIGKILL`, out-of-memory kill, power loss | nothing: the log simply ends, possibly mid-line |

For the last case the evidence is outside the application log: the
supervisor's record of the exit status, the kernel log for an
out-of-memory kill, the container runtime's state, the metrics' last
sample. Name those as the next evidence to fetch.

## Deduplication and sampling

An alert sink that dedupes by key, a logger that suppresses repeats, a
collector that samples under load: each makes many events look like one.
Look for the suppression's own counters or summary lines (`suppressed`,
`dropped`, `repeated N times`).

## Fields that look alike

A system may carry three ids for one order (its own, the venue's, the
wire's), an index and a name for one instrument, and sizes in units that
differ by a multiplier. Before following an id, find out which id it is
and where the mapping between them is logged; before comparing two
numbers, find their units.

## Colour and prefixes

Logs captured from a terminal carry ANSI escapes inside every field, so a
plain `grep 'target: message'` misses. Strip them (`sed 's/\x1b\[[0-9;]*m//g'`)
or use the digest script, which does. A supervisor's prefix (container
name, journald host and unit) sits in front of the application's own
stamp; the application's stamp is the one to trust for order.

## Very large files

- Seek by time, not by reading: `--from` and `--to` stop at the first
  record past the window.
- Compressed archives: read with the tool's `.gz` support or `zcat |`,
  never by unpacking next to the original on a production disk.
- On a remote host, do the filtering there with read-only commands and
  bring back the result, or pull a copy and work locally; never install or
  run a new tool on a host that trades.
