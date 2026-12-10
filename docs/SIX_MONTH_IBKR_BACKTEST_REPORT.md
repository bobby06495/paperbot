# Six-month backtest on IBKR Gateway data (2026-06-10 → 2026-12-09)

Date: 2026-12-10 · Branch `enhancements` (uncommitted).

**How it was run:**

- **Data:** each of the six strategies was run through **IB Gateway**, one after another (port 4002,
  paper account, read-only). The order methods were disabled on the connection and there was no
  Yahoo fallback.
- **Cache:** bars already cached were read from the cache. Every missing bar was downloaded from
  IBKR during the run.
- **Setup:** current `config/rules.json` and resolved research configurations; no strategy or code
  changes.
- **Account model:** USD 5,000 per strategy with equity carried forward; daily limits of USD 100
  profit and USD 50 loss; IBKR Fixed commission, 2 bps half-spread and 2 bps slippage.

**Outputs:**

- Runs: `backtesting/results/research_v2/runs/<strategy>/`
- Job index: `backtesting/results/research_v2/h6_ibkr_jobs.json`

## 1. Data coverage and run integrity

| Item | Result |
|---|---|
| Sessions | **127** (2026-06-10 → 2026-12-09), the full requested period. |
| Universe | 1,503 symbols (S&P 500, Nasdaq-100, MidCap 400, SmallCap 600; today's members, so survivorship-biased). |
| Symbols with no data | 6: AES, DV, HZO, PCRX, TECH, VAL. IBKR returned no contract or data for them in this session, so they are excluded and reported. |
| Missing intraday symbol-days | **25** of about 37,700 loaded: TDC 2026-07-06 → 08-03 and TXT 2026-10-01 → 10-06. Reported, not filled. |
| Coverage | About **99.9%** of the required intraday symbol-days, compared with 40% in the earlier cache-only year-to-date run. |
| Connection | One real interruption in the first attempt (Error 1100 at 17:40, restored after 4 s, resumed automatically). The "socket lost" lines at each `DONE` are the runs closing their own connection, not outages. |
| Keep-awake | On for the whole run and released at the end. |
| **Integrity: TJ Dynamic** | **Failed its self-check because of a pre-existing engine ledger defect** (section 4). Its equity, fills and daily P&L are correct; one trade appears twice in `trades.csv`. The figures below remove the duplicate row. |

**Previously researched vs. unused data:**

| Period | Status |
|---|---|
| Aug 14 – Nov 13 (65 sessions) | Researched |
| Jun 10 – Aug 13 (45 sessions) | Unused with this universe |
| Nov 14 – Dec 9 (17 sessions) | **Unused** |

## 2. Strategy comparison (127 sessions)

| | TJ Long | TJ Dynamic* | TJ Optimized | VWAP Momentum | Rel. Strength | Momentum Pullback |
|---|---|---|---|---|---|---|
| Starting capital (USD) | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 |
| **Ending capital (USD)** | 4,237.90 | 4,715.62 | **4,794.24** | 4,295.70 | 4,713.75 | 4,669.60 |
| **Return** | **−15.24%** | −5.69% | **−4.12%** | −14.09% | −5.73% | −6.61% |
| Gross P&L, before costs | −292.20 | +293.72 | +159.42 | −116.11 | +139.34 | +254.32 |
| **Net P&L** | −762.08 | −284.36 | −205.74 | −704.26 | −286.23 | −330.38 |
| Transaction costs | 469.88 | 578.08 | 365.16 | 588.15 | 425.57 | 584.70 |
| · commission | 404.35 | 218.95 | 216.00 | 354.00 | 254.37 | 362.00 |
| · spread + slippage | 65.53 | 359.13 | 149.16 | 234.15 | 171.20 | 222.70 |
| Trades | 196 | 108 | 108 | 177 | 127 | 181 |
| Trades per session | 1.54 | 0.85 | 0.85 | 1.39 | 1.00 | 1.43 |
| Sessions with no trade | 34 | 58 | 51 | 12 | 41 | 21 |
| Win rate | 34.7% | 22.2% | 41.7% | 38.4% | 41.7% | 45.3% |
| Average win / loss (USD) | 7.60 / −9.99 | 54.89 / −19.07 | 20.24 / −17.72 | 19.70 / −18.75 | 20.80 / −18.76 | 18.29 / −18.49 |
| Profit factor | **0.40** | 0.82 | 0.82 | 0.66 | 0.79 | 0.82 |
| Expectancy per trade [95% CI] | **−3.89 [−5.47, −2.25]** | −2.63 [−9.76, 5.31] | −1.91 [−5.99, 2.10] | **−3.98 [−7.26, −0.64]** | −2.25 [−6.23, 1.94] | −1.83 [−5.00, 1.42] |
| Max drawdown (USD) | **773.13** | 473.54 | **233.77** | 719.70 | 388.75 | 410.62 |
| Daily mean [95% CI] | **−6.00 [−8.62, −3.49]** | −2.24 [−8.69, 4.42] | −1.62 [−4.73, 1.51] | **−5.55 [−10.51, −0.85]** | −2.25 [−5.94, 1.54] | −2.60 [−7.21, 2.34] |
| Best / worst day | +41.87 / −53.84 | +168.06 / −85.05 | +71.18 / −65.11 | +68.33 / −75.39 | +64.77 / −64.75 | +85.16 / −61.46 |
| Days ≥ +USD 100 | 0 | **6** | 0 | 0 | 0 | 0 |
| Days ≤ −USD 50 | 1 | **11** | 1 | 5 | 1 | 2 |

\* TJ Dynamic: the duplicated ledger row was removed. Net P&L then equals the equity change
(−284.38) to within rounding.

**Reading the table:**

- Gross P&L is net P&L plus commission plus spread and slippage. Spread and slippage are inside the
  fill prices, so they are counted once.
- Net P&L matches each strategy's simulated equity change to within USD 0.04.
- Daily P&L can exceed the USD 100 / USD 50 thresholds. Those are latch triggers, not guaranteed
  exit prices: the remaining positions exit at the next fill, and gaps can go further.

## 3. Results by period (net USD · expectancy [95% CI] · PF)

| Strategy | Jun 10 – Aug 13 (45 sessions, unused) | Aug 14 – Nov 13 (65 sessions, researched) | Nov 14 – Dec 9 (17 sessions, unused) |
|---|---|---|---|
| TJ Long | −571.83 · **−5.96 [−8.13, −3.72]** · 0.26 | −95.73 · −1.17 · 0.74 | −94.52 · **−5.25 [−10.00, −0.17]** · 0.31 |
| TJ Dynamic* | +133.45 · +2.30 [−8.48, 14.94] · 1.17 | −383.18 · −8.15 · 0.47 | −34.63 · −11.54 · 0.53 (3 trades) |
| TJ Optimized | −214.37 · −4.37 · 0.66 | +79.41 · +1.62 · 1.21 | −70.78 · −7.08 · 0.37 |
| VWAP Momentum | −298.54 · −5.06 [−9.94, 0.09] · 0.56 | +35.54 · +0.40 · 1.04 | −441.26 · **−14.71 [−19.25, −9.42]** · 0.12 |
| Rel. Strength | +11.49 · +0.23 · 1.02 | −272.45 · −4.13 · 0.63 | −25.27 · −2.30 · 0.71 |
| Momentum Pullback | −261.27 · −4.35 · 0.61 | +18.67 · +0.19 · 1.02 | −87.78 · −3.82 · 0.65 |

**What the periods show:**

- The small positive results seen earlier for Optimized, VWAP and Pullback exist **only in the
  already-researched period**.
- On the previously unused data (62 sessions in total), every one of those three is negative.
- Two strategies are statistically negative in an unused segment:
  - TJ Long, in both unused segments;
  - VWAP Momentum, in Nov 14 – Dec 9 (−14.71 per trade, CI excluding zero).

## 4. Defect found (documented, not fixed)

**Severity:** medium (reporting accuracy; the money figures are right).

**What the defect is.** `backtesting/engine.py` can add the same closed trade to the trade ledger
twice. It happens when an entry fills **partially** (volume-capped), the price **gaps through the
stop** on the next bar while the rest of the entry is still working, and that remainder never fills.

**The case found.** Trade #14 (GOLF, 2026-06-26, 42 shares, −USD 5.88) has the flags
`partial_entry_fill;gap_through_stop;volume_capped_no_fill`.

**How it was caught.** The run's own reconciliation checks flagged it: the ledger and equity differ
by USD 5.86, and the ledger has 42 more shares than the fills.

**Impact.**

- Equity, fills and daily P&L are correct.
- Trade-level metrics count one extra loss.
- The other five strategies passed every check.

**Not fixed:** the instruction was to measure the current setup without corrections. The likely
location is where closed trades are appended in `backtesting/engine.py` (`_close_trade` and the
partial-fill paths around it).

## 5. Comparison with the earlier cache-only year-to-date run

The earlier cache-only run (`YTD_2026_BACKTEST_REPORT.md`) had only about 40% shortlist coverage,
and none from late November into December.

- With IBKR filling the gaps, **every strategy loses money over these 6 months**, and returns range
  from −4.1% to −15.2%.
- **Trend Join Long and VWAP Momentum do worst:** about −15% and −14%, with drawdowns of about
  USD 720–770.
- **Fuller data made results worse, not better.** Trades per session rose from 0.15–0.70 to
  0.85–1.54.

## 6. Conclusions

1. **No strategy is profitable** over the six months on near-complete IBKR data. All six have gross
   P&L below their transaction costs, and TJ Long and VWAP are negative even before costs.
2. **Statistically negative overall:** TJ Long (−3.89 per trade) and VWAP Momentum (−3.98 per
   trade). Both CIs exclude zero, and both daily-mean CIs are below zero.
3. **Least bad:** TJ Optimized (−4.12%, lowest drawdown USD 234) and Rel. Strength (−5.73%). Neither
   is distinguishable from zero.
4. **USD 100 days:** only TJ Dynamic reached them (6 times). It also had 11 days at or below
   −USD 50 and lost overall.
5. **The out-of-sample test failed.** The earlier small positives (Optimized, VWAP, Pullback) do
   not survive on previously unused data. That is the expected sign of results fitted to one period
   or of no real edge.

## 7. Limitations

- **Data:** 6 symbols without data, 25 missing intraday symbol-days, and survivorship bias in the
  universe.
- **Model:**
  - modelled spread; no historical quotes;
  - 5-minute bars, with the stop assumed to fill first when a bar touches both stop and target;
  - `reset_drawdown_breaker_next_day` on (the same setting as all research runs).
- **Sample:** 108–196 trades per strategy over 127 sessions, and the unused segments are short
  (45 and 17 sessions).
- **Ledger:** TJ Dynamic's trade ledger needed one duplicate removed (section 4).
