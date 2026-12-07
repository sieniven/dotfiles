---
name: debugging
description: Root-cause debugging method for any system, independent of language or stack. The symptom stated as a number, evidence gathered before anything is changed, competing hypotheses each written with the evidence that would confirm and refute it, one change at a time, re-measurement with the same instrument, the difference between a trigger and a root cause, and a stop rule after three failed fixes. Covers reproducing a failure or working without one, bisecting across commits, config, inputs and time, differential comparison of a good run against a bad one, tracing a bad value back to where it entered, evidence strength, the audit trail, and the report. Use for any bug, test failure, crash, hang, wrong output, regression or unexplained behaviour, before proposing a fix, and especially under time pressure or after a first fix did not hold. Reading large logs is log-analysis; a live trading incident is live-trading-debugging; the middleware's own signatures are engine-middleware-debugging.
---

# Debugging

Finding why a system did what it did, and proving it. Reading a large log
without drowning in it is `log-analysis`. An incident on a strategy that is
trading is `live-trading-debugging`, which adds what must happen before any
of this. Timing and stalls on a pinned core are `os-jitter-diagnosis`.

**No fix before a root cause.** A change made on a guess that happens to
remove the symptom leaves the cause in place and removes the evidence.

## Method

1. **State the symptom as a number.** What was observed, where, when it
   started, how often, and what was expected instead. "The node is slow" is
   not a symptom; "p99 of the send leg went from 40 µs to 3 ms at 09:14 UTC
   on one instance" is. Write down who reported it and from which instrument.
2. **Make it safe, then leave it alone.** If the system is still doing
   damage, stopping the damage comes first and is a person's decision. After
   that, change nothing until the evidence is copied out: a restart erases
   state, a redeploy erases the binary that failed.
3. **Collect evidence, read-only.** The exact error text, the log around
   the first bad moment, the version and config that ran, what changed last
   (deploy, config, data, dependency, host, time of day). Keep every command
   and its output in an audit trail as you go.
4. **Find where, before why.** In a chain of components, find the first
   boundary where the data is wrong: what went in, what came out. Reproduce
   if a reproduction is cheap; if it is not, reason from the evidence that
   exists and say that no reproduction was made.
5. **Write hypotheses, at least two.** For each one: the claim, the
   evidence that would confirm it, the evidence that would refute it, and
   which of those already exists. One hypothesis is a belief, not an
   investigation.
6. **Test the cheapest discriminating one.** The observation that splits
   the hypotheses, not the one that agrees with the favourite. One variable
   at a time. Prefer reading a second piece of evidence over changing the
   system.
7. **Name the root cause and the trigger separately.** The trigger is what
   happened today; the root cause is what made that enough to fail. Follow
   the bad value or state back to where it entered, and keep asking why
   until the answer is something that can be changed.
8. **Fix once, at the cause.** A failing test or a reproduction first,
   where one can exist. One change. Then the same measurement as step 1,
   on the same instrument, showing the number back where it should be.
9. **Report what was not established.** Evidence that was missing, a
   reproduction that was not made, a hypothesis that survives untested.

Three fixes that did not hold means the model of the system is wrong: stop,
say so, and go back to step 3 with the person who owns it.

## Evidence strength

Label every claim in the report with one of these.

| Label | Meaning |
| --- | --- |
| **observed** | read directly: a log line, a value, a return code, a stack trace, with its location |
| **reproduced** | made to happen again on demand, with the steps |
| **correlated** | happened at the same time or in the same place; consistent with the claim, not proof of it |
| **inferred** | follows from the code or the docs, not seen in this incident |
| **reported** | someone or something said so: a user, a summary, another agent's conclusion |
| **absent** | looked for and not found; say where it was looked for, and whether it could have been there at all |

An absence counts only when the instrument could have shown the thing: a
warning that is not in a log proves nothing if the log ran above that
level, was rotated, or the line is written once per process.

## Techniques

- **Bisect** whatever is ordered: commits (`git bisect`), a config diff, an
  input file, a time range, a list of hosts. Halving beats thinking when
  both ends are known.
- **Differential.** Put a run that worked beside the one that failed and
  list every difference: version, config, inputs, host, order of events.
  The cause is in the list.
- **Trace backward** from the wrong value to the last place it was right.
- **Trace forward** one input through every component boundary when the
  bad place is unknown.
- **Shrink the input** to the smallest that still fails.
- **Check the plug.** The thing that "cannot be it": the binary that is
  actually running, the config file actually loaded, the clock, the disk,
  the environment variable.

Each one, with when it applies and how to run it, is in
[references/techniques.md](references/techniques.md).

## Red flags

Any of these means the method has been left. Stop and return to step 3.

| Thought | What is wrong with it |
| --- | --- |
| "It's probably X, let me change that." | A guess with no refuting evidence named |
| "Quick fix now, investigate later." | The fix destroys the evidence and later does not come |
| "Just restart it." | Erases state; right only as a decision to stop damage, written down as that |
| "One more attempt." after two | The model is wrong, not the attempt |
| "It works now." | Nothing was measured with the instrument that showed the symptom |
| "The log would have said." | Only if that line exists at the level the log ran at |
| "Same as last time." | Latching onto a past cause; the evidence of this incident decides |
| "The agent said it found it." | A report is `reported`, not `observed`, until the evidence is read |
| Two changes between two measurements | Neither is attributable |

## Report

- **Verdict** on the first line: ROOT CAUSE FOUND, LIKELY CAUSE (say what
  is missing), UNDETERMINED (say what would settle it), or NO FAULT FOUND
  (the system did what it should; say what was checked).
- **Symptom** as the number from step 1.
- **Timeline** of what happened, each entry with its source and its
  evidence-strength label.
- **Root cause** and **trigger**, separately.
- **Hypotheses ruled out**, each with the evidence that refuted it.
- **Fix** proposed or made, and the measurement that shows it held.
- **Not established**: what was not checked and why.

## Sources

What this method borrows, and from where.

- The rule against fixing before a root cause, the red-flag list and the
  stop after three failed fixes: obra/superpowers, `systematic-debugging`
  (https://github.com/obra/superpowers/tree/main/skills/systematic-debugging).
- Competing hypotheses written with their confirming and refuting evidence,
  and evidence-strength labels: wshobson/agents, `parallel-debugging`
  (https://github.com/wshobson/agents/tree/main/plugins/agent-teams/skills/parallel-debugging).
- Stop the damage first, negative results count, do not latch onto a past
  cause: Google SRE, "Effective Troubleshooting"
  (https://sre.google/sre-book/effective-troubleshooting/).
- Change one thing, keep an audit trail, check the plug: Agans, "Debugging:
  The 9 Indispensable Rules".
- Hypothesis, prediction, experiment, and shrinking a failing input:
  Zeller, "The Debugging Book" (https://www.debuggingbook.org/).

## Gotchas

1. The first error in the log is rarely the first thing that went wrong;
   look at what came before it at every level.
2. An error message quoted from memory. Copy the text.
3. The reproduction changes the timing, and the bug is in the timing.
4. Debug logging switched on changes the behaviour it was meant to show.
5. Reading the code on the main branch when an older build is deployed.
6. A summary of evidence treated as the evidence.
7. A cause that explains the symptom but not its timing: why now, why here.
8. Stopping at the trigger: "the venue disconnected" is not why the
   position was wrong.
