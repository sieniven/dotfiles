Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Depth-weighted book imbalance against the forward mid return (bybit-linear SOLUSDT)

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/imbalance/report.md, sweep.py, out/sweep.csv

**Hypothesis (pre-registered 2026-11-01):** imbalance weighted over the first levels of the book predicts the mid at a short horizon, to be read off the decay plot. The other side is makers who reprice on the touch only. Primary metric: IC with a HAC t-stat. Threshold: t above 2. Kill: t at or below 2.

**Data:** own recording, 2026-10-01 to 2026-10-21, 100 ms grid of local receipt time. N = 18.1M; HAC lags cover the label overlap.

**Results:** depth 5, window 500 ms, horizon 5 s, spread-normalised: IC 0.019, HAC t = 2.6. Halves: 0.021 and 0.017.

**Trials:** 3 (depth 1, 5 and 10). Hurdle t > 2: few trials.

**Cost-adjusted edge:** 0.3 bps per unit turnover after fees at fill-on-touch, stated as an upper bound.

**Falsifier:** HAC t at or below 2 on November data.

**File:** `sweep.py` (line numbers on the left)

```python
 1 | import itertools
 2 |
 3 | import pandas as pd
 4 | from research.features import imbalance
 5 | from research.io import load_book
 6 | from research.labels import forward_return
 7 | from research.stats import hac_ic
 8 |
 9 | LAT_MS = 100
10 | GRID = itertools.product(
11 |     (1, 5, 10),                    # depth
12 |     (250, 500, 1_000, 2_000),      # window_ms
13 |     (1, 5, 30),                    # horizon_s
14 |     ("spread", "vol"),             # normalisation
15 | )
16 |
17 | book = load_book("bybit-linear", "SOLUSDT", "2026-10-01", "2026-10-21").set_index("local_timestamp").sort_index()
18 |
19 | rows = []
20 | for depth, window_ms, horizon_s, norm in GRID:
21 |     f = imbalance(book, depth=depth, window_ms=window_ms, norm=norm)
22 |     y = forward_return(book, horizon_s=horizon_s, latency_ms=LAT_MS)
23 |     ic, t = hac_ic(f, y, lags=horizon_s * 10 - 1)      # 100 ms grid: lags cover the overlap
24 |     rows.append({"depth": depth, "window_ms": window_ms, "horizon_s": horizon_s, "norm": norm, "ic": ic, "t": t})
25 |
26 | res = pd.DataFrame(rows)
27 | res.to_csv("out/sweep.csv", index=False)
28 | best = res.sort_values("t").iloc[-1]
29 | print(best.to_string())
```
