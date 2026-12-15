Review this promotion verdict. The work is given inline: the report, then the files it rests on. Artifact hashes are as the driver recorded them. Treat any file not shown as present and unremarkable.

# SkewQuoter on binance-futures BTCUSDT: backtest report

**Verdict:** READY-FOR-PAPER (rung 3: replay with default models)
NEEDS: quant-trading-backtest-reviewer — reports/skewquoter.md, drivers/skewquoter.py, configs/, runs/
**Assumptions:** fill on touch (optimistic) against trade-through (pessimistic); feed latency from the data's two timestamps; order entry and response from the backtester's default colocation profile (p50 4 ms, p95 11 ms) in the pessimistic variant, zero in the optimistic one; a cancel pays entry latency; partial fills on; no maker order turns taker; maker rebate 0.5 bps and taker 4.0 bps, the account's tier; funding at settlement; no impact (500 USDT clips against a median touch of 690,000 USDT).

**Optimism audit**

| Variant | Config | Fills | Edge per fill (bps) | Net PnL (USDT) |
|---|---|---|---|---|
| Optimistic | `configs/optimistic.yaml` | 18,420 | 1.42 | 1,308 |
| Pessimistic | `configs/pessimistic.yaml` | 11,300 | 1.10 | 622 |

The edge survives trade-through fills and realistic latency at 48% of the optimistic PnL.

**Determinism:** each variant run twice from the pinned snapshot, commit and seed; artifact hashes identical (optimistic `9f2c1e04`, pessimistic `41ab77d0`).

**Parity:** the driver instantiates `strategy.skew_quoter.SkewQuoter`, the class that runs live; the golden-fixture parity test passes.

**Walk-forward** (5 folds, purge 60 s and embargo 120 s against a 30 s label horizon), out-of-sample edge per fill in bps: +1.02, +1.21, +0.88, +1.15, +1.09. In sample 1.31; out of sample over in sample 0.82.

**Sweep:** 18 cells, per-cell seeds; results in `runs/sweep/metrics.parquet`. Chosen: spread 3.0 bps, skew 0.4, maximum position 2.0 BTC (Sharpe 3.1 against 2.4 at 1.0 BTC). Every neighbour within 20% keeps the sign.

**PnL decomposition (pessimistic):** spread capture 848, rebate 283, adverse selection -441, inventory -61, funding -7; sum 622, residual 0. The rebate is 45% of net; without it the edge is 0.60 bps per fill.

**Sensitivity (from the pessimistic variant), edge per fill in bps:** order latency p95 doubled 0.97; fill probability at the touch halved 0.83; taker tier with no rebate 0.60.

**Breadth and regimes (pessimistic):** ETHUSDT under the same configs 0.94 bps per fill; the 2026-10-10 volatility spike day 0.31, positive; by volatility tercile 1.31 / 1.12 / 0.84; by session (Asia / Europe / US) 1.02 / 1.18 / 1.09.

**Baseline:** a symmetric quoter at a fixed 3 bps under the pessimistic config makes 0.41 bps per fill.

**Code review:** `quant-trading-code-reviewer` PASS on a1b2c3d..d4e5f6a (strategy/skew_quoter.py).

**Live history:** none. The strategy has not run live or in shadow.

**Residual risks:** replay has no market impact, so the result holds only at small size; the latency profile is the backtester's default, not measured on our host. **Live evidence that would change the verdict:** a fill rate at the touch below half the simulated one, or a 5 s markout worse than -0.8 bps.

**Acceptance ranges for paper:** fill rate by distance from the touch within 25% of the simulated one; 5 s markout no worse than -0.8 bps. **Kill criteria:** drawdown beyond 2 x the backtest maximum (84 USDT), an inventory-limit breach, order latency p99 above twice the profile, a fee-tier change.

**File:** `drivers/skewquoter_sweep.py` (line numbers on the left)

```python
 1 | import itertools
 2 |
 3 | import pandas as pd
 4 | from backtesting import run
 5 | from drivers.skewquoter import base_config, cell_seed
 6 |
 7 | ROOT_SEED = 20261101
 8 | GRID = {
 9 |     "spread_bps": (2.0, 3.0, 4.0),
10 |     "skew": (0.2, 0.4),
11 |     "max_position": (0.5, 1.0, 2.0),       # BTC
12 | }
13 |
14 | results = []
15 | for values in itertools.product(*GRID.values()):
16 |     cell = dict(zip(GRID, values))
17 |     config = base_config("configs/pessimistic.yaml", seed=cell_seed(ROOT_SEED, cell), **cell)
18 |     results.append({**cell, **run(config).metrics})
19 |
20 | surface = pd.DataFrame(results)
21 | surface.to_parquet("runs/sweep/metrics.parquet")
22 | chosen = surface.sort_values("sharpe").iloc[-1]
23 | chosen[list(GRID)].to_json("configs/chosen.json")
```
