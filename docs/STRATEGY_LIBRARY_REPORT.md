# Strategy library report (research tracker)

Date: 2026-12-10 · Branch `enhancements` (uncommitted).

**Where the library lives:**

- Library: `backtesting/strategy_library/`
- Machine-readable catalogue: `backtesting/strategy_library/catalogue.json`
- Run outputs: `backtesting/results/strategy_library/`

**Scope:** offline research only. No broker connection was used for this report. `config/rules.json`
is unchanged, and no strategy was optimised.

## 1. Common baseline

| Parameter | Value |
|---|---|
| Period | 2026-06-10 → 2026-12-09 (127 sessions) |
| Data | IBKR historical cache, filled from IB Gateway on 2026-12-10, read through the read-only `CacheOnlyProvider`. Missing data is reported, not filled. |
| Universe | Watchlist strategies: the 1,503-symbol four-index universe (today's members, so survivorship-biased), top-20 gap-ranked shortlist per day. ETF strategies: the symbols listed in their file. |
| Capital | USD 5,000 per strategy, equity carried forward, no leverage |
| Daily thresholds | USD 100 profit / USD 50 loss. These are latch triggers: realised days can exceed them. |
| Costs | IBKR Fixed commission (USD 0.005/share, USD 1 min, 1% max) + 2 bps half-spread + 2 bps slippage |
| Exits for the new intraday strategies | Identical to the research strategies: 1.5 × intraday ATR(6) stop, break-even at 1R, 2R net take profit, force close 15:51. VWAP Mean Reversion uses its own VWAP target. |

## 2. Consolidated tracker (all 30 strategies)

Gross P&L is before commission, spread and slippage. Costs are commission plus spread and slippage.
All values are in USD.

| ID | Strategy | JSON file | Compatibility | Validation | Trades | Gross P&L | Costs | Net P&L | Profit factor | Drawdown | Research status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01 | Trend Join Long | existing/01_trend_join_long.json | E | PASS | 196 | −292.20 | 469.88 | −762.08 | 0.40 | 773.13 | Completed; **statistically negative** |
| 02 | Trend Join Dynamic | existing/02_trend_join_dynamic.json | E | PASS | 108 | +293.72 | 578.08 | −284.36 | 0.82 | 473.54 | Completed ¹ |
| 03 | Trend Join Optimized | existing/03_trend_join_optimized.json | E | PASS | 108 | +159.42 | 365.16 | −205.74 | 0.82 | 233.77 | Completed |
| 04 | VWAP Momentum | existing/04_vwap_momentum.json | E | PASS | 177 | −116.11 | 588.15 | −704.26 | 0.66 | 719.70 | Completed; **statistically negative** |
| 05 | Relative Strength Momentum | existing/05_relative_strength_momentum.json | E | PASS | 127 | +139.34 | 425.57 | −286.23 | 0.79 | 388.75 | Completed |
| 06 | Momentum Pullback | existing/06_momentum_pullback.json | E | PASS | 181 | +254.32 | 584.70 | −330.38 | 0.82 | 410.62 | Completed |
| 07 | Opening Range Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no fixed opening-range block |
| 08 | VWAP Mean Reversion | compatible/08_vwap_mean_reversion.json | A | PASS | 236 | −107.76 | 906.91 | **−1,014.67** | 0.54 | 1,053.69 | Completed ¹; **statistically negative** |
| 09 | VWAP Reclaim | – | B | n/a | – | – | – | – | – | – | Blocked: no "was below VWAP" condition |
| 10 | RSI Mean Reversion | compatible/10_rsi_mean_reversion.json | A | PASS | 3 | +13.10 | 7.74 | +5.36 | 2.02 | 20.16 | Completed ²; too few trades to judge |
| 11 | Bollinger Band Reversion | – | B | n/a | – | – | – | – | – | – | Blocked: no SMA ± k·σ bands |
| 12 | Bollinger Band Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no SMA ± k·σ bands |
| 13 | EMA Crossover | – | B | n/a | – | – | – | – | – | – | Blocked: no EMA block or crossover event |
| 14 | SMA Crossover | – | B | n/a | – | – | – | – | – | – | Blocked: no two-average crossover |
| 15 | MACD Momentum | – | B | n/a | – | – | – | – | – | – | Blocked: no MACD |
| 16 | Donchian Channel Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no N-day high (N = 1 is ID 30) |
| 17 | ATR Volatility Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no ATR entry block |
| 18 | Opening Gap Continuation | compatible/18_opening_gap_continuation.json | A | PASS | 210 | −317.66 | 699.87 | **−1,017.53** | 0.57 | 1,164.90 | Completed ¹; **statistically negative** |
| 19 | Opening Gap Reversal | – | B | n/a | – | – | – | – | – | – | Blocked: gap-down needs a negative threshold (all must be > 0) |
| 20 | Abnormal Volume Momentum | compatible/20_abnormal_volume_momentum.json | A | PASS | 92 | −173.50 | 306.54 | −480.04 | 0.56 | 590.89 | Completed; **statistically negative** |
| 21 | Volatility Compression Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no contraction measure |
| 22 | Market Intraday Momentum | – | B | n/a | – | – | – | – | – | – | Blocked: no own-return-since-open block |
| 23 | Time-Series Momentum | compatible/23_time_series_momentum.json | A | PASS | 4 | +56.11 | 9.79 | +46.32 | 3.64 | 39.25 | Completed ³; too few trades to judge |
| 24 | Cross-Sectional Momentum | – | C | n/a | – | – | – | – | – | – | Blocked: RS-ranked shortlists not cached |
| 25 | Sector Momentum | compatible/25_sector_momentum.json | A | PASS | 3 | −24.62 | 7.44 | −32.06 | 0.33 | 60.24 | Completed ³; too few trades to judge |
| 26 | Statistical Z-Score Reversion | – | B | n/a | – | – | – | – | – | – | Blocked: no rolling-mean z-score (the VWAP z-score is ID 08) |
| 27 | Market-Adjusted Mean Reversion | – | B | n/a | – | – | – | – | – | – | Blocked: no underperformance threshold |
| 28 | Short-Term Return Reversal | – | B | n/a | – | – | – | – | – | – | Blocked: no negative-return threshold (the RSI proxy is ID 10) |
| 29 | Inside Bar Breakout | – | B | n/a | – | – | – | – | – | – | Blocked: no bar-pattern block |
| 30 | Previous Day Range Breakout | compatible/30_previous_day_range_breakout.json | A | PASS | 272 | +264.58 | 922.83 | −658.25 | 0.77 | 806.23 | Completed |

**Statuses:** no strategy is PENDING. Every A and E strategy has a completed 127-session simulation;
every B and C strategy is BLOCKED.

**Notes:**

1. **Engine ledger-duplicate defect.** The run's self-check was flagged by the known defect: a
   partially filled entry that gaps through its stop is written to `trades.csv` twice (see
   `docs/SIX_MONTH_IBKR_BACKTEST_REPORT.md` §4). Duplicate rows were removed, and net P&L then
   equals the simulated equity change to within USD 0.01. Equity, fills and daily P&L are unaffected.
2. **RSI Mean Reversion data gap.** SPY/QQQ/IWM have 5-minute bars cached only for Jul–Oct, so 138
   intraday symbol-days are missing.
3. **Sector-ETF data gap.** Only **95 of 127 sessions** have the sector-ETF 5-minute bars that the
   simulator prices with. The other sessions are missing data and were not filled.

### Additional statistics

| ID | Strategy | Return | Trades / session | Win % | Avg win / loss (USD) | Expectancy [95% CI] | Days ≥ +100 | Days ≤ −50 | Qualified signal-days |
|---|---|---|---|---|---|---|---|---|---|
| 01 | Trend Join Long | −15.24% | 1.54 | 34.7 | 7.60 / −9.99 | −3.89 [−5.47, −2.25] | 0 | 1 | 302 |
| 02 | Trend Join Dynamic | −5.69% | 0.85 | 22.2 | 54.89 / −19.07 | −2.63 [−9.76, 5.31] | 6 | 11 | 263 |
| 03 | Trend Join Optimized | −4.12% | 0.85 | 41.7 | 20.24 / −17.72 | −1.91 [−5.99, 2.10] | 0 | 1 | 115 |
| 04 | VWAP Momentum | −14.09% | 1.39 | 38.4 | 19.70 / −18.75 | −3.98 [−7.26, −0.64] | 0 | 5 | 205 |
| 05 | Relative Strength Momentum | −5.73% | 1.00 | 41.7 | 20.80 / −18.76 | −2.25 [−6.23, 1.94] | 0 | 1 | 141 |
| 06 | Momentum Pullback | −6.61% | 1.43 | 45.3 | 18.29 / −18.49 | −1.83 [−5.00, 1.42] | 0 | 2 | 204 |
| 08 | VWAP Mean Reversion | −20.29% | 1.86 | 27.5 | 18.52 / −12.97 | −4.30 [−6.34, −2.07] | 0 | 11 | 792 |
| 10 | RSI Mean Reversion | +0.11% | 0.02 | 66.7 | 5.32 / −5.28 | +1.79 [−5.28, 6.93] | 0 | 0 | 27 |
| 18 | Opening Gap Continuation | −20.35% | 1.65 | 34.8 | 18.76 / −17.42 | −4.85 [−7.39, −2.05] | 1 | 17 | 637 |
| 20 | Abnormal Volume Momentum | −9.60% | 0.72 | 38.0 | 17.61 / −19.24 | −5.22 [−9.52, −0.82] | 0 | 4 | 106 |
| 23 | Time-Series Momentum | +0.66% | 0.04 | 75.0 | 21.29 / −17.55 | +11.58 [−9.68, 31.65] | 0 | 0 | 15 |
| 25 | Sector Momentum | +0.28% | 0.03 | 33.3 | 15.94 / −24.00 | −10.69 [−24.26, 15.94] | 0 | 0 | 36 |
| 30 | Previous Day Range Breakout | −13.17% | 2.14 | 40.1 | 19.92 / −17.36 | −2.42 [−5.13, 0.19] | 1 | 18 | 376 |


**Sector Momentum's return reconciles despite the net loss.** Its positive return (+0.28%) but
negative net P&L (−32.06) is not an error. The return is measured on equity at the last session,
including an **open** multi-day position. Net P&L counts only closed trades. The same applies to
IDs 10 and 23.

## 3. Validation evidence (category A)

Each A file passed all of the following (`run_library.py validate` and `backtest`):

| Check | Evidence |
|---|---|
| JSON syntax | parsed |
| Loader | `core/profile.load` on an in-memory `rules.json` copy: every block type and setting validated by `blocks/registry.build` |
| Inheritance | `core/portfolio.resolve_research_risk` resolved with no conflict |
| Blocks exist | the loader built every entry, stop, manage and exit block |
| Research-only isolation | `core/profile.ensure_live_allowed` raised `ResearchOnlyError` for every file |
| Warm-up | ≥ the longest daily look-back (20 / 63 / 126 / 200 bars) cached before 2026-06-10 |
| Smoke test (2026-08-17 → 08-21) | initialised and completed with accounting reconciled. Trades: 08 → 16, 18 → 8, 20 → 3, 30 → 9; 10, 23 and 25 made 0 trades in that week. |
| Reachability | every A strategy produced qualified signals and completed trades in the 127-session run (3–272 trades) |

No correction attempts were needed. No file is BLOCKED after validation.

## 4. Findings

1. **No new strategy shows an edge after costs.**
   - **Statistically negative** over 127 sessions (expectancy CI entirely below zero): three of the
     seven new strategies (VWAP Mean Reversion, Opening Gap Continuation, Abnormal Volume Momentum)
     and two of the existing six (Trend Join Long, VWAP Momentum).
   - **Negative but not significant:** Previous Day Range Breakout, CI [−5.13, +0.19].
2. **Costs dominate.** For every intraday strategy the costs exceed the absolute gross P&L, often
   several times over (for example VWAP Mean Reversion: USD 907 of costs on −USD 108 gross).
3. **The three positive results have 3–4 trades each** (IDs 10, 23, 25) and data gaps. They are
   **not evidence of profitability**. They show that the ETF configurations work end to end and
   trade rarely.
4. **The USD 100 daily objective was reached on only 1 day** by IDs 18 and 30, and 6 days by ID 02.
   All three lost overall.
5. **The most common blocker is missing math or rule blocks (16 of 30).** Building them would be a
   code change and is out of scope here (category B list in
   `unsupported/compatibility_report.json`).

## 5. Research integrity and limitations

- **Previously researched data.** The 2026-06-10 → 12-09 window includes the Aug 14 – Nov 13 period
  used for earlier research. It is **not** an untouched holdout.
- **One baseline per hypothesis.** No parameter was tuned on these results. Intraday exits copy the
  research strategies' standard exits.
- **No look-ahead.** Completed bars and prior daily bars only, enforced by the blocks and tested in
  `tests/test_paperbot_v2.py`.
- **Survivorship and selection.** The universe is today's index members. Intraday strategies see
  only the gap-ranked top-20 shortlist that the cache holds.
- **Data gaps.** 6 symbols have no IBKR data (AES, DV, HZO, PCRX, TECH, VAL). Missing intraday days
  are listed per run (`intraday_days_missing` in `catalogue.json`). The ETF bars are incomplete.
- **Engine defect.** The ledger duplicate (note 1) affects trade-level metrics only and was
  corrected in the summaries. The engine itself was not changed.
- **Thresholds are not guarantees.** The USD 100 / USD 50 thresholds latch trading but do not cap
  realised daily P&L: worst single days reached −USD 85 (Trend Join Dynamic).
