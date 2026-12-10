# Paperbot final closure report: `trend_join_dynamic`

Date: 2026-12-11 · Branch `enhancements` (uncommitted).

**Scope:**

- Offline only. No broker connection, no data download, no order.
- `config/rules.json` is unchanged; every experiment is an in-memory, `research_only` copy.

**Artifacts:** `backtesting/results/trend_join_dynamic_study/`

| File | Contents |
|---|---|
| `jobs.json` | Run folders |
| `experiments_registered.json` | Experiments recorded before execution |
| `all_analysis.json`, `coverage_analysis.json` | Metrics |
| `coverage_detail_*.json` | Per-symbol-day funnel data |

**Detail is in:** `TREND_JOIN_DYNAMIC_ENHANCEMENT_REPORT.md` (root causes and experiments),
`SIX_MONTH_IBKR_BACKTEST_REPORT.md` and `STRATEGY_CORRECTION_REPORT.md`.

## Final statuses

**Engineering status: COMPLETE.** Every mandatory acceptance criterion passes (section 13).

**Strategy research status: REJECTED.**

- **Every configuration is negative after costs:** the baseline, four experiments and the broader
  coverage comparison.
- **Several are significantly negative:** E4, E2 at 2× costs, the baseline at 2× costs, and
  forward drift under broader coverage.
- **None has a confidence interval above zero.**
- **No independent validation is possible:** there is no untouched data (section 15). That limits the
  claim to "not supported by the historical evidence"; it does not prove the strategy can never work.

## 1. Executive summary

| | Finding |
|---|---|
| Baseline | Reproduced exactly, twice (B0, and C0 with instrumentation): 108 trades, −USD 284.36, ending equity USD 4,715.62. Ledger, fills and equity reconcile; all six engine self-checks pass. |
| Defects | One confirmed simulation defect (duplicate ledger rows on re-filled partial entries), fixed in `backtesting/engine.py`, with a regression test. No other technical issue reproduced as a defect (section 3). |
| Coverage | The backtest evaluates **13.5%** of eligible gappers: the top-20 shortlist, 2,498 of 18,543 symbol-days. The live prefilter considers the top 100. Broader coverage (top 100) was evaluated with the unchanged strategy, but only 57% of its symbol-days are cached. |
| Experiments | E1 (wider stop, mapped sizing) was unreachable (0 trades). E2 (risk-adjusted sizing), E3 (volume confirmation) and E4 (corrected E1) are all negative. All 2× cost runs are complete. |
| Root cause | No measurable post-entry drift. A gross edge of +0.08R sits below costs of 0.15R. The trade count is dominated by mapped-sizing capital refusals. |

## 2. Verified baseline

The baseline matches all 17 reference values exactly:

| Item | Value |
|---|---|
| Ending equity | 4,715.62 |
| Trades | 108 |
| Win rate | 22.2% |
| Avg win / loss | 54.89 / 19.07 |
| Gross | 293.72 |
| Commission | 218.95 |
| Spread + slippage | 359.13 |
| Net | −284.36 |
| Profit factor | 0.82 |
| Max drawdown | 473.54 |
| Initial stop-outs | 81 |
| Stop-outs within 30 min | 76 |
| Capital refusals | 487 |
| Days ≥ +100 / ≤ −50 | 6 / 11 |

These are from the **verified re-runs** B0 and C0, which are identical. Full reconciliation is in
`TREND_JOIN_DYNAMIC_ENHANCEMENT_REPORT.md` §2.

## 3. Confirmed defects and corrections

| Area | Result | Evidence |
|---|---|---|
| **Duplicate ledger** | **Defect, fixed.** A re-filled partial entry was listed once per close. | `engine.py:1150-1156` (a trade is appended to the closed list once; the final close sets the exit time) and `:1190-1192` (a re-opened, still-open trade is listed once). Test `tests/test_paperbot_v2.py:652`: 3 rows before, 1 after. GOLF 2026-06-26 reproduced in isolation. |
| Partial fills | PASS | Ledger shares = buy fills = sell fills in every run (B0 4,718/4,718/4,718; C1 and all experiments equal). The partial fill is volume-capped at 10% of bar volume. |
| Capital accounting | PASS | Notional never exceeds `capital_usd` or cash; max planned risk is 0.85 of the USD 50 cap. Mapped-sizing refusals are **intentional configuration** (no resizing, by design), not a defect. |
| Signal vs fill price | PASS, distinguished | Signal = last completed close; the fill is the next bar's open, at or below the limit. The mean fill is 32.1 bps below the signal and 54.4 bps below the limit. Both are recorded (`orders.csv` limit, `trades.csv` fill, analysis `fill_vs_signal_bps`). |
| Stop reference price | PASS, consistent with documentation | `blocks/stop.py:37-49` `pct_below_entry` is documented as "pct percent below the last completed close (the entry's reference price)", which is what it computes. It is not referenced to the fill. That this sits ~0.18% below the average fill is a strategy property (root cause 3), not a defect. |
| Risk accounting | PASS, distinguished | Planned R = qty × (limit − stop), mean USD 35.29. Realised loss on stop-outs averages USD 19.60 (fills below the limit). R-expectancy is reported on planned R (`research/analytics.r_expectancy`). |
| Transaction costs | PASS | Commission in the ledger = fills (218.95). Spread and slippage are inside the fill prices, recorded once (359.13 vs 359.14). Net = equity change (−284.36 / −284.38). |
| Configuration inheritance | PASS | `resolve_research_risk` resolves today's `rules.json` to identical values (test `test_current_config_resolves_to_identical_values`). Dynamic is live-eligible and not inherited. |
| Session controls | PASS | Daily target latched 6× (8 flatten closes); loss halt latched (5 entries refused). Realised days below −USD 50 (11) are expected: the threshold is a trigger, not a price guarantee. |
| Restart and recovery | PASS | Test groups in section 10. |
| End-of-session reconciliation | PASS | `equity_reconciles`, `fills_match_trades`, `no_short`, `open_positions`, `rules_unchanged` and `isolated` pass in every run of this study (8 configurations plus C0, C1 and the lifecycle run). |

## 4. Historical stock coverage

**What the cache holds:**

- 1,503-symbol universe (four indexes; today's members, so survivorship-biased).
- 1,500 symbols have daily bars.
- 127 sessions.

**How much of the eligible set the backtest sees** (eligible = gap ≥ 1.5%, open ≥ USD 3, the
strategy's own D3 and price rules):

| Scope | Symbol-days | Cached 5m bars |
|---|---:|---:|
| Eligible gappers | 18,543 (~146 per day) | – |
| Top 20 by gap (the backtest default, `backtesting/config.py:22`) | 2,498 (13.5%) | 2,491 (99.7%) |
| Ranks 21–100 (live prefilter `top_n` = 100, `market/universe.py:55`, `morning_prefilter.py:295`) | 7,360 | 3,116 (42%) |
| Ranks above 100 | 8,685 | 2,081 (24%) |

**Conclusion:** the top-20 restriction evaluates only about 1 in 7 eligible gappers, and the live bot
would consider up to 100. Representativeness is therefore **materially limited**. Broader coverage
can only be evaluated **partially**, because 58% of the rank 21–100 symbol-days were never
downloaded. Downloads are excluded here; missing data was reported, not filled.

## 5. Signal-rejection funnel (C0 = baseline, top 20)

Counts are unique symbols / symbol-days; each symbol-day counts once at the furthest stage it
reached. Repeated evaluations: 131,982 symbol-evaluations (every 5-minute pass) over 2,415 evaluated
symbol-days, about 55 passes per symbol-day, of which 612 evaluations passed.

| Stage | Unique symbols | Symbol-days | Signals (passing evaluations) | Rejection reason (evaluation counts) |
|---|---:|---:|---:|---|
| Universe | 1,503 | 190,881 | – | – |
| Historical data available (daily) | 1,500 | – | – | 3 symbols without daily bars (`BF B`, `BRK B`, `MOG A`) |
| Scanner eligible (top-20 gap shortlist) | 899 | 2,498 | – | not in the daily top 20 by gap: 16,045 eligible symbol-days |
| Intraday data available | 895 | 2,493 | – | 5 shortlist symbol-days without 5m bars; data rejections 209 |
| Safety eligible (min price / prior close) | 883 | 2,409 | – | `min_prior_close` 67 |
| Technical (setup) conditions satisfied | 381 | 669 | – | `prior_close_above_sma` 65,543 · `above_prior_day_high` 24,480 · `above_premarket_high` 21,030 · `min_rvol` 652 · `min_gap_pct` 66 |
| Qualified signals (trigger + stop) | 205 | 263 | 612 | `new_high_of_day` 19,323 |
| Capital / risk approved | 92 | 111 | – | **capital: mapped investment limited by available capital 487** · daily-loss halt 5 |
| Simulated fills | 89 | 108 | – | 3 entries expired unfilled |
| Completed simulated trades | 89 | 108 | – | – |

**What limits trading:**

1. The shortlist (86.5% of eligible gappers are never evaluated).
2. The SMA200 trend filter.
3. Mapped-sizing capital refusals: 487 evaluations, while only 111 entries were approved.

## 6. Existing experiments (registered before execution)

The registered experiments (`experiments_registered.json`) were not changed retrospectively:

| ID | Registered change | Result |
|---|---|---|
| E1 | 0.5% → 1.0% stop | Completed with **0 trades** in both runs. Mapped USD 5,000 at a 1% stop exceeds the 1% risk cap: 1,273 refusals. The hypothesis is untestable under mapped sizing. |
| E2 | risk-adjusted sizing | Completed, 1× and 2× |
| E3 | + `breakout_volume` 1.5 | Completed, 1× and 2× |
| E4 | E2 + 1.0% stop | Completed, 1× and 2×. Registered before running, as E1's corrected form; one change relative to E2. |

## 7. Broader coverage comparison (C1)

**Setup:** the unchanged strategy with `max_watchlist` 100 instead of 20. That is an existing
backtest setting, matching the live prefilter's `top_n`. Same capital, same single concurrent
position (no extra exposure), same safety rules.

| | C0 top 20 (baseline) | C1 top 100 | Attribution |
|---|---:|---:|---|
| Scanner symbols / symbol-days | 899 / 2,498 | 1,324 / 9,864 | broader coverage |
| With intraday data | 895 / 2,493 | 932 / 5,609 (57%) | **51,223 requested symbol-days not cached** (including RVOL look-back), reported as data failures |
| Qualified signals (symbols / symbol-days) | 205 / 263 | 284 / 419 | +59% signals from broader coverage |
| Capital refusals | 487 | 1,332 | **capital accounting:** more signals, same single USD 5,000 slot |
| Completed trades | 108 | **50** | fewer trades, despite more signals |
| Net P&L (USD) | −284.36 | −487.21 | |
| Expectancy [95% CI] | −2.63 [−9.76, 5.31] | −9.74 [−18.36, 0.24] | statistical uncertainty: the CIs overlap |
| R-expectancy [95% CI] | −0.074 [−0.28, 0.15] | −0.295 [−0.55, 0.00] | |
| Forward return 60 min after the fill | −0.005% [−0.37, 0.37] | **−0.371% [−0.69, −0.03]** | **entry behaviour:** broader signals drift *down* |
| Max drawdown (USD) | 473.54 | 592.88 | |

**What the comparison shows:**

- Broader coverage produces more qualified signals, but **not better ones**: the post-entry drift is
  significantly negative.
- The trade count falls because of capital accounting (mapped sizing), not because of entry rules.
- Broader coverage does not rescue the hypothesis.

## 8. Baseline vs experiments (127 sessions)

| Metric | Baseline (B0 = C0) | E1 stop 1.0% | E2 risk-adj. sizing | E3 breakout volume | E4 E2 + stop 1.0% | C1 top 100 | Interpretation |
|---|---:|---:|---:|---:|---:|---:|---|
| Unique symbols evaluated | 887 | – | – | – | – | 1,319 | coverage |
| Qualified signal-days | 263 | 328 | 222 | 96 | 205 | 419 | |
| Capital refusals | 487 | 1,273 (risk cap) | 0 | 125 | 0 | 1,332 | capital accounting |
| Trades (per session) | 108 (0.85) | **0** | 180 (1.42) | 15 (0.12) | 160 (1.26) | 50 (0.39) | |
| Win rate | 22.2% | – | 23.9% | 20.0% | 31.2% | 24.0% | |
| Avg win / loss (USD) | 54.89 / −19.07 | – | 51.46 / −20.48 | 50.48 / −31.36 | 36.12 / −27.72 | 36.61 / −24.38 | |
| Gross P&L | +293.72 | – | +351.74 | −148.84 | −540.07 | −233.37 | No gross edge anywhere |
| Commission / spread+slippage | 218.95 / 359.13 | – | 368.34 / 575.88 | 30.00 / 46.01 | 326.87 / 376.27 | 100.00 / 153.84 | |
| Net P&L | −284.36 | – | −592.48 | −224.85 | −1,243.21 | −487.21 | |
| Profit factor | 0.82 | – | 0.79 | 0.40 | 0.59 | 0.47 | |
| Expectancy USD [95% CI] | −2.63 [−9.76, 5.31] | – | −3.29 [−9.01, 2.46] | −14.99 [−32.05, 6.85] | **−7.77 [−13.72, −1.66]** | −9.74 [−18.36, 0.24] | |
| R-expectancy [95% CI] | −0.074 [−0.28, 0.15] | – | −0.091 [−0.26, 0.08] | −0.42 [−0.93, 0.23] | **−0.17 [−0.31, −0.03]** | −0.30 [−0.55, 0.00] | |
| Max drawdown | 473.54 | – | 733.86 | 293.40 | 1,334.97 | 592.88 | |
| Exits: initial stop / target close / reversal | 81 / 8 / 8 | – | 135 / 13 / 12 | 12 / 1 / 1 | 103 / 7 / 16 | 38 / 2 / 5 | Stop-outs dominate everywhere |
| MFE / MAE (R) | 1.26 / 1.00 | – | 1.23 / 1.02 | 0.93 / 1.06 | 0.94 / 0.81 | 0.95 / 0.99 | |
| Days ≥ +100 / ≤ −50 | 6 / 11 | 0 / 0 | 9 / 25 | 1 / 1 | 5 / 23 | 2 / 4 | |
| **2× spread+slippage: net (expectancy)** | −436.70 (−15.06, 29 trades) | 0 trades | **−1,272.51 (−6.99 [−12.12, −1.53])** | +12.82 (+0.27, 48 trades) ¹ | **−1,570.45 (−9.63 [−14.92, −4.05])** | re-cost −741.05 (−14.82 [−23.36, −4.83]) | Costs |
| Reconciliation (ledger / fills / equity, 6 engine checks) | PASS | PASS | PASS | PASS | PASS | PASS | |

¹ E3's 2× result is equity-path noise under mapped sizing (15 trades at 1× vs 48 at 2×), not
robustness.

Monthly net for every run is in `all_analysis.json` / `coverage_analysis.json`. Baseline:

| Month | Net USD |
|---|---:|
| Jun | +74 |
| Jul | −207 |
| Aug | +194 |
| Sep | −262 |
| Oct | +30 |
| Nov | −78 |
| Dec | −35 |

## 9. Transaction-cost and statistical assessment

**Costs:** USD 5.35/trade = **0.15R**, against a gross edge of **0.077R**.

| Costs | Expectancy | 95% CI |
|---|---:|---|
| 0× (re-cost) | +2.72 | [−4.35, 10.63] |
| 2× (re-cost) | −7.99 | [−15.23, −0.02] |
| 2× (full simulation) | – | R CI [−0.79, −0.00] |

There is no edge before costs, and costs make the result negative.

**Where differences come from:**

| Source | Effect |
|---|---|
| Capital accounting | Mapped sizing: trade count and selection depend on the equity path (108 / 29 / 50 trades) |
| Entry behaviour | No drift; negative drift in C1 |
| Exit behaviour | Not the loss source; a wider stop made results worse |
| Costs | Turn a ≈0 gross edge negative |
| Statistical uncertainty | Most CIs are ±USD 6–17 per trade |

**Multiple testing:** 4 hypotheses + 1 coverage comparison + 4 cost-sensitivity runs. No improvement
survives even an unadjusted test; none would survive Bonferroni.

## 10. Offline operational validation

**End-to-end run:** the existing `runner.run_one` pipeline, 5 sessions (2026-08-24 → 08-28),
`publish=True`. It took 6 trades. All six engine checks passed, all 15 artifacts were written
including `report.html`, and the process exited cleanly
(`trend_join_dynamic_study/lifecycle/`).

| Lifecycle step | Existing tests (all pass) |
|---|---|
| 1. Configuration loading | `test_strategy_engine`, `test_risk_policy`, `test_multi_index_universe` (60) |
| 2. Historical data availability | `test_backtest_data` (21) |
| 3. Simulated account initialisation | `test_account` (45) |
| 4. Strategy evaluation | `test_strategy`, `test_tjl_golden` (38) |
| 5. Simulated orders and fills | `test_backtest_engine`, `test_backtest_parity` (39) |
| 6. Position management | `test_dynamic_exit`, `test_optimized` (58) |
| 7. Session controls | `test_session_guards`, `test_daily_target`, `test_target_closeout`, `test_market_calendar` (115) |
| 8. Restart and recovery | `test_runstate`, `test_runtime`, `test_cycle` (88) |
| 9. End-of-session reconciliation | `test_audit_fixes`, `test_backtest_safety` (35), plus per-run engine checks |
| 10. Report generation and shutdown | `test_backtest_reporting`, `test_telemetry`, `test_dashboard` (55), plus the end-to-end run |

**Research-only isolation:**

- Every experiment copy sets `research_only: true`.
- Live start paths refuse research-only strategies (tests in `test_paperbot_v2.py` `ResearchOnlyTest`).
- `rules.json` is unchanged (the `rules_unchanged` check passes in every run).

**Observation (pre-existing, not changed):** `backtesting/results/.backtest.lock` is an empty file
dated 2026-11-19, left by an earlier CLI session. `run_one` does not use it.

## 11. Regression tests

```
py -3 -m pytest -q tests             -> 807 passed
py -3 -m unittest discover -s tests  -> Ran 807 tests, OK
```

806 + `LedgerDuplicateTest`. No test was weakened or removed.

## 12. Files modified and justification

**Tracked changes since the last commit:**

| File | Change | Justification |
|---|---|---|
| `src/paperbot/backtesting/engine.py` | +9 / −2 (`_close_trade`, `_result`) | Confirmed, reproduced ledger defect; bookkeeping only |
| `tests/test_paperbot_v2.py` | +19 (`LedgerDuplicateTest`) | Regression test for that defect |

**New and untracked:**

- `docs/TREND_JOIN_DYNAMIC_ENHANCEMENT_REPORT.md`
- this report
- the `backtesting/results/trend_join_dynamic_study/` artifacts (git-ignored results)

**Not modified:** `config/rules.json`, broker and execution code, every other strategy. There are
zero architecture changes.

## 13. Acceptance criteria

| Requirement | Status | Evidence |
|---|---|---|
| Original baseline | **PASS** | §2; reproduced twice, `rules.json` unchanged |
| Known ledger defect | **PASS** | §3; fixed + `LedgerDuplicateTest` |
| Trade / fill / equity reconciliation | **PASS** | all runs |
| Capital accounting | **PASS** | §3 |
| Risk accounting | **PASS** | §3; planned vs realised separated |
| Transaction-cost accounting | **PASS** | §3, §9 |
| Configuration validation | **PASS** | loader validation; inheritance identity test |
| Existing three experiments | **PASS** (completed) | §6; E1 completed with 0 trades, an unreachable configuration, documented |
| Stock coverage and rejection funnel | **PASS** | §4, §5 |
| Broader coverage comparison | **PASS** (completed, partial data) | §7; 57% data availability documented |
| Safety conditions | **PASS** | unchanged in every variant |
| Complete regression suite | **PASS** | §11 |
| Offline lifecycle | **PASS** | §10 |
| Research-only isolation | **PASS** | §10 |
| Final documentation | **PASS** | this report + the enhancement report |
| Unrelated architecture changes | **PASS (zero)** | §12 |

## 14. Final research conclusion

**REJECTED.**

- Across the baseline, four experiments, broader coverage and cost sensitivity, the Trend Join
  Dynamic entry shows no positive post-entry drift.
- Its best gross edge is below its transaction costs.
- No variant has a confidence interval above zero, and several are significantly negative.

The software works as documented; the strategy hypothesis is not supported.

## 15. Unresolved limitations

- **No independent data.** 2026-06-10 → 12-09 has been fully used in research, and the cache has only
  2–25% shortlist coverage before June. Independent validation is **unavailable**.
- **Partial broader coverage.** 43% of top-100 symbol-days are missing, and filling them needs
  downloads (excluded here).
- **Selection.** Today's index members; gap-ranked shortlists.
- **Model.** Modelled spread, 5-minute bars, the stop assumed to fill first in ambiguous bars,
  109 missing RVOL look-back days (baseline).
- **Path dependence.** Under mapped sizing, single-run results are noisy.
- **E1 is untestable as registered.** The wider-stop hypothesis was tested only through E4.
