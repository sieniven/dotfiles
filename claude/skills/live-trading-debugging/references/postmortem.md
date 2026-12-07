# Incident postmortem

The written record after a live incident. Blameless: it explains what
conditions allowed the failure, not who caused it. Written from the
audit trail kept during the investigation; every statement of fact
carries its source. The live report it grows from is in
[../SKILL.md](../SKILL.md).

## When one is written

Any of: an unintended position or order at a venue; a loss, or a near
miss that could have been one; a stop that needed a person; a monitoring
gap (the system knew and nobody was told, or nobody knew); a manual
action taken on a live system under time pressure.

## Template

```markdown
# <date UTC> <system>: <one-line description>

## Summary
Three or four sentences: what happened, the impact, the cause, the state now.

## Impact
- Window (UTC):
- Instruments, accounts, venues:
- Orders and fills made in the bad state:
- Cost: realised, and exposure-time (how long unhedged or unquoted):
- Who was affected downstream:

## Timeline (UTC)
| Time | Event | Source |
| --- | --- | --- |
Include: first deviation in the data, first alert, first human notice,
each action taken and by whom, containment, resolution.

## Detection
How it was noticed, how long after it began, and what should have
noticed it sooner. Alerts that fired and were not read; alerts that did
not exist.

## Cause
- Trigger: what happened that day.
- Root cause: what made that enough to fail.
- Contributing conditions: what let it get as far as it did.
Each with its evidence and evidence-strength label.

## What went well
What limited the damage: a limit that held, a backstop that fired.

## What was not established
Open questions, and the evidence that would close each.

## Actions
| Action | Kind | Owner | Done when |
| --- | --- | --- | --- |
Kinds: fix the cause, detect it sooner, limit the damage, make the
evidence better next time. Each one checkable.
```

## Rules for writing it

- Times in UTC, each from a named clock.
- "Why" asked until the answer is something that can be changed: a
  missing check, a default, an undetected state, a manual step.
- A human action is described with what the person knew at the time.
- The detection gap is always stated, even when small.
- No action reads "be more careful".
- If a fix was made under pressure during the incident, the postmortem
  says what it changed and whether it was reviewed afterwards.
