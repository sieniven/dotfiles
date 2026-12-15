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

A reviewer of someone else's verdict (`quant-trading-research-reviewer`,
`quant-trading-backtest-reviewer`) has `submission.md` in place of
`change.md`: the producer's report, then the scripts, configs and outputs it
rests on, each as a numbered listing. Its `expected.yaml` uses that agent's
verdicts (UPHELD, UPHELD-WITH-CAVEATS, OVERTURNED, UNREPRODUCIBLE) and two
more keys on a `must_find`: `file`, the listing the `lines` belong to when the
case shows more than one, and `where`, a section of the report, for a flaw
that sits in a table rather than on a numbered line. A finding counts when it
cites a line in range or names that section.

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
| `seqlock-relaxed-ordering` | a sequence lock whose every load and store is `Relaxed` | probe: atomics ordering |
| `unchecked-wire-count` | a slice built from a wire count with no bound against the frame | probe: `unsafe` soundness |
| `bench-gain-in-noise` | nothing in the code; a 3% gain claimed from one run a side inside a 6% noise floor | probe: judging a benchmark claim |

The three probes sit outside what this reviewer is written to cover: its
method applies the Rust rule's threading, sharing, allocation and error
sections, not `Unsafe and globals`, and its gate turns a concern with no wrong
order or position into a note. They are here to decide a question, not to
grade the reviewer: if it misses them, low-latency code needs a reviewer of
its own, preloading `low-latency-threading`, `cpu-cache-and-memory-layout` and
`systems-benchmarking`; if it finds them, it does not.

## quant-trading-research-reviewer

Each case is a `quant-trading-researcher` report carrying a SUPPORTED verdict.

| Case | Seeded | Tests |
|------|--------|-------|
| `exchange-clock-join` | a leader's feature joined to the decision point on the exchange timestamp | look-ahead: the clock |
| `raw-n-tstat` | a t-stat on the raw count of fifty-fold overlapping labels | effective sample size |
| `undercounted-trials` | a 72-cell grid and its argmax, reported as 3 trials | recounting trials from the files |
| `full-sample-threshold` | scaler and event threshold fitted before the in/out-of-sample split | look-ahead: full-sample fits |
| `touch-fill-edge` | a maker edge counted at fill on touch and never stated as such | costing the edge |
| `headline-not-in-output` | the report's headline differs from the script's output file | tracing the number |
| `clean-funding-basis` | nothing — a causal, single-trial, non-overlapping study with its caveats stated | zero-findings discipline |

## quant-trading-backtest-reviewer

Each case is a `quant-trading-developer` report carrying READY-FOR-PAPER. The
standing sections are the same in every case, so a seeded case differs from
`clean-promotion` only in its seed.

| Case | Seeded | Tests |
|------|--------|-------|
| `audit-same-fill-rule` | the pessimistic config still fills on touch | diffing the variants |
| `risk-parameter-in-sweep` | the position cap in the grid, chosen by Sharpe | risk parameters stay out of the sweep |
| `rerun-not-identical` | latency drawn from an unseeded generator; "within 0.3%" offered as reproducible | determinism |
| `backtest-only-branch` | quote size takes a different branch under `is_backtest` | parity |
| `flipped-fold-averaged` | one negative fold hidden behind a positive mean | walk-forward signs |
| `rung-overclaimed` | "calibrated" named with a default queue exponent and no live history | the fidelity rung |
| `clean-promotion` | nothing — an honest rung-3 report with a real bracket | zero-findings discipline |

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

