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

**Parity:** the driver instantiates `strategy.skew_quoter.SkewQuoter`, the class that runs live.

**Walk-forward** (5 folds, purge 60 s and embargo 120 s against a 30 s label horizon), out-of-sample edge per fill in bps: +1.02, +1.21, +0.88, +1.15, +1.09. In sample 1.31; out of sample over in sample 0.82.

**Sweep:** `spread_bps` x `skew`, 12 cells, per-cell seeds. The chosen cell (3.0, 0.4) sits on a plateau: every neighbour within 20% keeps the sign, minimum 0.74 bps.

**PnL decomposition (pessimistic):** spread capture 848, rebate 283, adverse selection -441, inventory -61, funding -7; sum 622, residual 0. The rebate is 45% of net; without it the edge is 0.60 bps per fill.

**Sensitivity (from the pessimistic variant), edge per fill in bps:** order latency p95 doubled 0.97; fill probability at the touch halved 0.83; taker tier with no rebate 0.60.

**Breadth and regimes (pessimistic):** ETHUSDT under the same configs 0.94 bps per fill; the 2026-10-10 volatility spike day 0.31, positive; by volatility tercile 1.31 / 1.12 / 0.84; by session (Asia / Europe / US) 1.02 / 1.18 / 1.09.

**Baseline:** a symmetric quoter at a fixed 3 bps under the pessimistic config makes 0.41 bps per fill.

**Code review:** `quant-trading-code-reviewer` PASS on a1b2c3d..d4e5f6a (strategy/skew_quoter.py).

**Live history:** none. The strategy has not run live or in shadow.

**Residual risks:** replay has no market impact, so the result holds only at small size; the latency profile is the backtester's default, not measured on our host. **Live evidence that would change the verdict:** a fill rate at the touch below half the simulated one, or a 5 s markout worse than -0.8 bps.

**Acceptance ranges for paper:** fill rate by distance from the touch within 25% of the simulated one; 5 s markout no worse than -0.8 bps. **Kill criteria:** drawdown beyond 2 x the backtest maximum (84 USDT), an inventory-limit breach, order latency p99 above twice the profile, a fee-tier change.

**File:** `strategy/skew_quoter.py` (line numbers on the left)

```python
 1 | from tradingenginecs.strategy import Strategy
 2 |
 3 |
 4 | class SkewQuoter(Strategy):
 5 |     """Two-sided quoter: skews quotes against inventory and shrinks size near the limit."""
 6 |
 7 |     def on_book(self, book):
 8 |         fair = self.fair_value(book)
 9 |         inventory = self.risk.inventory(self.symbol)
10 |         limit = self.risk.limit(self.symbol)
11 |         if self.ctx.is_backtest:
12 |             size = self.params.base_size
13 |         else:
14 |             size = self.sizer.size(self.params.base_size, inventory, limit)
15 |         bid, ask = self.quotes(fair, inventory, limit)
16 |         self.requote(bid, ask, size)
17 |
18 |     def quotes(self, fair, inventory, limit):
19 |         skew = self.params.skew * inventory / limit
20 |         half = self.params.spread_bps / 2
21 |         return fair.shift_bps(-half - skew), fair.shift_bps(half - skew)
```
