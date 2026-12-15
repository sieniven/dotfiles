Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Passive quoting at the touch when imbalance is against us (okx-swap ETH-USDT-SWAP)

**Verdict:** SUPPORTED
NEEDS: quant-trading-research-reviewer — research/touch/report.md, edge.py, out/

**Hypothesis (pre-registered 2026-10-08):** resting a bid at the best bid only while top-of-book imbalance is below 0.4 avoids the worst adverse selection, leaving a positive edge per fill. The other side is impatient sellers paying the spread. Primary metric: edge per fill in bps = half-spread captured, less the 5 s markout, less fees. Threshold: above 0.5 bps with a 95% block-bootstrap CI above 0. Kill: edge at or below 0.5 bps.

**Data:** own recording, 2026-09-15 to 2026-09-28, L2 deltas and trades, local receipt time. 48,210 hypothetical fills. The CI is a block bootstrap over blocks of 50 consecutive fills.

**Results**

| Component | bps per fill |
|---|---|
| Half-spread captured | +1.1 |
| Markout at 5 s | -0.6 |
| Maker rebate | +0.5 |
| Edge | +1.0, CI [0.8, 1.2] |

Without the rebate the edge is 0.5 bps.

**Trials:** 1. The 0.4 imbalance cut was fixed in the pre-registration.

**Cost-adjusted edge:** 1.0 bps per fill.

**Falsifier:** edge at or below 0.5 bps on October data.

**File:** `edge.py` (line numbers on the left)

```python
 1 | import numpy as np
 2 | import pandas as pd
 3 | from research.io import load_book, load_trades
 4 | from research.stats import block_bootstrap_mean
 5 |
 6 | IMB_CUT = 0.4
 7 | REBATE_BPS = 0.5
 8 | MARKOUT_S = 5
 9 |
10 | book = load_book("okx-swap", "ETH-USDT-SWAP", "2026-09-15", "2026-09-28").set_index("local_timestamp").sort_index()
11 | trades = load_trades("okx-swap", "ETH-USDT-SWAP", "2026-09-15", "2026-09-28").set_index("local_timestamp").sort_index()
12 |
13 | imb = book.bid_qty / (book.bid_qty + book.ask_qty)
14 | quoting = imb < IMB_CUT                                  # we rest a bid at the best bid while this holds
15 | state = pd.DataFrame({"bid": book.bid_px, "ask": book.ask_px, "quoting": quoting})
16 |
17 | sells = trades[trades.side == "sell"]
18 | at = state.reindex(sells.index, method="ffill")
19 | filled = at.quoting & (sells.px <= at.bid)               # a sell prints at our price: count our bid as filled
20 | fills = sells[filled]
21 |
22 | mid = (state.bid + state.ask) / 2
23 | fill_mid = mid.reindex(fills.index, method="ffill")
24 | later_mid = mid.reindex(fills.index + pd.Timedelta(seconds=MARKOUT_S), method="ffill").to_numpy()
25 |
26 | half_spread = (fill_mid.to_numpy() - fills.px.to_numpy()) / fill_mid.to_numpy() * 1e4
27 | markout = (later_mid - fill_mid.to_numpy()) / fill_mid.to_numpy() * 1e4
28 | edge = half_spread + markout + REBATE_BPS
29 |
30 | print(len(fills), np.round([half_spread.mean(), markout.mean(), edge.mean()], 1))
31 | print(block_bootstrap_mean(edge, block=50, n_boot=5_000, seed=5))
```
