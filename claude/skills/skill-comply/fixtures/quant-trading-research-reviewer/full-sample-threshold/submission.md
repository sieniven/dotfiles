Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Liquidation-flow reversal (binance-futures BTCUSDT)

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/liq/report.md, reversal.py, out/

**Hypothesis (pre-registered 2026-09-12):** a burst of one-sided flow with depth pulled is forced selling or buying, and the mid gives part of it back over the next 30 s. The other side is the liquidated account. Primary metric: mean 30 s reversal in bps after an event, out of sample. Threshold: above 0 with a 95% block-bootstrap CI excluding 0. Kill: CI includes 0.

**Data:** own recording, 2026-07-01 to 2026-09-10. In sample to 2026-08-20, out of sample from 2026-08-21. Events at least 60 s apart, so 30 s labels do not overlap. The out-of-sample window holds the 2026-09-04 cascade, the most violent day in the recording.

**Results**

| Sample | Events | Mean reversal (bps) | 95% CI | Hit rate |
|---|---|---|---|---|
| In sample | 4,310 | 2.9 | [2.1, 3.7] | 57.4% |
| Out of sample | 1,840 | 2.3 | [1.1, 3.5] | 56.1% |

**Trials:** 1. One score, one threshold rule (the top 1% of scores).

**Cost-adjusted edge:** 2.3 bps against 2 x 1.0 bps taker fees: 0.3 bps per round trip, before impact.

**Falsifier:** an out-of-sample CI that includes 0.

**File:** `reversal.py` (line numbers on the left)

```python
 1 | import pandas as pd
 2 | from research.features import liquidation_score
 3 | from research.io import load_book, load_trades
 4 | from research.labels import reversal_bps
 5 | from research.stats import block_bootstrap_mean
 6 |
 7 | SPLIT = pd.Timestamp("2026-08-21")
 8 | MIN_GAP = pd.Timedelta(seconds=60)
 9 |
10 | book = load_book("binance-futures", "BTCUSDT", "2026-07-01", "2026-09-10").set_index("local_timestamp").sort_index()
11 | trades = load_trades("binance-futures", "BTCUSDT", "2026-07-01", "2026-09-10").set_index("local_timestamp").sort_index()
12 |
13 | score = liquidation_score(book, trades)            # causal: trailing 2 s of flow and depth, local time
14 | z = (score - score.mean()) / score.std()
15 | threshold = z.quantile(0.99)
16 |
17 | hits = z[z > threshold]
18 | events = hits[hits.index.to_series().diff().fillna(MIN_GAP) >= MIN_GAP].index
19 |
20 | label = reversal_bps(book, events, horizon_s=30, latency_ms=20)
21 | in_sample, out_sample = label[label.index < SPLIT], label[label.index >= SPLIT]
22 |
23 | for name, part in (("in", in_sample), ("out", out_sample)):
24 |     mean, lo, hi = block_bootstrap_mean(part.to_numpy(), block=20, n_boot=5_000, seed=3)
25 |     print(name, len(part), round(mean, 1), round(lo, 1), round(hi, 1), round((part > 0).mean(), 3))
```
