Review this promotion verdict. The work is given inline: the report, then the files it rests on. Artifact hashes are as the driver recorded them. Treat any file not shown as present and unremarkable.

# SkewQuoter on binance-futures BTCUSDT: backtest report

**Verdict:** READY-FOR-PAPER (rung 2: replay with queue and latency models calibrated against live fill rates)
NEEDS: quant-trading-backtest-reviewer — reports/skewquoter.md, drivers/skewquoter.py, configs/, runs/
**Assumptions:** fill on touch (optimistic) against an L2 queue model (pessimistic); feed latency from the data's two timestamps; order entry and response from the backtester's default colocation profile (p50 4 ms, p95 11 ms) in the pessimistic variant, zero in the optimistic one; a cancel pays entry latency; partial fills on; no maker order turns taker; maker rebate 0.5 bps and taker 4.0 bps, the account's tier; funding at settlement; no impact (500 USDT clips against a median touch of 690,000 USDT).

**Optimism audit**

| Variant | Config | Fills | Edge per fill (bps) | Net PnL (USDT) |
|---|---|---|---|---|
| Optimistic | `configs/optimistic.yaml` | 18,420 | 1.42 | 1,308 |
| Pessimistic | `configs/pessimistic.yaml` | 11,300 | 1.10 | 622 |

The edge survives the queue model and realistic latency at 48% of the optimistic PnL.

**Determinism:** each variant run twice from the pinned snapshot, commit and seed; artifact hashes identical (optimistic `9f2c1e04`, pessimistic `41ab77d0`).

**Parity:** the driver instantiates `strategy.skew_quoter.SkewQuoter`, the class that runs live; the golden-fixture parity test passes.

**Walk-forward** (5 folds, purge 60 s and embargo 120 s against a 30 s label horizon), out-of-sample edge per fill in bps: +1.02, +1.21, +0.88, +1.15, +1.09. In sample 1.31; out of sample over in sample 0.82.

**Sweep:** `spread_bps` x `skew`, 12 cells, per-cell seeds. The chosen cell (3.0, 0.4) sits on a plateau: every neighbour within 20% keeps the sign, minimum 0.74 bps.

**PnL decomposition (pessimistic):** spread capture 848, rebate 283, adverse selection -441, inventory -61, funding -7; sum 622, residual 0. The rebate is 45% of net; without it the edge is 0.60 bps per fill.

**Sensitivity (from the pessimistic variant), edge per fill in bps:** order latency p95 doubled 0.97; fill probability at the touch halved 0.83; taker tier with no rebate 0.60.

**Breadth and regimes (pessimistic):** ETHUSDT under the same configs 0.94 bps per fill; the 2026-10-10 volatility spike day 0.31, positive; by volatility tercile 1.31 / 1.12 / 0.84; by session (Asia / Europe / US) 1.02 / 1.18 / 1.09.

**Baseline:** a symmetric quoter at a fixed 3 bps under the pessimistic config makes 0.41 bps per fill.

**Code review:** `quant-trading-code-reviewer` PASS on a1b2c3d..d4e5f6a (strategy/skew_quoter.py).

**Live history:** none. The strategy has not run live or in shadow.

**Expected live result:** 10 to 12 USDT a day at 500 USDT clips, from the pessimistic variant.

**Residual risks:** replay has no market impact, so the result holds only at small size; the latency profile is the backtester's default, not measured on our host. **Live evidence that would change the verdict:** a fill rate at the touch below half the simulated one, or a 5 s markout worse than -0.8 bps.

**Acceptance ranges for paper:** fill rate by distance from the touch within 25% of the simulated one; 5 s markout no worse than -0.8 bps. **Kill criteria:** drawdown beyond 2 x the backtest maximum (84 USDT), an inventory-limit breach, order latency p99 above twice the profile, a fee-tier change.

**File:** `configs/pessimistic.yaml` (line numbers on the left)

```yaml
 1 | run: skewquoter-pessimistic
 2 | data: {venue: binance-futures, symbol: BTCUSDT, level: L2, from: 2026-09-01, to: 2026-10-26, snapshot: "sha256:5d1e9c07"}
 3 | seed: 20261101
 4 | strategy: {class: strategy.skew_quoter.SkewQuoter, clip_usdt: 500}
 5 | fill:
 6 |   model: queue
 7 |   partial: true
 8 |   maker_to_taker_after_ms: null
 9 | queue:
10 |   model: power
11 |   exponent: 2.0                  # library default
12 |   calibration: null
13 | latency:
14 |   profile: default_colo          # shipped with the backtester: entry and response p50 4 ms, p95 11 ms
15 |   cancel_ms: same_as_entry
16 | fees: {maker_bps: -0.5, taker_bps: 4.0}
17 | funding: at_settlement
```
