# Multi-strategy backtest report (Paperbot v2)

Date: 2026-12-10 · Branch `enhancements` (uncommitted).

**How these runs were made:**

- **Offline replay.** All runs replay the IBKR cache offline (`CacheOnlyProvider`). There was no
  broker connection and no Yahoo data.
- **Data:** `backtesting/results/research_v2/summary.json`.
- **Runs:** `backtesting/results/research_v2/runs/`.
- **Job index:** `backtesting/results/research_v2/jobs.json`.

> **Bottom line.** No strategy shows a reliable positive edge.
>
> - Every 95% confidence interval for expectancy includes zero.
> - Every strategy loses money at 2× costs, both re-costed and fully re-simulated.
> - The three walk-forward selections all lost out of sample.
> - No strategy reliably reached USD 100 per day. Across six strategies × 65 sessions, the best was
>   2 days, by `trend_join_dynamic`, which lost USD 305 overall.
>
> The best point estimate is `momentum_pullback`: +USD 94 over 65 days (PF 1.10, CI [−3.82, +6.04]
> per trade). It falls to −USD 15 on the second period and −USD 233 at 2× costs. **Do not promote any
> strategy. Keep `trend_join_long` as the benchmark.**

## 0. Data, assumptions and fairness

| Item | Value |
|---|---|
| Dataset A (main) | 2026-08-14 → 2026-11-13, **65 sessions**. The 1,503-symbol four-index universe, identical to the prior regression dataset (`trend_join_long/20261116T124320Z-693fb6`). The daily shortlist is the top 20 by opening gap. **Cache misses:** 0 for the benchmarks; 74 intraday symbol-days for the research strategies (RVOL look-back days only); 0 daily. |
| Dataset B (second period) | 2026-05-27 → 2026-08-13, **55 sessions**, using the 100-stock list from the 2026-11-27 runs. **Impaired for the research strategies:** 1,587 shortlist symbol-days were not cached, because their gap ≥ 0 shortlist reaches lower-gap names that were never downloaded. The benchmarks had 0 misses. B results for the research strategies are therefore **not** comparable to their A results or to the benchmarks. |
| Regression check | The offline replay reproduces the prior IBKR runs exactly: `trend_join_long` 103 trades / −87.73; `trend_join_dynamic` 35 / −305.52. |
| Capital | USD 5,000 per strategy. The shared-portfolio replay uses one USD 5,000 ledger (section 4). |
| Costs (1×) | IBKR Fixed commission (USD 0.005/share, USD 1 min, 1% max), half-spread 2 bps, slippage 2 bps, the same for every strategy. |
| Exits for the research strategies | Identical for all three: 2R net take profit, break-even at 1R, force close at 15:51. Only the entry logic differs. |
| Regimes | SPY above its 50-day SMA on 46 of 65 sessions in A, and on 46 of 55 in B. Both periods are mostly up-trending; down-trend evidence is thin. |
| Selection hygiene | The research parameters were fixed before any run. The sensitivity values (one step either side) were also fixed beforehand. **No configuration was changed after seeing results.** |

## 1. Strategy comparison (dataset A, 1× costs)

| | TJ Long | TJ Dynamic | TJ Optimized | VWAP Mom. | Rel. Strength | Pullback |
|---|---|---|---|---|---|---|
| Qualified signals (symbol-days) | 130 | 130 | 52 | 94 | 72 | 106 |
| Completed trades | 103 | 35 | 50 | 86 | 66 | 98 |
| Trades / day | 1.58 | 0.54 | 0.77 | 1.32 | 1.02 | 1.51 |
| Sessions with 0 trades | 18 | 40 | 26 | 5 | 21 | 10 |
| Sessions with 0 qualified signals | 15 | 15 | 26 | 4 | 17 | 6 |
| Win rate | 46.6% | 14.3% | 46.0% | 46.5% | 39.4% | 49.0% |
| Avg win / loss (USD) | 8.62 / −9.11 | 54.79 / −19.32 | 19.15 / −15.74 | 21.20 / −18.95 | 18.21 / −18.63 | 20.77 / −18.05 |
| **Net expectancy / trade** | −0.85 | −8.73 | +0.31 | −0.27 | −4.12 | **+0.96** |
| 95% CI (bootstrap) | [−3.05, 1.45] | [−18.74, 3.09] | [−5.09, 5.83] | [−5.01, 4.95] | [−9.30, 1.51] | [−3.82, 6.04] |
| Profit factor | 0.83 | 0.47 | 1.04 | 0.97 | 0.64 | 1.10 |
| **Net P&L (after costs)** | −87.69 | −305.52 | +15.50 | −23.55 | −271.80 | **+94.27** |
| Gross before costs | +167.40 | −122.71 | +191.02 | +268.35 | −49.44 | +421.68 |
| Commission / spread / slippage | 217 / 19 / 19 | 70 / 56 / 56 | 100 / 38 / 38 | 172 / 60 / 60 | 132 / 45 / 45 | 196 / 66 / 66 |
| **Max drawdown (USD)** | **145.66** | 369.90 | 151.32 | 312.43 | 333.16 | 328.87 |
| MFE / MAE mean (USD) | 10.22 / 7.82 | 37.22 / 34.91 | 19.98 / 13.92 | 22.74 / 15.11 | 17.94 / 14.95 | 22.67 / 14.22 |
| MFE / MAE mean (R) | 0.50 / 0.41 | 2.22 / 2.48 | 1.26 / 1.02 | 1.44 / 0.85 | 1.05 / 0.83 | 1.23 / 0.78 |
| Avg holding (min) | 282.8 | 41.9 | 113.8 | 143.5 | 137.7 | 114.9 |
| Days ≥ +USD 100 | 0 | 2 | 0 | 0 | 0 | 0 |
| Days ≤ −USD 50 | 0 | 4 | 0 | 1 | 0 | 2 |
| Daily mean (95% CI) | −1.35 [−5.01, 2.41] | −4.70 [−11.13, 2.80] | +0.24 [−3.57, 4.40] | −0.36 [−7.07, 6.41] | −4.18 [−8.56, 0.72] | +1.45 [−5.61, 8.64] |
| Gap-through-stop fills | 3 | 11 | 5 | 1 | 1 | 1 |

**Exit mix:**

- **TJL:** force close 80, initial stop 11, partial-profit combinations 11, trail 1.
- **VWAP:** initial stop 40, force close 22, take profit 13, min-net stop 11.
- **RSM:** initial stop 32, force close 19, min-net stop 8, take profit 7.
- **Pullback:** initial stop 41, force close 28, min-net stop 16, take profit 13.

### Out-of-sample: chronological 60/20/20 splits and folds (expectancy, n)

| | Development | Validation | **Test (last 20%)** | 3 folds |
|---|---|---|---|---|
| TJ Long | −1.45 (69) | +1.91 (16) | −1.00 (18) [−6.88, 5.36] | −2.71, +0.63, +0.44 |
| TJ Dynamic | −11.16 (27) | +46.84 (2) | −16.30 (6) [−27.78, −4.79] | −9.05, −20.48, −0.51 |
| TJ Optimized | +3.98 (30) | −4.40 (11) | −6.18 (9) [−19.54, 8.12] | +5.29, −1.35, −3.78 |
| VWAP Mom. | +3.99 (46) | **−12.13 (22)** [−19.07, −3.54] | +3.31 (18) [−6.94, 14.30] | +6.03, −0.44, −4.65 |
| Rel. Strength | −7.10 (38) | −1.44 (13) | +1.10 (15) [−9.37, 12.87] | −8.31, −5.29, +0.36 |
| Pullback | +2.20 (56) | −3.80 (18) | +1.64 (24) [−7.68, 12.37] | +4.24, −2.64, +1.40 |

**Walk-forward with parameter selection.** For each fold, the variant chosen was the best of the
baseline plus four sensitivity variants on the earlier folds only; it was then scored on the next
fold. Every strategy lost out of sample:

| Strategy | Out-of-sample trades | Out-of-sample expectancy | Out-of-sample net |
|---|---|---|---|
| VWAP | 52 | −5.98 | −310.92 |
| RSM | 48 | −1.92 | −92.13 |
| Pullback | 68 | −1.76 | −119.83 |

The variant chosen changed between steps for VWAP and Pullback, which is a sign of parameter
instability.

### Second period (dataset B)

| | TJ Long | TJ Dynamic | TJ Optimized | VWAP* | RSM* | Pullback* |
|---|---|---|---|---|---|---|
| Trades | 26 | 25 | 15 | 46 | 49 | 60 |
| Net USD | −145.58 | −256.88 | +9.72 | +14.91 | −231.99 | −14.95 |
| Expectancy [CI] | −5.60 [−9.52, −1.61] | −10.28 [−23.53, 6.05] | +0.65 [−10.15, 12.74] | +0.32 [−6.97, 7.80] | −4.73 [−9.68, 0.62] | −0.25 [−5.56, 5.45] |

\* Data-impaired (1,587 missing shortlist symbol-days).

**Relative strength is negative in both periods.** `trend_join_long` is significantly negative in B,
since its confidence interval excludes zero.

### Transaction-cost stress

| Net USD (expectancy, PF) | 1× | 2× re-cost | 3× re-cost |
|---|---|---|---|
| TJ Long | −87.69 (0.83) | −342.78 (0.47) | −597.87 (0.27) |
| TJ Dynamic | −305.52 (0.47) | −488.33 (0.34) | −671.14 (0.26) |
| TJ Optimized | +15.50 (1.04) | −160.02 (0.70) | −335.54 (0.49) |
| VWAP Mom. | −23.55 (0.97) | −315.45 (0.70) | −607.35 (0.52) |
| Rel. Strength | −271.80 (0.64) | −494.16 (0.46) | −716.52 (0.34) |
| Pullback | +94.27 (1.10) | −233.14 (0.79) | −560.55 (0.58) |

**No result survives 2× costs.** Costs (commission, spread and slippage) consume 70–110% of the
gross edge.

**Full re-simulations at 2×/3× (`A-*-cost2x/3x`):** all six strategies made **0 trades**, apart from
one `trend_join_dynamic` trade at 2×. Scaling the commission by k makes each strategy's own entry
filter (`max_commission_pct_of_risk` = 10% of R) reject every entry. This is informative, because at
twice the fees these strategies would not trade at a USD 5,000 account size. But it is not a stress
test of the trades themselves.

**Execution-only full re-simulations (`A-*-exec2x/3x`).** These scale spread and slippage by k and
keep commission at 1×, so the strategies' fee filters are not triggered. Unlike the re-cost, they
re-simulate every decision with the worse fills.

| Full sim, spread + slippage ×k | 1× net (PF) | 2× trades | 2× net (PF) | 2× expectancy [95% CI] | 3× trades | 3× net (PF) | 3× expectancy [95% CI] | 3× max DD |
|---|---|---|---|---|---|---|---|---|
| TJ Long | −87.69 (0.83) | 102 | −116.05 (0.77) | −1.14 [−3.32, 1.06] | 101 | −156.84 (0.70) | −1.55 [−3.76, 0.67] | 204.07 |
| TJ Dynamic | −305.52 (0.47) | 41 | −308.87 (0.60) | −7.53 [−19.40, 7.37] | 35 | −322.76 (0.55) | −9.22 [−22.42, 6.08] | 373.52 |
| TJ Optimized | +15.50 (1.04) | 49 | −121.60 (0.75) | −2.48 [−8.24, 3.50] | **0** § | – | – | – |
| VWAP Mom. | −23.55 (0.97) | 83 | −200.68 (0.78) | −2.42 [−7.25, 2.71] | 85 | −296.89 (0.70) | −3.49 [−8.23, 1.39] | 410.36 |
| Rel. Strength | −271.80 (0.64) | 65 | −340.23 (0.56) | −5.23 [−10.35, 0.10] | 63 | −417.19 (0.48) | **−6.62 [−11.59, −1.05]** | 451.54 |
| Pullback | +94.27 (1.10) | 98 | −306.79 (0.71) | −3.13 [−7.60, 1.49] | 99 | −390.66 (0.65) | −3.95 [−8.39, 0.72] | 474.22 |

§ At 3×, the simulated quoted spread is 12 bps. That is above `trend_join_optimized`'s 10 bps
`max_spread_bps` safety filter, so all 574 entry checks were correctly refused. The three research
strategies use a 15 bps limit and still traded.

**What the full simulations confirm:**

- **No strategy survives.** Every strategy is negative at 2× and 3× spread and slippage.
- **The two positive 1× results reverse:** Pullback +94 → −307 (2×), and Optimized +16 → −122 (2×).
- **Relative Strength at 3× is statistically negative,** since its confidence interval excludes zero.
- **Trade counts barely change** (for example, Pullback 98 → 98 → 99). Worse fills do not stop the
  trades; they only make each one worse. The losses therefore come from execution cost per trade,
  not from a change in selection.
- **Days below −USD 50 increase:**

  | Strategy | 1× | 3× |
  |---|---|---|
  | VWAP | 1 | 5 |
  | Pullback | 2 | 3 |
  | RSM | 0 | 2 |

- **The USD 100 day still occurs only for `trend_join_dynamic`** (3 days at both 2× and 3×), while
  it loses USD 309–323 overall.

**Regimes** (expectancy by SPY regime, n):

| Strategy | Trend up | Trend down | High volatility | Low volatility |
|---|---|---|---|---|
| Pullback | +0.60 (65) | +1.68 (33) | −1.83 (51) | +3.99 (47) |
| VWAP | +1.57 (56) | −3.71 (30) | +0.21 (45) | −0.80 (41) |
| RSM | −4.03 (47) | −4.34 (19) | −2.56 (34) | −5.78 (32) |
| TJ Optimized | +1.52 (41) | −5.20 (9) | −2.28 (22) | +2.34 (28) |

RSM is negative in every bucket. All bucket confidence intervals are wide, with n ≤ 65.

## 2. Restrictive-rule analysis (research strategies)

**Funnel** (symbol-days, dataset A, 65 sessions, universe 97,695 symbol-days):

| Stage | VWAP | RSM | Pullback | TJ Long (ref.) |
|---|---|---|---|---|
| Scanned (shortlist) | 1,300 | 1,300 | 1,300 | 1,268 |
| Valid intraday data | 1,295 | 1,295 | 1,295 | 1,268 |
| Eligible (passed safety) | 1,042 | 1,079 | 1,077 | 1,268 |
| Candidates (passed setup) | 245 | 112 | 190 | 344 |
| **Qualified signals** | 94 | 72 | 106 | 130 |
| Risk-approved entries | 90 | 70 | 103 | 106 |
| Filled | 86 | 66 | 98 | 103 |
| Completed trades | 86 | 66 | 98 | 103 |

**Rejection counts** are per evaluation (one symbol, every 5-minute pass), split into data, safety,
strategy, risk and sizing:

| | Data / warm-up | Safety (mandatory) | Strategy factors | Risk | Sizing |
|---|---|---|---|---|---|
| VWAP | `vwap_slope` 320 (fewer than 7 bars), `min_price` 179 (no bars yet), `vwap_persistence` 2 | `min_dollar_volume` 5,112, `min_price` 3, `min_prior_close` 3 | `vwap_persistence` 15,908, `vwap_slope` 4,455, `min_rvol` 2,327, `max_vwap_extension` 974, trigger 549 | daily loss halt 1 | fee > 10% R 4 |
| RSM | `min_price` 187 | `min_dollar_volume` 7,233, `min_prior_close` 67, `min_price` 49 | `relative_strength_daily` 29,872, `relative_strength_persistence` 5,490, `above_vwap` 2,087, `min_rvol` 641, trigger 312, stop (ATR n/a) 100 | – | fee > 10% R 13 |
| Pullback | `min_price` 106 | `min_dollar_volume` 5,381, `min_price` 8, `min_prior_close` 3 | `intraday_trend_structure` 24,247, `pullback_depth` 3,645, trigger 458, `min_rvol` 439 | daily loss halt 1 | fee > 10% R 5 |

**What limits opportunities:**

1. **Above all, the shortlist.** Only 20 symbols per day (1.3% of the universe) are ever
   evaluated. They are gap-ranked, which is the live prefilter.
2. **Within it, the first setup factor:**
   - RS: 20-day excess return ≥ 5 points;
   - Pullback: a run of at least 2% from the open;
   - VWAP: persistence.
3. **Liquidity.** About 20% of shortlist symbol-days fail the 20M dollar-volume safety floor.
4. **Not data, capital or costs.** Data failures are warm-up only. Capital and sizing rejections
   are 4–13 per strategy, and risk rejections 0–1.
5. **Sessions without a signal:** 4–17 out of 65.

**Ablation** (expectancy per trade [95% CI], trades; baseline first):

| VWAP Momentum | Exp. | Trades | | Single factor (+ safety + trigger) | Exp. | Trades |
|---|---|---|---|---|---|---|
| **Baseline** | −0.27 [−5.01, 4.95] | 86 | | only `vwap_persistence` | −4.34 [−7.93, −0.38] | 132 |
| without `vwap_persistence` | **+2.28** [−2.61, 7.62] | 86 | | only `vwap_slope` | −3.46 | 114 |
| without `vwap_slope` | −1.97 | 121 | | only `min_rvol` | **+1.84** [−2.44, 6.39] | 115 |
| without `min_rvol` | −2.07 | 112 | | only `max_vwap_extension` | −0.44 | 147 |
| without `max_vwap_extension` | −2.89 | 104 | | | | |
| without trigger | −2.15 | 111 | | | | |

| Relative Strength | Exp. | Trades | | Single factor | Exp. | Trades |
|---|---|---|---|---|---|---|
| **Baseline** | −4.12 [−9.30, 1.51] | 66 | | only `relative_strength_daily` | −2.82 | 120 |
| without `relative_strength_daily` | −4.39 | 87 | | only `relative_strength_persistence` | −1.28 | 99 |
| without `relative_strength_persistence` | −2.95 | 91 | | only `above_vwap` | −4.23 [−7.66, −0.42] | 135 |
| without `above_vwap` | −2.82 | 75 | | only `min_rvol` | +0.46 | 125 |
| without `min_rvol` | −3.86 | 84 | | RS-ranked scanner | +0.25 [−7.02, 7.61] | 44 † |
| without trigger | −1.38 | 58 | | | | |

† 5,850 shortlist symbol-days were missing from the cache: a data-limited run.

| Momentum Pullback | Exp. | Trades | | Single factor | Exp. | Trades |
|---|---|---|---|---|---|---|
| **Baseline** | +0.96 [−3.82, 6.04] | 98 | | only `intraday_trend_structure` | −1.16 | 100 |
| without `intraday_trend_structure` | −0.01 | 107 | | only `pullback_depth` | −0.80 | 115 |
| without `pullback_depth` | −0.89 | 94 | | only `min_rvol` | +1.05 | 94 |
| without `min_rvol` | +0.97 | 104 | | | | |
| **without `pullback_recovery` (trigger)** | **−3.73** [−7.07, 0.07] | 146 | | | | |
| breakout entry (`new_high_of_day` replaces recovery) | – | **0** ‡ | | | | |

‡ Invalid test: `pullback_depth` needs bars after the high, `new_high_of_day` needs the last bar to
be the high, so the two can never both pass. The intended pullback-vs-breakout comparison needs
`pullback_depth` removed as well. **It was not run, so the hypothesis "pullback beats breakout" is
untested.**

**Parameter sensitivity** (expectancy, trades):

| Strategy | Parameter | Value: result | Value: result |
|---|---|---|---|
| VWAP | persistence | 0.67: −0.27 (86) | 1.0: −0.48 (89) |
| VWAP | slope | 5 bps: −2.26 (105) | 20 bps: −1.64 (65) |
| RSM | min_pct | 2.5: −3.58 (68) | 10: −2.35 (48) |
| RSM | lookback | 10: −1.48 (66) | 40: −5.89 (46) |
| Pullback | max_retrace | 0.5: +0.48 (93) | 0.75: −0.01 (99) |
| Pullback | min_run | 1.5%: +0.24 (104) | 3%: +1.70 (81) |

No neighbourhood is consistently positive.

**Redundant or overlapping conditions:**

- **VWAP:** `vwap_persistence` at 0.67 gives *identical* results to 0.8 (86 trades, −0.27). At 6
  bars both thresholds require ≥ 5 bars above VWAP, so the effective setting is coarse. The
  persistence factor alone is the worst single factor; it overlaps with the slope and the trigger
  (all three measure "trading up through VWAP").
- **Pullback:** `min_rvol` is redundant (expectancy 0.96 with it, 0.97 without). `pullback_recovery`
  is the only factor whose removal clearly hurts.
- **RSM:** every factor's removal leaves the expectancy negative. Its factors are not redundant;
  they are uninformative.
- **Removing `vwap_persistence` (VWAP) or `min_rvol` (Pullback) looks better in-sample, but the
  differences are inside the confidence intervals. Per the rules, no configuration change was made.**

**Do more opportunities help?** Mostly not. Every loosening that added trades lowered the
expectancy:

| Change | Trades | Expectancy |
|---|---|---|
| Pullback without its trigger | 98 → 146 | +0.96 → −3.73 |
| VWAP without its slope filter | 86 → 121 | −0.27 → −1.97 |
| RSM with min_pct 2.5 | 66 → 68 | −4.12 → −3.58 (still negative) |

The only exception, VWAP without persistence, kept the same trade count.

**Safety vs predictive.** The four safety blocks (price ≥ 5, prior close ≥ 5, 20-day dollar volume
≥ 20M, spread ≤ 15 bps) were never removed or loosened. Ablation only touched setup and trigger
blocks.

## 3. Configuration consistency

See `PAPERBOT_V2_VALIDATION_AUDIT.md` section 1. **Defect:** changing only `portfolio.*` does not
propagate to the research strategies' `risk` sections. Increasing the portfolio is silently ignored;
decreasing it fails only in the research validator.

## 4. Shared portfolio: completed-trade replay, NOT a simultaneous backtest

`research/portfolio_sim.replay` passes trades that each strategy already took in **its own isolated
run** through one USD 5,000 `PortfolioController`. It is not a simultaneous multi-strategy
simulation. Its limitations are listed in the validation audit, section 2.

| Replay (dataset A) | Research three | All six |
|---|---|---|
| Entries requested / taken | 250 / 185 | 438 / 178 |
| Rejections | max positions 40, daily risk budget 16, loss halt 7, target latched 1, invalid 1 | max positions 204, daily risk budget 35, loss halt 6, target latched 2, invalid 12, cash 1 |
| Reduced (partial allocation) | 37 | 47 |
| Net USD / max drawdown | −166.74 / 654.48 | −553.92 / 731.79 |
| Daily mean [95% CI] | −2.56 [−11.69, 6.89] | −8.52 [−15.75, −0.71] |
| Days ≥ +100 / ≤ −50 | 1 / 7 | 1 / 4 |
| Restart at 12:00 every day gives identical equity | yes | yes |

**Combining makes it worse.** The shared ledger turns three near-zero strategies into a USD 167 loss
with a larger drawdown. The daily risk budget truncates winners and losers alike, and the loss halt
fired on 7 days.

"Invalid" means a trade whose fill was below its own stop (a gap). The controller refuses
`stop ≥ entry`.

## 5. Daily profit-and-stop: estimated vs realized

| Day (replay) | Estimate at latch | Realized before latch | From liquidation | **Final realized day** |
|---|---|---|---|---|
| 2026-09-08 (research three) | +102.94 | +56.22 | +46.54 | **+102.76** |
| 2026-08-17 (all six) | +101.80 | −2.78 | +104.58 | **+101.80** |

Both latched days ended within USD 0.18 of the estimate. The liquidation fills were at the next
5-minute open, which happened to be close to the marked price. This is a small sample of 2. The
unit tests show the opposite case (`tests/test_paperbot_v2.py:386`): a lower next open makes realized
< estimate.

The loss latches (7 and 5 days) triggered at −50.02 to −52.09. Because protective exits keep
working, a day can still finish below −50: 7 days in the research-three replay.

Test evidence for each step is in the validation audit, section 3.

## 6. Answers to the required questions

- **Most opportunities?** `trend_join_long` (130 qualified, 103 trades). Among the new strategies,
  `momentum_pullback` (106 / 98), then VWAP (94 / 86).
- **Strongest net expectancy?** `momentum_pullback`, +0.96 per trade, CI [−3.82, +6.04]. That is not
  distinguishable from zero.
- **Lowest drawdown?** `trend_join_long` (USD 145.66), then `trend_join_optimized` (USD 151.32).
- **Survived cost stress?** None. Every strategy is negative in the full re-simulations at 2× and 3×
  spread and slippage, and in the 2× and 3× re-costs. Relative Strength at 3× is significantly
  negative. At 2× commission, the strategies' own fee filters stop them trading.
- **USD 100 daily objective?** Not reliably achieved by any strategy. `trend_join_dynamic` reached
  it 2 times out of 65 while losing overall; every other strategy reached it 0 times. The shared
  replay reached it 1 time out of 65.
- **What prevented more opportunities?** The 20-symbol gap shortlist, then each strategy's first
  setup factor, then the liquidity floor. Not data (warm-up only), capital, or costs. Loosening
  filters added trades with worse expectancy.
- **Findings that need more independent data:**
  - the pullback's small positive estimate;
  - VWAP without persistence;
  - Pullback with a 3% run;
  - the regime splits;
  - any second-period result for the research strategies, because B is data-impaired;
  - every confidence interval (n = 46–103).

  A clean test needs sessions after 2026-11-25 with full shortlist caching.

## 7. Skill adapter results (dataset A baselines)

| Adapter | Measured result | Benefit | Limitations and discrepancies |
|---|---|---|---|
| **Time machine** (P(2R target before stop), 1,000 replays, prior cached sessions) | Brier vs base-rate Brier and mean P vs realized target rate, below this table | **Little or no predictive skill.** It systematically overestimates the target probability (RSM 21% vs 11%, Optimized 18% vs 8%). | Pools come from at most 20 recent cached sessions, and only 10+ full sessions qualify; 9 Dynamic trades were skipped. N/A for TJL and Dynamic, which have no take-profit exit (realized rate 0). It ignores break-even and force close. |
| **Risk check** (trader-risk rules) | Blocks: TJL **daily loss 25/103**; VWAP cash 11, daily loss 1, stop 1; RSM cash 10, daily loss 2; Pullback cash 11, daily loss 4; Dynamic cash 8, stop 9, daily loss 3; Optimized cash 5, stop 2 | **A real policy gap:** 25 TJL entries would breach the combined "max loss at the stops of today's entries ≤ USD 50" rule, which Paperbot's RiskGuard does not enforce. 1–9 "stop" blocks per strategy are fills below the stop (gaps). | The "cash" blocks are mostly **adapter false positives**: it does not release cash when an earlier trade exits the same day. |
| **Budget formula** | Paperbot above the formula (+1 share tolerance): TJL 0/103, VWAP 1/86, RSM 0/66, Pullback 0/98, Optimized 2/50, **Dynamic 9/35** | Confirms risk-adjusted sizing never exceeds the max-loss cap, apart from isolated cases. Shows that `mapped` sizing (Dynamic) exceeds a 1%-risk budget, consistent with the known R1 defect. | The formula uses the fill price and a fixed USD 5,000; Paperbot uses the limit price and min(net liq, capital). The VWAP and Optimized discrepancies were not investigated trade by trade. |
| **Scanner tags** (daily close setups) | Expectancy by tag, below this table | **None usable.** The tags do not separate outcomes consistently across strategies (`breakout_20d` is negative for four strategies and positive for two); the samples are tiny (2–25 trades per tag). | Tagging only; never used as a rule. |

**Time machine calibration:**

| Strategy | Brier | Base-rate Brier | Mean P(target) | Realized target rate |
|---|---|---|---|---|
| VWAP | 0.122 | 0.130 | 0.16 | 0.15 |
| Pullback | 0.121 | 0.115 | 0.16 | 0.13 |
| RSM | 0.122 | 0.095 | 0.21 | 0.11 |
| Optimized | 0.109 | 0.076 | 0.18 | 0.08 |

Only VWAP beats the base rate, and only marginally.

**Scanner tag expectancy** (expectancy, trades):

| Strategy | `breakout_20d` | `no_setup` | `bull_flag` |
|---|---|---|---|
| Pullback | +4.97 (12) | +1.28 (72) | +16.83 (4) |
| RSM | −5.09 (25) | −5.72 (33) | |
| VWAP | −8.32 (8) | +0.19 (64) | |

## 8. Statistical limitations

- **Small samples.** 46–103 trades per strategy and 65 sessions. Every expectancy interval spans
  about ±5 USD per trade, so an edge smaller than that is undetectable.
- **No untouched data.** Dataset A was used by earlier trend-join research. Dataset B is earlier but
  data-impaired for the new strategies. There is no data after 2026-11-25.
- **Multiple testing.** 63 variants were evaluated on dataset A. The best in-sample variant is
  expected to look good by chance (VWAP without persistence, +2.28).
- **Survivorship bias.** The universe is today's index members applied to past sessions. This
  overstates long-only momentum.
- **Selection by the gap shortlist.** All strategies only see the 20 largest gappers each day. The
  relative-strength scanner run was data-limited.
- **Model limits.**
  - No historical quotes: the spread is modelled.
  - 5-minute bars: when a stop and an exit fall in the same bar, the stop is assumed first.
  - The shared-portfolio figures are a completed-trade replay.
  - The cost stress has two parts: a re-cost of the same trades, and full re-simulations with
    spread and slippage ×2 and ×3. Commission was not scaled in the full sims, because scaling it
    trips the strategies' fee filters.
- **Regime coverage.** About 70% of sessions were SPY up-trend days.
