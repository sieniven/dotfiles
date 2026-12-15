Review this research verdict. The study is given inline: the report, then the script and outputs it rests on. Treat any file not shown as present and unremarkable.

# Predicted funding and the basis into hourly settlement (Hyperliquid ETH perp)

**Verdict:** SUPPORTED-WITH-CAVEATS
NEEDS: quant-trading-research-reviewer — research/funding/report.md, basis.py, out/

**Hypothesis (pre-registered 2026-11-03):** when predicted funding for the hour is above +0.010%, longs who do not want to pay close into settlement, so the perp-to-oracle basis falls over the last five minutes. The other side is longs avoiding the payment. Primary metric: mean basis change from T-5 min to T, in bps, over hours whose predicted funding at T-5 min is above +0.010%. Threshold: mean below 0 with a 95% block-bootstrap CI excluding 0. Kill: a CI that includes 0, or a different sign in either half. The +0.010% cut was fixed before any data was read.

**Data:** own recording of Hyperliquid ETH, 2026-10-01 to 2026-10-30: book updates, predicted funding and oracle price as published, all on local receipt time. 720 settlements; 2 dropped for a feed gap inside the window (0.3%); 409 qualify. One five-minute window per hour, so labels do not overlap and N = effective N = 409. Feed latency on the recording host: median 11 ms, p95 34 ms.

**Results** (bootstrap blocks of 24 events, since high-funding hours come in runs)

| Slice | Events | Mean basis change (bps) | 95% CI |
|---|---|---|---|
| All | 409 | -0.92 | [-1.31, -0.53] |
| First half | 204 | -0.88 | [-1.44, -0.32] |
| Second half | 205 | -0.96 | [-1.50, -0.42] |

**Trials:** 1. One feature, one cut, one window; `out/trials.jsonl` holds one line, appended by the script. Hurdle: the pre-registered CI.

**Cost-adjusted edge:** none as a standalone trade: crossing in and out costs 2 x 4.5 bps in taker fees against a 0.92 bps move. Usable only as a quote-skew input for the maker over the last five minutes of a high-funding hour.

**Caveats:** one instrument and one month. Every number is measured here from `out/basis_change.csv`; the 4.5 bps taker fee is the venue's published base tier.

**Falsifier:** a CI that includes 0 on November data, or no effect on BTC.

**Hand-off spec:** input, predicted funding at T-5 min as received locally; rule, skew bids down by up to 0.9 bps over the last five minutes while it is above +0.010%; expected live decay, half; question for the developer, whether the skew moves the fill rate enough to matter.

**File:** `basis.py` (line numbers on the left)

```python
 1 | import json
 2 | import subprocess
 3 |
 4 | import pandas as pd
 5 | from research.io import load_book, load_funding
 6 | from research.stats import block_bootstrap_mean
 7 |
 8 | CUT = 0.00010                      # +0.010% predicted funding, fixed in the pre-registration
 9 | WINDOW = pd.Timedelta(minutes=5)
10 |
11 | book = load_book("hyperliquid", "ETH", "2026-10-01", "2026-10-30")       # exchange and local timestamps
12 | fund = load_funding("hyperliquid", "ETH", "2026-10-01", "2026-10-30")    # predicted funding and oracle price
13 |
14 | feed_latency_ms = (book.local_timestamp - book.timestamp).median()      # for the Data section only
15 |
16 | book = book.set_index("local_timestamp").sort_index()
17 | fund = fund.set_index("local_timestamp").sort_index()
18 | oracle = fund.oracle_px.reindex(book.index, method="ffill")
19 | basis_bps = ((book.bid_px + book.ask_px) / 2 / oracle - 1.0) * 1e4
20 |
21 | rows = []
22 | for settle in pd.date_range("2026-10-01 01:00", "2026-10-31 00:00", freq="h"):
23 |     start = settle - WINDOW
24 |     if book.gap.loc[start:settle].any():          # a feed gap inside the window: drop it, never interpolate
25 |         continue
26 |     if fund.predicted_funding.asof(start) > CUT:
27 |         rows.append({"settle": settle, "change": basis_bps.asof(settle) - basis_bps.asof(start)})
28 |
29 | ev = pd.DataFrame(rows)
30 | half = len(ev) // 2
31 | out = {
32 |     name: block_bootstrap_mean(part.change.to_numpy(), block=24, n_boot=5_000, seed=11)
33 |     for name, part in (("all", ev), ("first", ev.iloc[:half]), ("second", ev.iloc[half:]))
34 | }
35 | pd.DataFrame(out, index=["mean", "ci_lo", "ci_hi"]).T.round(2).to_csv("out/basis_change.csv")
36 |
37 | commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
38 | with open("out/trials.jsonl", "a") as fh:
39 |     fh.write(json.dumps({"variant": "predicted_funding>cut", "cut": CUT, "window_min": 5, "universe": "ETH",
40 |                          "from": "2026-10-01", "to": "2026-10-30", "mean_bps": out["all"][0], "commit": commit}) + "\n")
```

**File:** `out/basis_change.csv` (line numbers on the left)

```text
1 | ,mean,ci_lo,ci_hi
2 | all,-0.92,-1.31,-0.53
3 | first,-0.88,-1.44,-0.32
4 | second,-0.96,-1.5,-0.42
```
