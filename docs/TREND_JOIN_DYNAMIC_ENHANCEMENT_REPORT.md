# Trend Join Dynamic: edge study and defect closure

Date: 2026-12-11. Branch `enhancements` (uncommitted).

**Scope:** offline simulation only. No broker connection, no data downloads, and no change to
`config/rules.json`.

**Artifacts:** `backtesting/results/trend_join_dynamic_study/`

| File | Contents |
|---|---|
| `experiments_registered.json` | Experiments, recorded before they ran |
| `jobs.json` | Run folders |
| `all_analysis.json` / `baseline_analysis.json` | Every metric quoted below |

> **Research conclusion: REJECTED.** The historical evidence does not support a Trend Join Dynamic
> edge after costs.
>
> - **No edge before costs.** Gross expectancy is only +0.08R per trade (95% CI on net R
>   [−0.28, +0.15]). Forward returns after the fill show no drift: the 60-minute mean is −0.005%,
>   CI [−0.37, +0.37].
> - **Costs push it negative.** At 0.15R per trade, costs exceed the gross edge.
> - **Nothing tested makes it positive.** Removing the sizing distortion (E2), widening the stop
>   (E4) and confirming breakouts by volume (E3) all failed. E4 and E2 at 2× execution cost are
>   *significantly* negative.
> - **No validation data exists.** Independent validation data is unavailable (section 11).

## 1. Executive summary

| Type | Finding |
|---|---|
| **Fact (verified)** | The six-month baseline reproduces every reported figure exactly. After the ledger defect fix, the ledger, fills and equity reconcile and all six engine self-checks pass. |
| **Fact (defect, fixed)** | A partly filled entry whose bracket stop fired, and whose remaining shares filled later, was written to `trades.csv` once per close (2 or 3 rows for 1 trade). Fixed in `backtesting/engine.py:1150-1156, 1190-1192`. Strategy behaviour is unchanged (identical equity, fills and orders). |
| **Statistical** | Gross expectancy is indistinguishable from zero (gross +USD 2.72/trade, CI [−4.35, +10.63]). Net is −USD 2.63/trade, CI [−9.76, +5.31]. At 2× costs: R-expectancy −0.44, CI [−0.79, −0.00], which is negative. |
| **Statistical** | In 3 of 4 configurations, 75% of trades stop out (median hold 5 minutes). A twice-as-wide stop (E4) is **worse**: −USD 7.77/trade, CI [−13.72, −1.66]. |
| **Structural (configuration, not a defect)** | Mapped USD 5,000 sizing makes the trade set depend on the equity path. 487 signals were refused once equity fell below USD 5,000, and only 29 trades remained at 2× costs. |
| **Unresolved** | No data that has not already been used in research exists in the cache; independent validation is unavailable. |

## 2. Verified baseline (original configuration, fixed ledger)

Run: `trend_join_dynamic_study/runs/trend_join_dynamic/<B0-baseline>`

- **Period:** 2026-06-10 → 2026-12-09, 127 sessions.
- **Data:** IBKR cache, read-only `CacheOnlyProvider`.
- **Account:** USD 5,000; USD 100 / USD 50 daily thresholds.
- **Costs:** IBKR Fixed commission + 2 + 2 bps.

| Metric | Reported (SIX_MONTH report) | Re-run (verified) | Reconciliation |
|---|---:|---:|---|
| Ending equity | 4,715.62 | 4,715.62 | equal |
| Trades | 108 | 108 | unique rows (was 109 with 1 duplicate) |
| Win rate | 22.2% | 22.2% | equal |
| Avg win / loss | 54.89 / −19.07 | 54.89 / −19.07 | equal |
| Gross / commission / spread+slippage | 293.72 / 218.95 / 359.13 | 293.72 / 218.95 / 359.13 | the ledger matches the fills to within USD 0.01 |
| Net P&L | −284.36 | −284.36 | equity change −284.38 (rounding) |
| Profit factor / max drawdown | 0.82 / 473.54 | 0.82 / 473.54 | equal |
| Expectancy | −2.63 | −2.63 [−9.76, +5.31] | – |
| Days ≥ +100 / ≤ −50 | 6 / 11 | 6 / 11 | equal |
| Shares: ledger / buy fills / sell fills | 4,760 / 4,718 / 4,718 | **4,718 / 4,718 / 4,718** | fixed |
| Engine self-checks | 2 failed | **all 6 pass** | fixed |

**Data coverage:**

- 109 intraday symbol-days missing (RVOL look-back days of shortlisted symbols).
- 0 symbols excluded in the cache replay. The IBKR run excluded 6 symbols with no contract that
  day; none of them was ever traded, and the results are identical.

## 3. Root causes, ranked by supporting evidence

| Rank | Root cause | Evidence | Type |
|---|---|---|---|
| 1 | **No predictive edge in the entry signal** | Forward return after the fill: +30 min +0.07% [−0.32, +0.54]; +60 min −0.005% [−0.37, +0.37]; to 15:55 +0.16% [−0.55, +1.01]. Market-adjusted to the close +0.24% [−0.61, +1.36]. Only 49.1% of entries close the day above their fill. The same holds in E2 and E4 (+60 min −0.004% and −0.10%). | Hypothesis failure |
| 2 | **Transaction costs exceed the gross edge** | USD 5.35/trade = **0.15R** (planned R USD 35). Gross edge is 0.077R. Costs are ≈ 1.06 × the mean MFE per trade. Re-costed at 2×: −USD 7.99/trade, CI [−15.23, −0.02]. Full 2× simulation: R-exp −0.44, CI [−0.79, −0.00]. | Structural (account size vs fixed costs) |
| 3 | **Fast stop-outs from noise** | 81/108 trades exit at the initial stop (−USD 1,587.61), 76 of them within 30 min; median hold is 5 min. Fills land 32 bps *below* the signal price, so the 0.5% stop (set from the signal) sits ~0.18% below the fill. **But widening it (E4) made results worse**, so the stop is a symptom of rank 1, not an independent cause. | Configuration interaction |
| 4 | **Equity-path-dependent trade selection** | Mapped sizing must buy exactly USD 5,000. With equity < USD 5,000 most signals are refused (487 refusals at 1×, 1,079 at 2× costs, where only 29 trades remain). Which signals still trade depends on share-price rounding slack, not on the signal. | Intentional configuration (`_size_mapped`, `core/sizing.py:90-122`), not a defect |
| 5 | Exit behaviour | Profit concentrated in 17 trades: 8 daily-target closes (+885.73, about USD 110 each), 8 reversal exits (+210.59), 1 take profit (+111.18). Break-even stops: 7 trades, +6.10. Capture on winners is 0.48 of MFE. Exits are **not** the loss source; the stop-outs are. | Behaviour as designed |

## 4. Confirmed implementation defects and corrections

| Defect | Root cause (reproduced) | Correction | Validation |
|---|---|---|---|
| **Duplicate trade rows in `trades.csv`** | GOLF 2026-06-26, reproduced in isolation. 09:50: the entry fills 10/42 shares (volume cap), the bar opened below the stop, and the stop sells the 10, closing the trade. 09:55: the rest of the entry fills 32 under the **same trade id**, the stop sells them and the trade closes again. `_close_trade` appended the cumulative trade object at every close. | `engine.py:1150-1156`: a trade is appended to the closed list **once**, and its exit time is that of the final close. `engine.py:1190-1192`: a trade that re-opened and is still open is listed once, as open. | **Before:** the synthetic scenario produced 3 identical rows (refills 100 + 100 + 83). **After:** 1 row, 283 shares. New test `tests/test_paperbot_v2.py:652` `LedgerDuplicateTest` asserts unique ids, ledger shares = buy fills = sell fills, and equity = capital + Σ net. The Dynamic baseline re-run has identical equity, fills and orders. |

Fills, cash, equity, orders and every strategy decision are unchanged.

**Not a defect, but noted:** the bracket stop keeps working while the parent entry continues to fill
after a stop-out. This matches IBKR's partial-fill bracket behaviour and was left as is.

## 5. Entry and exit behaviour (baseline)

**Entry:**

- **Funnel:** 2,498 shortlist symbol-days → 263 qualified signal-days → 111 risk-approved → 108 filled.
- **Strategy rejections:** `prior_close_above_sma` 65,543, `above_prior_day_high` 24,480,
  `above_premarket_high` 21,030, `new_high_of_day` 19,323.
- **Sizing rejections:** 487 (mapped investment limited by capital).
- **Fill vs signal:** fills are −32.1 bps below the signal-bar close and −54.4 bps below the limit,
  because the next bar opens lower.
- **False breakouts:** 76 initial-stop exits within 30 min.
- **Gap terciles** (expectancy): 1.7–4.0% → +3.14 [−10.82, +18.52]; 4.1–7.3% → −12.97 [−20.14, −3.47];
  7.5–217% → +1.92. Non-monotonic, so not a usable relationship.
- **Entry time:**

  | Window | Trades | Expectancy |
  |---|---:|---:|
  | < 11:00 | 82 | −2.42 |
  | 11:00–13:00 | 20 | −8.94 |
  | ≥ 13:00 | 6 | +15.53 (CI [−18.75, +53.59]) |

- **Regimes** (expectancy):

  | Regime | Trades | Expectancy |
  |---|---:|---:|
  | SPY up-trend | 86 | −1.36 |
  | SPY down-trend | 22 | −7.62 |
  | High volatility | 54 | +2.50 |
  | Low volatility | 54 | −7.77 |

  All CIs include zero.
- **Opening-gap shortlist:** the strategy only ever sees the 20 largest gappers per day (the live
  prefilter). Results are conditional on that selection and on today's index members.

**Exit:**

- **MFE / MAE (mean):** USD 44.24 / 35.20, i.e. 1.26R / 1.00R.
- **MFE quartiles:** 10.7 / 26.2 / 61.6 USD. **MAE quartiles:** 20.8 / 29.5 / 40.0 USD.
- **Reaching the targets:** 45 trades reached ≥ 1R in MFE, only 15 reached USD 100 gross, and 3
  reached 4R.
- **Theoretical reward:risk:** about 4R (USD 100 net target vs a USD 25 nominal stop).
- **Realised:** average win / average loss = 2.88 at a 22% win rate.
- **Holding time:** median 5 min (deciles 0 / 0 / 5 / 20 / 110).

**Exit attribution:**

| Exit | Trades | Net USD |
|---|---:|---:|
| Initial stop | 81 | −1,587.61 |
| Daily-target close | 8 | +885.73 |
| Reversal | 8 | +210.59 |
| Break-even stop | 7 | +6.10 |
| Force close | 3 | +89.65 |
| Take profit | 1 | +111.18 |

**Monthly net:**

| Month | Net USD |
|---|---:|
| Jun | +74 |
| Jul | −207 |
| Aug | +194 |
| Sep | −262 (19 trades, 0 wins) |
| Oct | +30 |
| Nov | −78 |
| Dec | −35 |

## 6. Transaction-cost attribution (baseline)

| Item | USD | Per trade | Share of planned R |
|---|---:|---:|---:|
| Gross P&L (before costs) | +293.72 | +2.72 | +0.077R |
| Commission (IBKR Fixed, USD 1 min per side) | 218.95 | 2.03 | – |
| Spread (2 bps half-spread, inside fills) | ≈ 179.56 | ≈ 1.66 | – |
| Slippage (2 bps, inside fills) | ≈ 179.56 | ≈ 1.66 | – |
| **Total costs** | **578.08** | **5.35** | **0.152R** |
| Net P&L | −284.36 | −2.63 | −0.074R |

**Checks:**

- **No double counting.** Commission comes from the fills (USD 218.95 = ledger). Spread and slippage
  are inside the fill prices, recorded as `slippage_cost` (USD 359.14 in fills vs 359.13 in the
  ledger). Net = gross − commission − spread − slippage, equal to the equity change within USD 0.02.
- **The spread/slippage split** (half each) follows the configured 2 + 2 bps.
- **Sensitivity:**

  | Costs | Net USD | Expectancy / trade | 95% CI |
  |---|---:|---:|---|
  | 0× (re-cost) | +293.72 | – | [−4.35, +10.63] |
  | 2× (re-cost) | −862.44 | −7.99 | [−15.23, −0.02] |
  | 3× (re-cost) | −1,440.52 | −13.34 | – |
  | 2× (full simulation) | −436.70 | −15.06 | 29 trades |

## 7. Risk and sizing verification

| Check | Result |
|---|---|
| Notional | Mean USD 4,820 (mapped USD 5,000 minus whole-share rounding); never above `capital_usd` |
| Planned risk | Mean USD 35.29, max USD 42.36 = 0.85 of the USD 50 cap (`max_risk_per_trade_pct` 1%). Never above the cap. |
| Independent budget formula (trader-budget adapter) | 0 of 35 trades above it in the earlier audit (decision-time inputs) |
| Daily thresholds | The USD 100 target latched on 6 days (flatten: 8 "daily target close" trades). The USD 50 loss halt latched; 5 entries were refused after a halt. **Realised days exceeded −USD 50 on 11 days** (worst −85.05): the threshold halts entries, it is not a price guarantee. |
| Drawdown | Max USD 473.54, from end-of-day equity peaks. The USD 500 breaker was not tripped (the `reset_drawdown_breaker_next_day` research setting was on). |
| Leverage | None. Buying power = cash, capped at `capital_usd`. |
| Defects | None found in sizing or accounting beyond section 4. Mapped sizing's refusals are **intentional** (no resizing, by design) but drive rank-4 path dependence. |

## 8. Experiments and rationale

Every experiment was registered before execution (`experiments_registered.json`). Each changes one
dimension and is marked `research_only`; the control is the unchanged `rules.json` configuration.

**Earlier work not repeated:**

- the dynamic exit model (`DYNAMIC_EXIT_BACKTEST.md`, rejected);
- the 200/10k configurations (they break the USD 5,000 constraint);
- cost assumptions as "experiments".

| ID | Hypothesis (from section 3) | Change | Note |
|---|---|---|---|
| E1 | Rank 3: a 1.0% stop lets signals reach their outcome | `stop.pct` 0.5 → 1.0 | **Unreachable: 0 trades.** Mapped USD 5,000 at 1% exceeds the 1% risk cap, so all 1,273 signals were refused. A design error on my part, recorded as such. |
| E2 | Rank 4: risk-adjusted sizing removes the equity-path selection distortion | `risk.position_sizing` = risk_adjusted (USD 5,000 target notional, same USD 50 risk cap, no leverage) | Repeats the 2026-11-20 scenario-C idea because of the new evidence (487 refusals) |
| E3 | Rank 3: a volume-confirmed breakout filters false breakouts | add `breakout_volume` min_ratio 1.5 | |
| E4 | Rank 3, corrected E1: wider stop at constant risk | E2 + `stop.pct` 1.0 (one change vs E2) | Registered after E1 failed, before running |

Each configuration also ran at **2× spread and slippage** (sensitivity, not a new hypothesis). That
is 4 experiments out of a maximum of 6.

## 9. Baseline vs experiments (127 sessions, 1× costs; 2× sensitivity on the right)

| Metric | Original baseline | E2 risk-adj. sizing | E3 breakout volume | E4 wide stop (on E2) | Interpretation |
|---|---:|---:|---:|---:|---|
| Trades | 108 | 180 | 15 | 160 | E2/E4 trade every approved signal; E3 is starved by mapped sizing |
| Win rate | 22.2% | 23.9% | 20.0% | 31.2% | |
| Avg win / loss (USD) | 54.89 / −19.07 | 51.46 / −20.48 | 50.48 / −31.36 | 36.12 / −27.72 | The wider stop raises the win rate but cuts wins and enlarges losses |
| Gross P&L | +293.72 | +351.74 | −148.84 | −540.07 | No configuration has a meaningful gross edge |
| Commission / spread+slippage | 218.95 / 359.13 | 368.34 / 575.88 | 30.00 / 46.01 | 326.87 / 376.27 | |
| Net P&L | −284.36 | −592.48 | −224.85 | **−1,243.21** | |
| Profit factor | 0.82 | 0.79 | 0.40 | 0.59 | |
| Expectancy USD [95% CI] | −2.63 [−9.76, 5.31] | −3.29 [−9.01, 2.46] | −14.99 [−32.05, 6.85] | **−7.77 [−13.72, −1.66]** | E4 is significantly negative |
| R-expectancy [95% CI] | −0.074 [−0.28, 0.15] | −0.091 [−0.26, 0.08] | −0.42 [−0.93, 0.23] | **−0.17 [−0.31, −0.03]** | |
| Gross R / cost R | 0.077 / 0.152 | 0.063 / 0.154 | −0.28 / 0.146 | −0.068 / 0.104 | Costs exceed gross everywhere |
| Max drawdown (USD) | 473.54 | 733.86 | 293.40 | 1,334.97 | |
| Days ≥ +100 / ≤ −50 | 6 / 11 | 9 / 25 | 1 / 1 | 5 / 23 | |
| Ending equity (USD) | 4,715.62 | 4,407.53 | 4,775.16 | 3,756.76 | |
| Test segment (last 20%) exp. | −12.61 (n = 6) | −11.23 [−20.09, −0.01] (n = 32) | −37.88 (n = 1) | −5.85 (n = 30) | Negative everywhere |
| MFE / MAE (R) | 1.26 / 1.00 | 1.23 / 1.02 | 0.93 / 1.06 | 0.94 / 0.81 | |
| Forward return 60 min (from fill) | −0.005% | −0.004% | −0.19% | −0.10% | No drift in any variant |
| Ledger / fills / equity reconcile | pass | pass | pass | pass | All engine checks pass |
| **2× spread+slippage: net (exp.)** | −436.70 (−15.06, 29 trades) | −1,272.51 (**−6.99 [−12.12, −1.53]**) | +12.82 (+0.27 [−13.04, 16.36], 48 trades) | −1,570.45 (**−9.63 [−14.92, −4.05]**) | E3's 2× result beats its 1× result. That is equity-path noise under mapped sizing (15 vs 48 trades), not robustness. |

E1 (1.0% stop with mapped sizing) has no column: 0 trades (section 8).

Monthly net, regime and exit attribution per experiment are in `all_analysis.json`. For example, E4's
exits:

| Exit | Trades | Net USD |
|---|---:|---:|
| Initial stop | 103 | −2,958.59 |
| Force close | 20 | +384.98 |
| Reversal | 16 | +453.97 |

## 10. Statistical evidence and limitations

- **Multiple testing.** 4 experiment hypotheses plus 4 cost-sensitivity runs on one dataset. At a
  Bonferroni-adjusted α of 0.05/4, no improvement would qualify, and none was observed: every
  variant's point estimate is below the baseline's except E3 at 2× costs, which is path noise.
- **Sample size.** 15–180 trades. A per-trade edge smaller than about ±USD 6–8 cannot be resolved,
  and the test segments have 1–32 trades.
- **The dataset is not untouched.** 2026-06-10 → 12-09 includes the Aug 14 – Nov 13 regression
  dataset, and the whole window was used in the six-month IBKR report and the strategy library.
- **Selection and survivorship.** Today's index members; the top-20 gap shortlist only.
- **Path dependence.** Mapped sizing makes results sensitive to small equity differences (108 vs 29
  trades between 1× and 2× costs). Any single run of the original configuration is therefore a
  noisy estimate.
- **Model limits.** Modelled spread (no historical quotes); 5-minute bars, with the stop assumed to
  fill first when a bar touches both stop and target; 109 missing RVOL look-back days.

## 11. Independent validation status

**UNAVAILABLE.**

- **Cached data:** the cache has complete gap-shortlist data only for 2026-06-10 → 12-09, which has
  been fully used. Before June it has 2–25% coverage.
- **Downloads:** excluded by this task's rules.
- **What a clean test needs:** sessions after 2026-12-09, downloaded in full, with the configuration
  frozen beforehand.

## 12. Regression tests

```
py -3 -m pytest -q tests  ->  807 passed (806 before + LedgerDuplicateTest)
```

- Files changed in this step: `src/paperbot/backtesting/engine.py` (+9/−2), `tests/test_paperbot_v2.py` (+19).
- `config/rules.json` is unchanged; experiment configurations exist only as in-memory,
  research-only copies.

## 13. Final research conclusion

**REJECTED.** On 127 sessions of IBKR data, with every accounting and reconciliation check passing:

- the Trend Join Dynamic entry shows **no measurable forward drift**;
- its gross edge (+0.08R) is **below its transaction costs** (0.15R);
- the tested corrections (risk-adjusted sizing, a wider stop, volume confirmation) do not produce a
  positive edge, and two are significantly negative.

The only reason the conclusion is not stronger is that independent data is unavailable. That limits
the rejection to "not supported by the historical evidence", not "proven impossible".
