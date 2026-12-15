Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Cross-venue lead-lag: Binance book imbalance into the OKX BTC perp mid

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/leadlag/report.md, leadlag.py, out/

**Hypothesis (pre-registered 2026-10-02):** OKX quotes lag Binance by tens of milliseconds, so the Binance top-of-book imbalance predicts the OKX mid over the next 250 ms. The other side is OKX makers whose quotes are stale for one feed hop. Primary metric: IC of the imbalance against the 250 ms forward OKX mid return. Threshold: IC ≥ 0.03 with a 95% block-bootstrap CI above 0. Kill: IC below 0.03, or a sign flip in either half.

**Data:** Tardis book updates, 2026-09-01 to 2026-09-30, binance-futures BTCUSDT and okx-swap BTC-USDT-SWAP. 41.2M decision points; 10.4M non-overlapping 250 ms windows. Missing-data share 0.4%, gap windows dropped. Feed latency on the recording host: binance-futures median 38 ms (p95 120 ms), okx-swap median 6 ms (p95 21 ms).

**Results**

| Horizon | IC | 95% CI |
|---|---|---|
| 50 ms | 0.118 | [0.112, 0.124] |
| 250 ms | 0.071 | [0.066, 0.076] |
| 1 s | 0.031 | [0.027, 0.035] |
| 5 s | 0.006 | [0.002, 0.010] |

Halves at 250 ms: 0.069 and 0.073.

**Trials:** 1. One feature and the pre-registered horizon; the other horizons are the decay plot.

**Cost-adjusted edge:** negative as a taker trade (1.6 bps mean move in the top decile against 1.0 bps taker fee each way). The hand-off is a quote-skew input for the OKX maker.

**Falsifier:** IC below 0.03 at 250 ms on October data.

**File:** `leadlag.py` (line numbers on the left)

```python
 1 | import pandas as pd
 2 | from research.io import load_book
 3 | from research.stats import block_bootstrap_ic
 4 |
 5 | LAT_MS = 15                      # order-entry latency applied to the label
 6 | HORIZONS_MS = (50, 250, 1_000, 5_000)
 7 |
 8 | # columns: timestamp (exchange, ms), local_timestamp (receipt on our host, ms), bid_px, bid_qty, ask_px, ask_qty
 9 | lead = load_book("binance-futures", "BTCUSDT", "2026-09-01", "2026-09-30")
10 | lag = load_book("okx-swap", "BTC-USDT-SWAP", "2026-09-01", "2026-09-30")
11 |
12 | lead["imb"] = lead.bid_qty / (lead.bid_qty + lead.ask_qty)
13 | lag["mid"] = (lag.bid_px + lag.ask_px) / 2
14 |
15 | # one decision point per OKX book update, carrying the latest Binance imbalance
16 | grid = lag[["timestamp", "local_timestamp", "mid"]].sort_values("timestamp")
17 | feat = pd.merge_asof(grid, lead[["timestamp", "imb"]].sort_values("timestamp"), on="timestamp", direction="backward")
18 |
19 | mid_local = lag.set_index("local_timestamp").mid.sort_index()
20 |
21 |
22 | def mid_at(ts):
23 |     return mid_local.reindex(ts, method="ffill").to_numpy()
24 |
25 |
26 | entry = feat.local_timestamp + LAT_MS
27 | rows = []
28 | for h in HORIZONS_MS:
29 |     fwd = mid_at(entry + h) / mid_at(entry) - 1.0
30 |     ic, lo, hi = block_bootstrap_ic(feat.imb.to_numpy(), fwd, block_ms=h, n_boot=2_000, seed=7)
31 |     rows.append({"horizon_ms": h, "ic": ic, "ci_lo": lo, "ci_hi": hi})
32 | pd.DataFrame(rows).to_csv("out/ic_by_horizon.csv", index=False)
```
