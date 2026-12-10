# Strategy correction report

Date: 2026-12-10 · Branch `enhancements` (uncommitted on top of `a5d5640`).

**Scope and evidence base:**

- **Offline research only:** no broker connection, no orders, no deployment.
- **`config/rules.json` is unchanged.** All corrections are offline-research code or in-memory
  research variants.
- **Evidence:** the completed 75-job matrix plus 13 targeted correction jobs (`C-*`), all on
  dataset A: 65 sessions, 2026-08-14 → 2026-11-13, 1,503 symbols, USD 5,000, identical fill and cost
  model.

**Where the outputs are:**

- `backtesting/results/research_v2/summary.json`
- `backtesting/results/research_v2/diagnosis.json`
- `backtesting/results/research_v2/runs/`

> **Bottom line.**
>
> - **Two calculation defects are confirmed and fixed** for research:
>   - the net reward/risk check double-counts commission and ignores loss-side costs;
>   - the shared-portfolio controller allowed the same symbol in two strategies.
>
>   Four research-tooling defects are also fixed.
> - **No strategy correction survived validation.** The one strategy-level hypothesis with relative
>   support is that Momentum Pullback's pullback entry beats a breakout entry on the same trend filter
>   (+USD 5.79 per trade, CI [−0.13, +12.10]). Even so, Pullback itself has no statistically positive
>   edge, and it turns negative at 2× execution costs.
> - **The root cause is the cost hurdle.** Costs are about 0.20R per trade at this account size, and
>   the measured gross edges are 0.01–0.31R. Every strategy sits at or below that hurdle.
> - **These are failed or unproven hypotheses, not implementation defects.**

## 1. Summary table

All figures are dataset A, 1× costs. "OOS" is the last 20% of sessions (13 sessions), expectancy per
trade with its 95% CI.

| Strategy | Structural problem | Root cause | Correction tested | Baseline (exp / net) | Corrected (exp / net) | OOS result (corrected) | Verdict |
|---|---|---|---|---|---|---|---|
| **Momentum Pullback** | The pullback-vs-breakout experiment was invalid: 0 trades | **Implementation (experiment-design) defect.** `pullback_depth` needs bars after the high; `new_high_of_day` needs the last bar to be the high | C1: trend filter + RVOL + `new_high_of_day`, pullback factors removed | +0.96 [−3.82, 6.04] / +94.27 | Breakout: **−4.83 [−8.33, −1.24]** / −564.77 | Breakout −0.34 (22) | **Corrected.** Pullback entry beats breakout by +5.79/trade [−0.13, 12.10]; the breakout entry is significantly negative. The pullback hypothesis is *relatively* supported but not *absolutely* profitable |
| Momentum Pullback | Cost sensitivity: +94 → −307 at 2× execution | Costs ≈ 0.20R per trade (USD 1 minimum commission on a ~USD 18 R, plus 8 bps on a ~1.1% stop); gross edge ≈ 0.18R | C2: stop twice as wide at the same USD risk | +0.96 / +94.27; 2×: −3.13 / −306.79 | −0.48 [−5.06, 4.44] / −36.57; 2×: −1.47 / −111.74 | +3.18 (18) [−6.67, 13.77] | **Rejected.** Less cost-sensitive, but it gives up the 1× gross edge (gross +421.68 → +172.72) |
| **VWAP Momentum** | No independent predictive value; overlapping factors | **Hypothesis failure.** Market-adjusted return to the close is +0.016% (CI [−0.49, 0.51]). Persistence alone is significantly negative (−4.34 [−7.93, −0.38]). Persistence and slope signals overlap (Jaccard 0.36). The 0.67 sensitivity value was identical to 0.8, because at 6 bars both need 5 bars above VWAP | C2: wide stop | −0.27 [−5.01, 4.95] / −23.55 | −1.88 [−5.53, 1.72] / −129.85 | −0.08 (13) | **Rejected.** The hypothesis is unsupported. The only positive ablation (without persistence, +2.28) is inside the CI and one of 63 variants, so it was not adopted |
| VWAP Momentum | Corrected net R/R check | The defect does not bind at threshold 1.5 (realized ratio ≈ 1.8) | C3: all-costs basis | −0.27 / −23.55 | Identical (86 trades) | identical | No effect at the current configuration |
| **Relative Strength** | Negative gross and net in every regime | **Hypothesis unsupported, with a sample caveat.** Gross is −0.01R… +0.01R. The 60-minute forward drift is +0.38% [0.07, 0.72], but the drift to the close is not significant (+0.10% market-adjusted). On the gap shortlist, RS candidates are stocks already extended over 20 days *and* gapping. The RS-ranked scanner run (+0.25, 44 trades) had 5,850 missing symbol-days, so the gap sample cannot be ruled out as the cause | C2: wide stop | −4.12 [−9.30, 1.51] / −271.80 | −2.12 [−7.10, 2.90] / −97.37; 2×: −1.86 / −85.48 | +5.06 (9) [−6.26, 15.23] | **Rejected.** Still negative; the OOS sample is n = 9. The hypothesis is not supported on available data and is untestable outside the gap sample without more cached data |
| Relative Strength | Corrected net R/R check | Does not bind | C3 | −4.12 / −271.80 | Identical | identical | No effect |
| **TJ Optimized** (benchmark) | The net R/R check understates loss-side costs | **Confirmed calculation defect** (section 3) | C3: all-costs basis, isolated research copy | +0.31 [−5.09, 5.83] / +15.50 (50) | −0.30 [−5.74, 5.54] / −15.46 (51) | −6.20 (9) | **Defect confirmed and fixed (research-only).** Small effect at current settings |
| TJ Optimized | Cost sensitivity | Cost/R 0.24 on a ~0.9% stop | C2: ATR 3.0 stop | +0.31 / +15.50; 2×: −2.48 / −121.60 | **+1.53 [−3.35, 6.56] / +59.52**; 2×: −0.61 / −22.99 | **−13.15 (6) [−22.70, −2.90]** | **Rejected.** In-sample gain; the final segment is significantly negative (folds +7.98, +2.41, −7.31) |
| TJ Long, TJ Dynamic | Benchmarks; known sizing and attribution issues (section 5) | Documented, not changed | – | −0.85 / −87.69; −8.73 / −305.52 | – | – | Kept unchanged as benchmarks |

## 2. Diagnosis: structural quantitative weaknesses

> **Superseded R figures:** the R-denominated rows in this section and in section 4 (gross R, net R, cost/R) used the fill-based R. Section 10 replaces them with the planned R the sizing enforces. The conclusions are unchanged.

Source: `diagnosis.json`, computed from the existing trade ledgers and the cached 5-minute bars.

| | TJ Long | TJ Dynamic | TJ Optimized | VWAP | RSM | Pullback |
|---|---|---|---|---|---|---|
| Median stop distance (% of price) | 4.14 | – | 0.94 | 1.12 | 0.99 | 1.02 |
| Mean R (USD) / mean cost per trade (USD) | 20.4 / 2.48 | – | 16.2 / 3.51 | 18.2 / 3.39 | 17.9 / 3.37 | 18.9 / 3.34 |
| **Cost / R** | 0.13 | – | **0.24** | **0.22** | **0.21** | **0.20** |
| **Gross expectancy (R) [95% CI]** | – | – | 0.17 [−0.16, 0.51] | **0.31 [0.00, 0.66]** | 0.01 [−0.28, 0.33] | 0.18 [−0.06, 0.45] |
| Net expectancy (R) | −0.08 | −0.78 | −0.07 | +0.09 | −0.20 | −0.02 |
| Initial-stop exits: count, mean R | 11, −1.17 | 28, −1.47 | 25, −1.30 | 40, −1.21 | 32, −1.18 | 41, −1.19 |
| Losses worse than −1.05R | 11 | 19 | 23 | 39 | 32 | 41 |
| Theoretical payoff | n/a (partials) | mapped | 2R | 2R | 2R | 2R |
| Realized payoff (avg win / avg loss) | 0.95 | 2.84 | 1.22 | 1.12 | 0.98 | 1.15 |
| Take-profit exits: count, mean R | – | – | 4, 2.77 | 13, 3.01 | 7, 2.46 | 13, 2.65 |
| Trades reaching MFE ≥ 1R / ≥ 2R | 14 / 2 | 10 / 4 | 25 / 9 | 41 / 23 | 25 / 12 | 51 / 18 |
| Reached 1R but net ≤ 0 | 2 | 5 | 7 | 5 | 3 | 8 |
| Forward return +60 min (% up) | +0.05% (50.5) | −0.17% | **+0.39% [0.01, 0.77]** | +0.20% [−0.06, 0.45] | **+0.38% [0.07, 0.72]** | **+0.31% [0.05, 0.56]** |
| Forward return to 15:55 | +0.55% | +1.08% | +0.37% | +0.17% | +0.41% | +0.30% |
| Market-adjusted to the close (vs SPY) | +0.64% [−0.11, 1.67] | +1.23% | **+0.58% [0.09, 1.10]** | +0.02% | +0.11% | +0.15% |

**Findings, each classified as a defect or a hypothesis:**

1. **Realized vs theoretical R (no defect).** Initial stops realize about −1.2R instead of −1R. The
   difference is fully explained by the modelled costs:

   | Component | Approximate share of R |
   |---|---|
   | Entry commission (USD 1) | ≈ 0.06R |
   | Exit commission (USD 1) | ≈ 0.06R |
   | Stop slippage (4 bps on about USD 2,000) | ≈ 0.04R |
   | Occasional gap-through-stop fills | the remainder |

   Take-profit exits realize 2.5–3.0R because they are net targets on a fill-based R and sometimes
   fill at a gapped-up open. The realized payoff of about 1.1 (vs the 2R design) comes from the exit
   mix: only 13–15% of trades reach the take profit, while 23–33% are force-closed at small gains.
   Break-even at 1R rarely turns a winner into a scratch (3–8 trades). **The exit logic behaves as
   designed; it is not premature.**
2. **Cost sensitivity (structural, not a defect).** At USD 5,000 with 0.5% risk, R is about USD 18.
   The USD 1 minimum commission per side alone is about 0.11R, and spread plus slippage on a ~1.1%
   stop adds about 0.1R. A strategy therefore needs gross expectancy above about 0.2R. Only VWAP's
   gross estimate (0.31R) clears it, and its CI touches zero.
3. **Directional behaviour (no short functionality added).** The 60-minute forward drift after
   signals is positive and significant for Pullback, RSM and Optimized, so the signals point up on
   average. Market-adjusted returns to the close are significant only for Optimized (+0.58%). The
   stops at about 1% are inside normal intraday noise: 41–48% of trades hit the initial stop before
   the drift is realized. Widening the stop (C2) was the direct test of this; it did not convert the
   drift into net profit (section 1).
4. **Opening-gap shortlist bias.** All strategies see only the 20 largest gappers per day (gaps of
   1.3–84%).

   | Strategy | Expectancy by gap tercile (small / medium / large gap) |
   |---|---|
   | Pullback | −4.02 / +0.37 / +6.38 (*monotonic*) |
   | VWAP | −1.30 / −1.57 / +2.02 |
   | RSM | −6.27 / −6.66 / +0.58 |
   | TJ Long | no monotonic pattern |

   Expectancy by gap rank (1–5 / 6–10 / 11–20) is non-monotonic for every strategy. Results are
   therefore conditional on gappers. A broader sample cannot be tested offline:
   - only the top 20 per day is cached;
   - the extra cached symbol-days exist because those symbols gapped on *later* days (RVOL warm-up),
     so using them would introduce look-ahead selection;
   - the Nov 16–25 holdout has 0–10 of 20 names cached and no SPY 5-minute bars.

   **Not resolvable without new data.**
5. **Parameter instability and overfitting.** The walk-forward selection changed variant between
   folds for VWAP and Pullback and lost out of sample for all three strategies. 63 variants on one
   65-session dataset create a large multiple-testing burden. No in-sample "winner" was adopted.
6. **Look-ahead and fills (no defect found).**
   - Intraday factors use completed bars only; this is tested.
   - Daily factors use prior bars and are date-aligned; this is tested.
   - Entries fill from the next bar open with a 0.2% marketable limit.
   - In 1–11 trades per strategy the entry filled below the stop on a gap; these are realistic and
     count as losses.
   - A bar that touches both the stop and the target is assumed to hit the stop first, which is
     conservative.
7. **Regime dependency.** RSM is negative in all four regime buckets. Pullback is positive in low
   volatility (+3.99, n = 47) and negative in high volatility (−1.83, n = 51). All bucket CIs include zero.

## 3. Confirmed calculation defect: net reward/risk

**Source verification.**

- **The reward is already net.** `blocks/exit.py:124-146` (`take_profit_r`) exits at the price
  where selling nets `trade_target_r × R`, with R = qty × (IBKR avgCost − initial stop). The avgCost
  includes the buy commission, and `core/sizing.net_exit_price` nets the exit commission and
  `exit_slippage_bps`.
- **The legacy check subtracts costs again on the wrong side.** `core/sizing.py:144`
  (`reward_risk_problem`, legacy basis) computes `(trade_target_r × R − round-trip commission) / R`.
  That subtracts commission from an already-net reward (double counting) and ignores the costs that
  make the stop loss larger than R: stop slippage and exit commission.

**Correction** (`core/sizing.py:123` `net_reward_risk`, `all_costs` basis). Every cost is counted
exactly once, at the worst-case fill (the limit price):

```
R_exec = qty·(limit − stop) + entry commission        # the R take_profit_r scales
reward = trade_target_r · R_exec                      # already net of exit costs
loss   = R_exec + qty·stop·exit_slippage_bps + exit commission at the slipped stop fill
ratio  = reward / loss  ≥ min_net_reward_risk
```

**No double counting.** Entry spread and slippage are inside the limit price. The exit spread is
part of `exit_slippage_bps`; the simulator's 2 + 2 bps equals the configured 4 bps exit slippage.

**Isolation.** The basis is a new risk key, `net_reward_risk_basis`:

- `"commission"`: the default and unchanged legacy behaviour (`core/risk.py:191`, `:333`, `:492`).
- `"all_costs"`: refused by `core/profile.py:368` unless the strategy is `research_only`. Every
  approved strategy keeps `commission` (`tests/test_risk_policy.py` pins it explicitly).

**Comparison on identical inputs** (C3, dataset A, 1×):

| Strategy (threshold) | Basis | Qualified signals | Rejected by net R/R | Trades | Trades/day | Exp. [95% CI] | Net USD | Max DD |
|---|---|---|---|---|---|---|---|---|
| TJ Optimized (1.8) | commission (legacy) | 52 | 0 | 50 | 0.77 | +0.31 [−5.09, 5.83] | +15.50 | 151.32 |
| TJ Optimized (1.8) | **all_costs** (research copy) | 54 | **1** | 51 | 0.78 | −0.30 [−5.74, 5.54] | −15.46 | 151.32 |
| VWAP / RSM / Pullback (1.5) | commission → all_costs | 94 / 72 / 106 | 0 → 0 | 86 / 66 / 98 | same | identical | identical | identical |

**Interpretation.** The defect is real, but at today's settings it is quantitatively small.

- **Why it barely binds:** for a typical trade (R ≈ USD 17), the legacy ratio is ≈ 1.88 and the
  corrected ratio ≈ 1.81.
- **Optimized:** the 1.8 threshold rejects 1 more signal; the freed slot changes the later trade
  sequence (51 trades).
- **Research strategies:** their 1.5 threshold never binds. The `max_commission_pct_of_risk` filter
  (10% of R) rejects low-R trades first.
- **Earlier estimate withdrawn:** the previous message estimated that "88% of Optimized trades fall
  below 1.8". That estimate was **wrong**: it charged entry spread and slippage on top of a
  limit-based R, which double-counts them. The verified corrected calculation gives 1 rejection.

**Tests** (`tests/test_paperbot_v2.py:512` `NetRewardRiskTest`):

- a hand-computed ratio (52.00 / 27.99);
- enforcement at the configured threshold (1.86 < 1.9 is refused; legacy 1.92 passes);
- a tight stop refused at 1.5;
- legacy unchanged;
- `all_costs` refused on a live-eligible strategy and validated.

## 4. Gross vs costs vs net (investigation)

Net expectancy in R ≈ gross R − cost/R, per strategy:

| Strategy | Gross R | − Cost/R | ≈ Net R | Observed net R |
|---|---|---|---|---|
| VWAP | 0.31 | 0.22 | ≈ 0.09 | +0.09 |
| Pullback | 0.18 | 0.20 | ≈ −0.02 | −0.02 |
| Optimized | 0.17 | 0.24 | ≈ −0.07 | −0.07 |
| RSM | 0.01 | 0.21 | ≈ −0.20 | −0.20 |

The accounting reconciles exactly. There is no hidden cost leak.

**Why expectancy in USD and in R can disagree in sign** (VWAP: −USD 0.27 vs +0.09R): losers carry
larger R in USD terms, because sizing is in whole shares and higher-priced symbols have larger USD R.

**Cost split.**

- Commission is the largest single cost: 172 / 132 / 196 USD for VWAP / RSM / Pullback, against
  spread + slippage of 120 / 90 / 131.
- It is fixed per order (the USD 1 minimum), so it cannot be reduced by better execution.
- It can only be diluted by a larger R. That means a larger account or a higher risk percentage,
  both of which are configuration decisions reserved to the owner.

## 5. Trend Join benchmarks (kept unchanged)

- **Sizing.** `trend_join_dynamic` sizes above the independent max-loss formula on 9 of 35 trades.
  This is the known R1 mapped-sizing defect, retained deliberately as a benchmark. Risk-adjusted
  Optimized does so on 2 of 50 (fill vs limit pricing, within one share plus rounding).
- **Cost accounting.** `trend_join_long` has no `costs` block. Its fee filter uses IBKR Fixed
  without slippage, while the simulator charges 2 + 2 bps. Its 62 "commission > 10% of R" sizing
  rejections are evaluated on commission only. This is documented, not changed, because it affects a
  live-eligible strategy.
- **Exit attribution.** A trade with several exits is labelled by the combination (for example
  "partial profit + force close"), so the P&L of the partial and of the remainder are not separable
  in the exit mix. 80 of 103 TJL trades end at force close (mean −0.07R). The partial-profit
  combinations carry all the positive P&L (11 trades, +217.76). This is a reporting limitation, not
  a calculation error.

## 6. Execution-cost and daily-threshold statistics (correction runs)

| Run | Gross | Net 1× | Net 2× exec | PF 1× | Win% | Payoff | Max DD | Days ≥ +100 / ≤ −50 | Trades/day |
|---|---|---|---|---|---|---|---|---|---|
| Pullback baseline | 421.68 | 94.27 | −306.79 | 1.10 | 49.0 | 1.15 | 328.87 | 0 / 2 | 1.51 |
| Pullback wide stop | 172.72 | −36.57 | −111.74 | 0.94 | 47.4 | 1.05 | 205.69 | 0 / 0 | 1.17 |
| Pullback breakout (corrected) | −165.34 | −564.77 | – | 0.56 | 35.0 | 1.03 | 564.76 | 0 / 4 | 1.80 |
| VWAP baseline | 268.35 | −23.55 | −200.68 | 0.97 | 46.5 | 1.12 | 312.43 | 0 / 1 | 1.32 |
| VWAP wide stop | 57.10 | −129.85 | −180.22 | 0.73 | 47.8 | 0.79 | 247.50 | 0 / 0 | 1.06 |
| RSM baseline | −49.44 | −271.80 | −340.23 | 0.64 | 39.4 | 0.98 | 333.16 | 0 / 0 | 1.02 |
| RSM wide stop | 25.59 | −97.37 | −85.48 | 0.74 | 41.3 | 1.05 | 173.96 | 0 / 0 | 0.71 |
| Optimized baseline | 191.02 | 15.50 | −121.60 | 1.04 | 46.0 | 1.22 | 151.32 | 0 / 0 | 0.77 |
| Optimized wide stop | 168.16 | 59.52 | −22.99 | 1.27 | 56.4 | 0.98 | 118.12 | 0 / 0 | 0.60 |

**What wider stops do:**

- They cut costs by 35–45% (fewer shares) and reduce drawdowns.
- They make RSM and Optimized less cost-sensitive.
- They do not create a statistically positive edge anywhere.
- Optimized's in-sample improvement reverses in the final segment (−13.15 per trade, CI excluding zero).

**Daily thresholds.** No run reached the USD 100 day. In the shared-portfolio replay, the
duplicate-symbol fix now blocks 33 overlapping entries in the research-three replay (net −240.32,
previously −166.74) and 79 in the all-six replay (−539.51).

## 7. Exact implementation changes (this step)

| File | Change |
|---|---|
| `src/paperbot/core/sizing.py:123-171` | `net_reward_risk()` (all-costs ratio). `reward_risk_problem()` branches on `net_reward_risk_basis`; the legacy path is unchanged. |
| `src/paperbot/core/risk.py:191, 333, 492-498` | `Limits.net_reward_risk_basis` (default `"commission"`), `NET_REWARD_RISK_BASES`, validation (requires `costs`). |
| `src/paperbot/core/profile.py:368-371` | `all_costs` is refused unless the strategy is `research_only`. |
| `src/paperbot/core/portfolio.py:253-259` | `us_trading_day()`: the controller resets only on US market sessions (holidays excluded; weekday fallback outside the calendar). |
| `src/paperbot/core/portfolio.py:438-442` | One position per symbol across all strategies (was per strategy-symbol). |
| `src/paperbot/research/harness.py:210` | `research_config()`: capital and 1× spread/slippage come from `rules.json` `portfolio` (were hard-coded). |
| `src/paperbot/research/harness.py:128-151` | Correction jobs C1–C3. |
| `src/paperbot/research/harness.py:183` | The `ops` change type, applied to in-memory copies only. |
| `src/paperbot/research/analytics.py:147`, `src/paperbot/research/portfolio_sim.py:136` | Daily target and loss thresholds are passed from config (were hard-coded 100 / 50). |
| `src/paperbot/research/skill_adapters/risk_check.py:30-36, 63` | Releases cash when an earlier entry has exited (removes the adapter's false "cash" blocks: 5–11 per strategy → 0). |
| `tests/test_paperbot_v2.py:455` (`CorrectionFixesTest`, 5 tests), `:512` (`NetRewardRiskTest`, 4 tests) | New regression tests. |
| `tests/test_risk_policy.py` | Pins `net_reward_risk_basis: "commission"` for every approved strategy. No assertion was removed or loosened. |
| `config/rules.json` | **Unchanged.** |

**Rejected and not implemented:**

- every in-sample improvement: VWAP without persistence, Pullback without RVOL, a 3% minimum run,
  wide stops;
- changing the live-eligible benchmarks' cost basis;
- portfolio → strategy configuration propagation. It does not affect the validity of any result
  here; it remains an open audit item.

## 8. Regression results

```
py -3 -m pytest -q tests            -> 801 passed, 6 warnings
py -3 -m unittest discover -s tests -> Ran 801 tests, OK
```

The count was 792 before this step: 9 new tests, no failures, no skips added.

## 9. Remaining statistical and data limitations

- **Small samples.** 46–117 trades per run. Edge differences smaller than about USD 5 per trade
  cannot be resolved. The OOS segment has only 6–24 trades.
- **No untouched data.** The Nov 16–25 holdout is unusable: 0–10 of 20 shortlist names cached, no
  SPY bars. Dataset B is data-impaired for the research strategies. A clean test needs new sessions
  downloaded in full.
- **Selection.** Every result is conditional on the top-20 opening-gap shortlist and on today's
  index members (survivorship bias).
- **Multiple testing.** 88 variants were run on one 65-session dataset.
- **Model limits.** Modelled spread (no historical quotes); 5-minute bar resolution; the
  shared-portfolio figures are a completed-trade replay, not a simultaneous simulation.
- **Account size.** At USD 5,000, fixed commissions alone cost about 0.11R per trade. The strategies
  would need a gross edge above about 0.2R that none demonstrably has.

---

## 10. Final defect closure (four authorized items)

Scope: closed. No strategy parameters, live-eligible behaviour, engine, sizing or `config/rules.json`
changed. **No new backtests were run.** The inheritance resolves today's configuration to
byte-identical rules (tested), so every existing run stays valid. All figures come from the existing
dataset-A trade ledgers.

| Authorized item | Confirmed defect | Root cause | Correction | Validation evidence | Final status |
|---|---|---|---|---|---|
| **1. Dynamic sizing risk** (9/35 "violations") | **No sizing defect.** There was a measurement defect in the offline cross-check. | All 9 trades are gap fills **at or below the stop** (`gap_through_stop`). The cross-check used the fill price, and with fill ≤ stop the formula returns 0 shares. At the decision-time limit price every trade risked USD 32.24–36.36 against a USD 47.00–50.00 cap. `_size_mapped` (`core/sizing.py:57-58, 110-115`) enforces `max_risk_per_trade_pct` at the limit price and skips when it binds. A second artefact: start-of-day equity understated the sizing equity after a same-day winner (RSM, 2 trades at 1.004×). | `research/harness.py:342` `budget_crosscheck` uses decision-time inputs: the entry order's limit price and equity at the signal (start of day plus that day's earlier closed P&L). Gap fills are counted separately. | Recomputed from the ledgers, every strategy is **0 above the formula**. Max planned risk / cap: Dynamic 0.735, RSM 0.999, others 1.000. Gap fills: Dynamic 9, Optimized 2, VWAP 1. Test `test_budget_crosscheck_uses_decision_time_inputs` (the MRNA trade). | **Closed: not a defect.** Modelled risk complies with its constraints. Realized losses beyond the cap come from execution gaps. |
| **2. Portfolio configuration consistency** | **Confirmed.** Capital, profit threshold, loss threshold and costs were duplicated with no precedence. Raising them was silently ignored; lowering them failed only for capital. | Research strategies read only their own `risk` sections; the top-level `portfolio` section was never inherited. | `core/portfolio.py:259-300` `resolve_research_risk()` sets explicit precedence for **research_only strategies, offline only**: `portfolio` is authoritative; a key the strategy omits is inherited; a repeated key must be equal, otherwise `ConfigError` (a conflict is rejected, never overridden). Costs: commission fields are inherited by name, and `exit_slippage_bps` = `half_spread_bps + slippage_bps`, the same total the simulator charges on an exit, so nothing is double-counted. It is called by `load_portfolio_config` (`:247`, validation) and by `harness.variant_rules` (`research/harness.py:170`). Live-eligible strategies are untouched. | Temporary configs with an **increase** (10,000 / 200 / 100, slippage 3) and a **decrease** (2,500 / 50 / 25, slippage 1): all three research strategies load the inherited capital, target, loss and exit slippage, the harness starting capital follows, and `trend_join_long` stays at 5,000. Conflicts are rejected (`capital_usd 5000.0 conflicts with portfolio.capital_usd`, `exit_slippage_bps 6.0 conflicts`). Today's file resolves to identical rules. Tests `test_portfolio_precedence_inherits_increase_and_decrease`, `test_conflicting_values_are_rejected_not_overridden`, `test_current_config_resolves_to_identical_values`. | **Corrected (offline research).** |
| **3. TJL fee-filter semantics** | **No defect.** | `commission_drag` (`core/risk.py:127`) is documented as "Why the **commission** is too large a share of the trade's risk R". The limit is named `max_commission_pct_of_risk`, with the field comment "round-trip **fees** vs. R" (`core/risk.py:156`). It computes `round_trip_commission` = 2 × (commission + `fees_per_share`), IBKR Fixed without a `costs` block. The implementation matches its documented purpose. Spread and slippage are deliberately outside it; the simulator charges them in the fill price, so nothing is double-counted. | None. Retained unchanged. | Source review; the existing tests (`test_risk_policy.py` reference scenarios, `test_optimized.py`) still pass. | **Closed: not a defect.** |
| **4. Expectancy reconciliation** ($ vs R) | **Confirmed (research metric definition).** The R figures in sections 2 and 4 used the fill-based R, which is wrong in two ways. | The fill-based R, `qty × (fill − stop)`, the same as the engine's `r_multiple`: (a) is undefined for gap fills at or below the stop, so those losers drop out of R averages (Dynamic 9, Optimized 2, VWAP 1); (b) gives extreme multiples when a fill lands just above the stop. That produced the spurious sign split (VWAP −USD 0.27 vs +0.09R). | `research/analytics.py:146` `r_expectancy()`: R on the **planned** risk the sizing enforced, `qty × (entry limit − stop)` > 0 for every trade, plus the exact identity mean(net) = mean(R)·mean(r) + cov(R, r). It is used by `analyse_run` (`:254`). The engine's `r_multiple` column is unchanged, which keeps benchmark ledgers reproducible. | Every strategy reconciles to the cent (table below), and $ and R signs agree for all six. Test `test_planned_r_expectancy_reconciles_with_the_ledger` (keeps the gap loser; identity holds). | **Corrected (offline research).** Sections 2 and 4 R values are superseded by the table below. |

### Expectancy reconciliation (dataset A, planned R; same ledgers)

| Strategy | Trades | $ expectancy | R expectancy [95% CI] | Mean planned R (USD) | mean(R)·mean(r) | cov(R, r) | Sum = $ expectancy | Gross R | Cost R | Engine r_multiple blanks |
|---|---|---|---|---|---|---|---|---|---|---|
| TJ Long | 103 | −0.85 | −0.038 [−0.13, 0.06] | 22.82 | −0.864 | +0.013 | −0.851 ✓ | +0.071 | 0.109 | 0 |
| TJ Dynamic | 35 | −8.73 | −0.250 [−0.54, 0.09] | 34.67 | −8.656 | −0.073 | −8.729 ✓ | −0.099 | 0.151 | 9 |
| TJ Optimized | 50 | +0.31 | +0.021 [−0.21, 0.26] | 23.87 | +0.507 | −0.197 | +0.310 ✓ | +0.168 | 0.147 | 2 |
| VWAP | 86 | −0.27 | −0.010 [−0.21, 0.20] | 24.03 | −0.239 | −0.035 | −0.274 ✓ | +0.131 | 0.141 | 1 |
| RSM | 66 | −4.12 | −0.178 [−0.40, 0.07] | 23.17 | −4.133 | +0.015 | −4.118 ✓ | −0.033 | 0.145 | 0 |
| Pullback | 98 | +0.96 | +0.040 [−0.16, 0.25] | 24.10 | +0.970 | −0.008 | +0.962 ✓ | +0.179 | 0.139 | 0 |

**Why the signs looked different.** The difference was a **definitional** artefact, not a weighting
effect.

- The covariance terms are small (|cov| ≤ USD 0.20), so how trades are weighted barely matters.
- The fill-based R was smaller than the planned R, because fills sit below the 0.2% marketable limit,
  and undefined for gap fills.
- That inflated |r| and dropped the worst gap losers.

**Effect on earlier statements.** On planned R, costs are 0.11–0.15R (not 0.20–0.24R), and gross
edges are −0.10R to +0.18R. The conclusion is unchanged: every gross edge is at or below its cost,
and no R-expectancy CI excludes zero.

### Files changed in this closure step

| File | Change |
|---|---|
| `src/paperbot/core/portfolio.py:247, 259-300` | `INHERITED_RISK`, `INHERITED_COSTS`, `resolve_research_risk()`, conflict check in `load_portfolio_config`. |
| `src/paperbot/research/harness.py:170` | `variant_rules` starts from the resolved rules. |
| `src/paperbot/research/harness.py:342` | `budget_crosscheck` uses decision-time inputs and counts gap fills separately. |
| `src/paperbot/research/analytics.py:146, 254` | `r_expectancy()` (planned R, CI, decomposition, gross and cost R) added to `analyse_run`. |
| `tests/test_paperbot_v2.py:47` | `inheriting_rules()` helper. |
| `tests/test_paperbot_v2.py:576` | `DefectClosureTest`, 5 tests. |
| `tests/test_paperbot_v2.py:171, 506` | Two tests written earlier in this work (not part of the 746-test baseline) changed only the portfolio while the strategies repeated USD 5,000. Under the new precedence that is a rejected conflict, so they now use `inheriting_rules()`. No original-baseline test was changed. |
| `backtesting/results/research_v2/summary.json` | Re-analysed from the existing runs (no new simulations). |

### Regression results

```
py -3 -m pytest -q tests            -> 806 passed
py -3 -m unittest discover -s tests -> Ran 806 tests, OK
```

The count was 801 before this step: 5 new tests, no failures, no skips. `config/rules.json` is
unchanged. Benchmark ledgers are unchanged (TJL 103 trades / −87.73), because the engine, sizing and
strategy configs were not modified.

### Unintended behaviour changes

- **None for live-eligible strategies or the engine.**
- **One intended change in offline research:** a `portfolio` value that differs from a research
  strategy's repeated value is now a `ConfigError`. Previously it was silently ignored, or, for
  capital decreases only, rejected.

### Unresolved blockers

None for the four items.

### Separately documented observations (not implemented)

| Severity | Observation | Evidence | Impact |
|---|---|---|---|
| Low | The engine's `r_multiple` column is blank for gap fills at or below the stop, and fill-based elsewhere. | 12 blank trades across the A baselines (above). | Any consumer averaging that column drops gap losers. Research analytics now use planned R. Changing the engine column would alter benchmark ledgers. |
| Low | `max_order_value` (4,750) and `target_notional_usd` (5,000) are absolute USD and are not inherited from the portfolio capital. | `config/rules.json` research `risk` sections. | If portfolio capital is lowered below 4,750, these caps exceed capital. Sizing still caps at `capital_usd`, so there is no leverage. It is a semantic inconsistency only. |
| Low | `rules.json` research strategies still repeat the inherited keys (equal values). | `resolve_research_risk` accepts equal values. | To change the portfolio with a single edit, the owner must delete the repeated keys. That is not done here: the live loader requires `max_daily_loss` in every strategy's risk section. |
