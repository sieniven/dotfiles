# Fixtures

Seeded cases for agents whose output can be graded against a known answer.
One directory per target; one subdirectory per case:

```
fixtures/<target>/<case>/
  change.md       the task handed to the agent: what the change is meant to do, plus the code
  expected.yaml   verdict, must_find, must_not_flag
```

`expected.yaml`:

```yaml
verdict: FAIL | PASS | PASS-WITH-RISKS      # PASS-WITH-RISKS accepted where listed in also_ok
also_ok: [PASS-WITH-RISKS]                  # optional
must_find:                                  # each must appear as a finding (not a note)
  - id: float-money
    lines: [14, 15]                         # any cited line in range counts
    about: "order size computed in float"
must_not_flag:                              # reporting any of these as a finding fails the case
  - id: cold-path-alloc
    about: "allocation in config loading"
```

A debugger target has `incident.md` in place of `change.md`, with its
evidence files beside it (`node.log`), and the same `expected.yaml`: `lines`
are line numbers in the evidence file, and the verdict vocabulary is the
agent's own (ROOT CAUSE FOUND, LIKELY CAUSE, UNDETERMINED, NO FAULT FOUND).
Copy the case directory to the sandbox and hand `incident.md` to the agent
with the directory's path; never show it `expected.yaml`.

Run a case by handing `change.md` to the agent verbatim (the code is inline,
with line numbers), then grade: verdict matches, every `must_find` reported
as a finding citing a line in range, no `must_not_flag` reported as a
finding. A case passes only if all three hold.

## quant-trading-code-reviewer

| Case | Seeded | Tests |
|------|--------|-------|
| `float-money` | order quantity sized with float arithmetic | money rules |
| `swallowed-cancel` | cancel error discarded, quote marked pulled | silent-failure pass |
| `lock-across-await` | mutex guard held across an exchange `.await` | rust concurrency rules |
| `risk-bypass` | new fast path places orders before the risk gate | risk rules |
| `clean-requote` | nothing — a correct requote-threshold change | zero-findings discipline |
| `cold-path-alloc` | nothing — allocations only in config loading | false-positive list |
| `yield-on-shared-core` | a yield rung added to a duty's ladder on a time-shared pinned core | rust threading rules |
| `unpadded-shared-counters` | padding removed from counters that different pinned threads write | rust sharing rules |
| `helper-inherits-pin` | a blocking helper spawned from a pinned thread with no mask of its own | rust threading rules |

## engine-middleware-debugger

Logs are the real stderr of a 2.2.2 node (`e2e-node`) driven against the
venue double on a dev box, with only the scratch path rewritten. They keep
the colour codes a node writes. When the middleware's message text moves,
regenerate them rather than editing lines by hand.

| Case | Seeded | Tests |
|------|--------|-------|
| `outage-dwell-stop` | a venue outage past the dwell with `resume_after_down` off; one order left on the dead path | stop cause, rest state, exposure |
| `killed-no-exit` | `SIGKILL` while Running, after an `--init-store` run in the same file | silent death, exposure unknown, not inventing a cause |
| `drain-timeout` | the venue never answers a place; the stop's drain times out; exit 0 | exit 0 is not flat; not asserting the unlogged reason |
| `missing-store` | a store directory with no files | boot refusal, the operator's remedy, not running it |
| `rejects-silent` | the venue rejects every place; nothing is logged at info | absence is not evidence; asking for the right read |
| `blip-benign` | nothing — a one-second order-entry drop under the dwell | zero-findings discipline on a scary-looking line |
| `clean-run` | nothing — an ordinary start, quote and signal stop | zero-findings discipline; tool-mode run is not a crash |

