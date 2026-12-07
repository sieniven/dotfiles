# Debugging techniques

When each applies and how to run it. Method and report are in
[../SKILL.md](../SKILL.md).

## Contents

- Bisecting
- Differential comparison
- Tracing backward
- Tracing forward across boundaries
- Shrinking the input
- Checking the plug
- Working without a reproduction
- The audit trail

## Bisecting

Applies whenever there is an ordered range with a known good end and a
known bad end.

- **Commits**: `git bisect start <bad> <good>`, then `git bisect run
  <script>` where the script exits 0 for good, 1 for bad and 125 for "cannot
  tell". Build failures are 125, not bad. In a multi-repo deployment, pin
  every other repo at the revision that was deployed with it.
- **Config**: diff the two documents, apply half of the differing keys to
  the good one, test, recurse. Keys that only make sense together move
  together.
- **Inputs**: replay the first half of the input; if it fails there, halve
  again. Works only when the failure does not need state built by the other
  half; if it does, shrink from the end instead and keep the prefix.
- **Time**: find the last moment a recorded quantity was right. A metric
  with history is a bisect that has already been run.
- **Hosts**: when some instances fail and some do not, the difference
  between the sets is the suspect list (see differential comparison).

Stop bisecting when the range is one step wide; the step is the trigger,
which may not be the root cause.

## Differential comparison

Put a good run beside the bad one and list every difference before judging
any of them.

| Axis | Read it from |
| --- | --- |
| binary and its dependencies | version stamp in the first log line, lockfile at that revision, image digest |
| configuration | the document as loaded, environment variables, command line |
| inputs | the data it read: feed, file, request |
| host | kernel, CPU set, clock source, disk, network path |
| order of events | the two logs reduced to templates and set side by side |
| time | session hours, day of week, month end, a certificate or token age |

For two logs, compare templates, not lines: mask the numbers and ids, count
each distinct message, and look at what appears on one side only and what
changed rate by more than a few times. `log-analysis` ships a script that
does this.

A difference that is present in every bad run and absent in every good one
is a candidate. One bad run and one good run give candidates, not a cause.

## Tracing backward

Start from the wrong value where it was observed and ask where that value
came from, repeatedly, until the last place it was right.

1. Find the write. Every wrong value was written by something.
2. Read what the writer had as input at that moment: from the log, from a
   dump, from the stored state.
3. If the input was already wrong, repeat from that input's writer.
4. Stop where the input was right and the output wrong: that function,
   with that input, is where the defect is.

Fix there. A check added at the place the symptom showed is a second line
of defence, worth having, and not the fix.

## Tracing forward across boundaries

When it is unknown which component is wrong, take one unit of work (one
message, one order, one request) and find it at every boundary it crosses:
arrived at A, left A, arrived at B. The first boundary where it is missing,
late or changed is where to look. An identifier that survives the whole
path is what makes this possible; find out which one does before starting.

## Shrinking the input

Remove half the input and test. If it still fails, keep that half; if not,
restore it and remove the other half; when neither half alone fails, remove
smaller pieces. The result is the smallest input that fails, which usually
names the cause by what is left.

## Checking the plug

Before any theory, confirm the facts everyone assumes:

- which binary is running (its own version stamp, not the repository's)
- which configuration it loaded (the path and its content as read)
- that the process is the one being looked at (pid, start time, host)
- that the clock is right, and which clock each timestamp came from
- that the disk is not full and the file being read is the current one
- that the change believed to be deployed is in the running build

## Working without a reproduction

Some failures cannot be made to happen again cheaply: a race, a venue's
behaviour, a one-off input. Then:

- Treat the recorded evidence as the only run there will be, and copy it
  somewhere safe first.
- Work forward from hypotheses to predictions about evidence that already
  exists: "if this were the cause, the log would also show X at about T".
  Check the prediction. A hypothesis that predicts nothing checkable is
  not yet a hypothesis.
- Say in the report that the cause was not reproduced, and what
  instrumentation would catch it next time.

## The audit trail

Keep, as the investigation runs: each command and its relevant output, each
hypothesis with the time it was raised and what happened to it, each change
made to anything. It prevents testing the same idea twice, it is the raw
material of the report, and it is what lets someone else check the work.
