# Year-to-date 2026 backtest: current Paperbot setup

Date: 2026-12-10 · Branch `enhancements` (uncommitted). This is an offline replay of the IBKR cache.

**How it was run:**

- **Offline:** no broker connection, no orders, no strategy or configuration changes.
- **Setup:** the current `config/rules.json` and the resolved research configurations
  (`resolve_research_risk`), through the existing harness and backtest engine.
- **Strategies:** six, each simulated independently from USD 5,000.
- **Equity carried forward between sessions.**
- **Daily limits:** USD 100 profit and USD 50 loss, latched per strategy.
- **Costs:** IBKR Fixed commission, 2 bps half-spread and 2 bps slippage.

**Outputs:**

- Run folders: `backtesting/results/research_v2/runs/<strategy>/` (job index `ytd_jobs.json`)
- Coverage audit: `backtesting/results/research_v2/ytd_coverage.txt`

> **Read this first: the YTD figures are not a clean full-year test.** The cache fully covers only
> about 65 of 227 sessions (2026-08-14 → 2026-11-13), and that is the period already used for
> research. From January to July only 2–25% of each day's 20-stock shortlist was ever downloaded.
> The missing names are reported as missing data, never filled in, so those months test each
> strategy on a small, non-random subset of its intended candidates. **There is no data for
> 2026-11-26 → 2026-12-09.**

## 1. Coverage audit (before execution)

| Item | Result |
|---|---|
| Requested period | 2026-01-01 → 2026-12-09 |
| **Simulated period** | **2026-01-02 → 2026-11-25, 227 sessions.** The cache ends 2026-11-25. Dec 1–9 is **not covered** (no daily or intraday bars). |
| Universe | 1,503 symbols (S&P 500, Nasdaq-100, S&P MidCap 400, S&P SmallCap 600; today's members, so survivorship-biased). 1,500 have daily bars. **Missing daily:** `BF B`, `BRK B`, `MOG A`, excluded and reported. |
| Indicator warm-up | 1,483 of 1,500 symbols have daily history before 2025-02-01 (200-day SMA and the 420-day loader warm-up). SPY daily 2023-11-09 → 2026-11-25. |
| Benchmark intraday (SPY 5m) | Jul–Oct only, 81 days. None of the six configurations uses intraday SPY. RSM uses daily SPY, which is fully covered. |
| Shortlist coverage, trend-join rules (gap ≥ 1.5%, price ≥ 3) | **1,781 of 4,447 symbol-days cached (40.0%).** 65 complete sessions, all in Aug–Nov. |
| Shortlist coverage, research rules (gap ≥ 0, price ≥ 5) | **1,808 of 4,540 (39.8%).** 60 complete sessions. |
| Missing intraday symbol-days requested during the runs | 40,513 (trend-join) / 41,280 (research), including RVOL look-back days. **All reported, none filled.** |

**Coverage by month** (shortlist symbol-days cached / needed, complete sessions in brackets):

| Month | Trend-join shortlist | Research shortlist |
|---|---|---|
| Jan | 35/399 (0) | 35/400 (0) |
| Feb | 31/378 (0) | 31/380 (0) |
| Mar | 27/419 (0) | 28/440 (0) |
| Apr | 42/416 (0) | 42/420 (0) |
| May | 60/400 (0) | 60/400 (0) |
| Jun | 82/420 (0) | 81/420 (0) |
| Jul | 107/440 (0) | 107/440 (0) |
| Aug | 324/420 (12) | 324/420 (12) |
| Sep | 417/417 (21) | 418/420 (19) |
| Oct | 419/419 (22) | 440/440 (22) |
| Nov (to the 25th) | 237/319 (10) | 242/360 (7) |

**Previously researched vs. unused periods:**

| Period | Status |
|---|---|
| 2026-08-14 → 11-13 (65 sessions) | **Researched.** The 1,503-symbol regression dataset, used for all earlier work. |
| 2026-01-02 → 08-13 (154 sessions) | **Unused with this universe**, but data-impaired (2–25% coverage before August). May 27 – Aug 13 was used earlier with a 100-stock list. |
| 2026-11-14 → 11-25 (8 sessions) | **Unused with this universe**, data-impaired (0–10 of 20 names cached). |

## 2. Consolidated strategy comparison (full simulated period, 227 sessions)

| | TJ Long | TJ Dynamic | TJ Optimized | VWAP Momentum | Rel. Strength | Momentum Pullback |
|---|---|---|---|---|---|---|
| Starting capital (USD) | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 | 5,000.00 |
| **Ending capital (USD)** | 4,707.80 | 4,663.46 | 4,716.58 | 4,783.37 | 4,625.07 | **5,013.80** |
| **Return** | −5.84% | −6.73% | −5.67% | −4.33% | **−7.50%** | **+0.28%** |
| Gross P&L, before costs | +56.47 | −170.95 | −20.06 | +274.27 | −31.69 | +534.97 |
| **Net P&L, after costs** | −292.16 | −336.55 | −283.42 | −216.61 | −374.92 | **+13.86** |
| Total transaction costs | 348.63 | 165.60 | 263.36 | 490.88 | 343.23 | 521.11 |
| · commission | 298.00 | 66.00 | 152.00 | 292.00 | 212.00 | 316.00 |
| · spread + slippage | 50.63 | 99.60 | 111.36 | 198.88 | 131.23 | 205.11 |
| Total trades | 144 | 33 | 76 | 146 | 106 | 158 |
| Trades per session | 0.63 | 0.15 | 0.33 | 0.64 | 0.47 | 0.70 |
| Sessions with no trade | 144 | 200 | 163 | 108 | 147 | 119 |
| Win rate | 41.0% | 15.2% | 39.5% | 45.2% | 44.3% | 46.8% |
| Average winning trade | +8.07 | +54.48 | +16.12 | +19.26 | +15.03 | +20.46 |
| Average losing trade | −9.04 | −21.75 | −16.67 | −18.60 | −18.32 | −17.86 |
| **Profit factor** | 0.62 | 0.45 | 0.63 | 0.85 | 0.65 | **1.01** |
| Expectancy per trade [95% CI] | **−2.03 [−3.86, −0.17]** | −10.20 [−20.64, 3.07] | −3.73 [−8.14, 0.62] | −1.48 [−4.96, 2.22] | −3.54 [−7.38, 0.65] | +0.09 [−3.54, 3.74] |
| Max drawdown (USD) | 366.47 | 336.54 | 361.58 | 311.07 | 425.26 | 330.61 |
| Best / worst day | +46.64 / −45.35 | +106.43 / −56.45 | +70.34 / −26.15 | +68.33 / −67.08 | +60.71 / −45.88 | +82.10 / −52.03 |
| Days ≥ +USD 100 | 0 | 1 | 0 | 0 | 0 | 0 |
| Days ≤ −USD 50 | 0 | 1 | 0 | 1 | 0 | 2 |

Gross P&L is net P&L plus commission plus spread and slippage. Spread and slippage are inside the
simulated fill prices, so they are counted once.

## 3. Results by period (net USD; expectancy [95% CI]; PF)

| Strategy | Jan 2 – Aug 13 (154 sessions, data-impaired, unused) | Aug 14 – Nov 13 (65 sessions, researched) | Nov 14 – 25 (8 sessions, data-impaired, unused) |
|---|---|---|---|
| TJ Long | 45 trades, −214.30, **−4.76 [−8.20, −1.63]**, PF 0.32 | 96 trades, −60.64, −0.63 [−2.75, 1.63], PF 0.86 | 3 trades, −17.22 |
| TJ Dynamic | 16 trades, −148.63, −9.29 [−25.22, 11.39], PF 0.53 | 16 trades, −150.32, −9.39, PF 0.42 | 1 trade, −37.60 |
| TJ Optimized | 26 trades, −346.50, **−13.33 [−17.62, −8.15]**, PF 0.09 | 49 trades, +79.30, +1.62 [−3.76, 7.27], PF 1.21 | 1 trade, −16.22 |
| VWAP Momentum | 56 trades, −139.91, −2.50 [−8.20, 3.74], PF 0.76 | 86 trades, −28.48, −0.33 [−4.95, 4.83], PF 0.97 | 4 trades, −48.22 |
| Rel. Strength | 40 trades, −135.41, −3.39 [−9.43, 2.89], PF 0.63 | 65 trades, −240.88, −3.71 [−8.63, 1.55], PF 0.66 | 1 trade, +1.37 |
| Momentum Pullback | 58 trades, −86.19, −1.49 [−6.87, 4.26], PF 0.85 | 98 trades, +92.57, +0.94 [−3.80, 6.01], PF 1.10 | 2 trades, +7.48 |

**Comparison with the earlier 65-session results.** The researched-period column differs slightly
from the standalone 65-session runs (for example TJ Long −60.64 here vs −87.73 there, and Optimized
+79.30 vs +15.50). Here each strategy enters August with the equity it carried from January to July
(lower capital, so smaller positions) and with different open-loss guard and drawdown-breaker history.
The trade sets are therefore not identical. That is an expected consequence of carrying equity
forward, not a change in the strategies.

## 4. Findings

1. **No strategy is profitable over the simulated year after costs** except Momentum Pullback, at
   +USD 13.86 (+0.28%, PF 1.01). That is indistinguishable from zero: expectancy +0.09 per trade,
   CI [−3.54, +3.74].
2. **Costs exceed the gross edge** for five of six strategies:
   - VWAP turns a +USD 274 gross into −USD 217 net;
   - Pullback keeps only USD 14 of a USD 535 gross;
   - TJ Long turns +USD 56 gross into −USD 292 net.
3. **Statistically negative:** Trend Join Long over the full year (−USD 2.03 per trade, CI excluding
   zero), and TJ Long and TJ Optimized in the Jan–Aug segment. That segment is data-impaired, so
   these results describe trading a partial, non-random subset of each day's candidates. They are
   not clean evidence about the full strategy.
4. **The USD 100 daily objective was reached once in 227 sessions** (TJ Dynamic, which lost
   USD 337 overall). Five strategies never reached it.
5. **Relative Strength has the deepest loss and drawdown** (−7.50%, USD 425), consistent with every
   earlier test.
6. **The only positive figures are in the researched period** (Optimized +79, Pullback +93). They do
   not carry into the unused segments.

## 5. Limitations

- **Coverage.** About 60% of all shortlist symbol-days are missing, concentrated in Jan–Jul. December
  1–9 is absent. Results outside Aug 14 – Nov 13 are data-impaired. A clean year-to-date test needs
  the missing IBKR 5-minute bars to be downloaded, which requires a broker data connection (excluded
  here).
- **Selection.** Universe survivorship (today's index members). The gap-ranked 20-stock shortlist
  applies to every strategy.
- **Model.**
  - Modelled spread; no historical quotes.
  - 5-minute bars, with the stop assumed to fill first when a bar touches both stop and target.
  - `reset_drawdown_breaker_next_day` is on (the same setting as all research runs). Without it, the
    USD 500 drawdown breaker would latch permanently once tripped.
- **Statistics.** 33–158 trades per strategy. Every expectancy interval except TJ Long's includes zero.
