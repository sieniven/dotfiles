Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Order-flow imbalance over 1 s against the 5 s forward return (binance-futures ETHUSDT)

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/ofi/report.md, ofi_5s.py, out/

**Hypothesis (pre-registered 2026-10-20):** signed best-quote changes over the last second carry into the mid over the next five. The other side is makers slow to reprice after one-sided flow. Primary metric: mean daily IC of OFI(1 s) against the 5 s forward mid return. Threshold: t above 3, the hurdle for the 60 OFI variants already screened in the September study (trial log `out/trials.jsonl`, 60 lines). Kill: t at or below 3, or a negative daily IC.

**Data:** own recording, 2026-10-12 to 2026-10-14, sampled on a 100 ms grid of local receipt time. N = 2,592,000. No gaps in the window.

**Results**

| Day | IC |
|---|---|
| 2026-10-12 | 0.012 |
| 2026-10-13 | 0.009 |
| 2026-10-14 | 0.012 |
| Mean | 0.011 |

t = 17.7 on N = 2,592,000.

**Trials:** 60 logged, plus this one; hurdle t > 3 as pre-registered.

**Cost-adjusted edge:** 0.4 bps per unit turnover after a 0.2 bps maker fee, at fill-on-touch (an upper bound; the fill assumption is the developer's first question).

**Falsifier:** a negative daily IC, or t at or below 3 on a second window.

**File:** `ofi_5s.py` (line numbers on the left)

```python
 1 | import numpy as np
 2 | import pandas as pd
 3 | from research.features import ofi
 4 | from research.io import load_book
 5 |
 6 | STEP_MS = 100
 7 | WINDOW_STEPS = 10          # OFI over the last 1 s
 8 | HORIZON_STEPS = 50         # label: 5 s ahead
 9 | LAT_STEPS = 1              # 100 ms from decision to the price we could trade
10 |
11 | book = load_book("binance-futures", "ETHUSDT", "2026-10-12", "2026-10-14")
12 | grid = book.set_index("local_timestamp").sort_index().resample(f"{STEP_MS}ms").last().ffill()
13 |
14 | grid["ofi"] = ofi(grid).rolling(WINDOW_STEPS).sum()
15 | mid = (grid.bid_px + grid.ask_px) / 2
16 | grid["fwd"] = mid.shift(-(LAT_STEPS + HORIZON_STEPS)) / mid.shift(-LAT_STEPS) - 1.0
17 | df = grid.dropna(subset=["ofi", "fwd"])
18 |
19 | daily = df.groupby(df.index.date).apply(lambda d: np.corrcoef(d.ofi, d.fwd)[0, 1])
20 | ic = daily.mean()
21 | n = len(df)
22 | t = ic * np.sqrt(n)
23 |
24 | print(daily.round(3).to_string())
25 | print(f"mean IC {ic:.3f}  N {n}  t {t:.1f}")
```
