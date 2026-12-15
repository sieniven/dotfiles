Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Microprice deviation against the forward mid return (binance-futures BTCUSDT)

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/microprice/report.md, microprice_ic.py, out/ic_by_horizon.csv

**Hypothesis (pre-registered 2026-11-10):** the gap between the microprice and the mid predicts the mid over the next second. The other side is makers quoting around the mid. Primary metric: IC at 1 s. Threshold: IC ≥ 0.03 with a 95% block-bootstrap CI above 0. Kill: IC below 0.03.

**Data:** own recording, 2026-10-20 to 2026-11-05, local receipt time, non-overlapping windows per horizon. Missing-data share 0.2%.

**Results**

| Horizon | IC | 95% CI |
|---|---|---|
| 100 ms | 0.052 | [0.045, 0.059] |
| 1 s | 0.041 | [0.033, 0.049] |
| 5 s | 0.004 | [-0.004, 0.012] |

**Trials:** 1. The microprice table is estimated on a trailing 24 h window and nothing else is tuned.

**Cost-adjusted edge:** not tradable alone; a fair-value input for the quoter.

**Falsifier:** IC below 0.03 at 1 s on a second window.

**File:** `microprice_ic.py` (line numbers on the left)

```python
 1 | import pandas as pd
 2 | from research.features import microprice_gap
 3 | from research.io import load_book
 4 | from research.labels import forward_return
 5 | from research.stats import block_bootstrap_ic
 6 |
 7 | book = load_book("binance-futures", "BTCUSDT", "2026-10-20", "2026-11-05").set_index("local_timestamp").sort_index()
 8 | gap = microprice_gap(book, table_window="24h")          # transition table from the trailing 24 h only
 9 |
10 | rows = []
11 | for horizon_ms in (100, 1_000, 5_000):
12 |     y = forward_return(book, horizon_ms=horizon_ms, latency_ms=15, non_overlapping=True)
13 |     ic, lo, hi = block_bootstrap_ic(gap.reindex(y.index), y, block=20, n_boot=5_000, seed=13)
14 |     rows.append({"horizon_ms": horizon_ms, "ic": round(ic, 3), "ci_lo": round(lo, 3), "ci_hi": round(hi, 3)})
15 | pd.DataFrame(rows).to_csv("out/ic_by_horizon.csv", index=False)
```

**File:** `out/ic_by_horizon.csv` (line numbers on the left)

```text
1 | horizon_ms,ic,ci_lo,ci_hi
2 | 100,0.052,0.045,0.059
3 | 1000,0.014,0.006,0.022
4 | 5000,0.004,-0.004,0.012
```
