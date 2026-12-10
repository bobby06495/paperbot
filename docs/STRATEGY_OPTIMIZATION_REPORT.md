# Strategy Optimization Report: `trend_join_optimized`

Date: 2026-11-20 · Branch: `enhancements` (uncommitted working tree on top of `33fb806`)
Dataset: IBKR cache, 2026-08-14 .. 2026-11-13 (65 sessions), 5-minute bars, the same symbol list for every run
(`--symbols-from trend_join_long/20261116T124320Z-693fb6/run_metadata.json`). Runs were replayed
offline from the cache. Every run reported `CACHE_MISSES {"daily": [], "intraday": {}}`, and no Yahoo or other
provider was used.
Account model: a real $5,000 account (`--capital 5000`, `capital_usd` 5000, no leverage), $50 daily loss limit,
$100 daily target.

> **Bottom line.** None of the candidates shows reliable positive expectancy. Every one of them
> has a 95% confidence interval that includes zero. Every one loses money once costs are doubled (2×). None is
> positive in out-of-sample across the board. The two root-cause defects are fixed and tested. The new strategy
> trades instead of rejecting 90% of its signals, but its edge cannot be told apart from noise. **Recommendation:
> keep `trend_join_long` as the benchmark and do not promote `trend_join_optimized`.** Nothing here suggests
> that $100/day is achievable. The best full-period variant averaged +$4.49/day with a daily standard deviation of $49.56.

---

## 1. Root causes corrected

| # | Defect | Evidence | Fix | Status |
|---|---|---|---|---|
| R1 | **Exact-mapping sizing rejection.** `trend_join_dynamic` sized each trade to exactly `investment_by_trade_target_usd[100] = $5,000` and rejected the trade when that amount was not available. After the first loss (equity < $5,000), or while a position was open, every later signal was rejected. | Scenario B: 356 of 397 passing signals were skipped as `mapped investment limited by available capital / buying power`, leaving 39 entries in 65 days. | New `risk.position_sizing` (`mode: "risk_adjusted"`). The quantity is the minimum of risk-based qty, target notional, exposure headroom (`net_liq × max_portfolio_exposure_pct − deployed`), the order caps and buying power. Partial allocation is allowed, with a `minimum_position_value_usd` floor; leverage is refused at config load. `mapped` mode is still available and unchanged. | Implemented and tested (`test_optimized.py` sizing tests; the simulator test shows a second trade after a loss is taken, where dynamic rejects it). The C conversion rate rose from 39/397 to 98/133. |
| R2 | **Daily target pre-empted the per-trade target.** When unrealized daily P&L reached $100, the guard latched `target_hit` and flattened, so the per-trade take profit almost never fired (B: 0 take-profit exits). | B/C exit mix: "daily target close" fired before "take profit". | New `risk.daily_target_action`: `"flatten"` (the previous behaviour and the default, so existing strategies are unchanged) or `"halt_new_entries"` (cancel working entries only, so open positions keep their stops and exits). Applied in the live runner (`core/engine.update_guard`), the scheduled runner and the backtester through the shared `risk.halt_roles()`. | Implemented and tested. In D and H the daily-target close disappears and take-profit exits rise to 15 and 4 respectively. |
| R3 | Per-trade target expressed in dollars only. | A $100 target on a $25 risk is 4R, and on a $5 risk it is 20R. | `risk.trade_target_r` with the `take_profit_r` exit (target = R × qty × (entry − initial stop), net of modelled costs), plus `risk.min_net_reward_risk`, which rejects entries whose net reward/risk after commission is below the threshold. | Implemented and tested. |

Out of scope and unchanged: protective-stop/OCA logic, reconciliation, the $50 loss limit, the $5k capital cap, and the other strategies.

## 2. Files modified (uncommitted)

| File | Change |
|---|---|
| `src/paperbot/core/risk.py` | `PositionSizing` dataclass and parser; `daily_target_action` (+ `DAILY_TARGET_ACTIONS`); `trade_target_r`, `min_net_reward_risk`; `halt_roles()`; cross-field validation (min R/R needs target R; target R needs costs; mapped mode needs a trade target; leverage and exposure > 100% refused). Earlier dynamic work: `CostModel`, `round_trip_commission(costs=)`, mapped investment. |
| `src/paperbot/core/sizing.py` | `_size_risk_adjusted` (names the binding cap in every rejection); `reward_risk_problem`; `size_entry(..., deployed=)`. |
| `src/paperbot/blocks/entry.py` | Factor helpers plus blocks `above_vwap`, `relative_strength`, `breakout_volume`, `min_dollar_volume`, `max_spread_bps` (no quote → fail closed), `benchmark_above_sma`, `quality_score` (independent weighted factors; a `null` weight turns a factor off; the reason lists each factor). |
| `src/paperbot/blocks/stop.py` | `atr_intraday` (intraday ATR × multiple). |
| `src/paperbot/blocks/manage.py` | `breakeven_net` accepts `activate_at_r` *or* `activate_at_net_usd` (exactly one); new `trail_atr`. |
| `src/paperbot/blocks/exit.py` | `take_profit_r` (net-of-cost R target with exit floor). |
| `src/paperbot/core/orders.py` | `_trail_atr` in `raise_stops` (stops only move up); R-based breakeven activation. |
| `src/paperbot/strategies/rule_strategy.py` | Passes `deployed` exposure to sizing; target-close only when `daily_target_action == "flatten"`. |
| `src/paperbot/core/engine.py`, `core/scheduled_pass.py` | `cancel_working(roles=)` + `halt_roles`; the stay-connected flatten honours `daily_target_action`. |
| `src/paperbot/backtesting/engine.py` | Uses `halt_roles`; new skip categories (risk-adjusted size, net reward/risk). |
| `config/rules.json` | **Insertion only:** new `trend_join_optimized` strategy. Existing strategies are byte-for-byte unchanged apart from the earlier `trend_join_dynamic` insertion. |
| `tests/test_optimized.py` (new, 27 tests) | Config validation, sizing, entry factors, exit state, `halt_roles`, simulator. |
| `tests/test_risk_policy.py`, `test_multi_index_universe.py`, `test_strategy_engine.py` | Added the new strategy to the approved-limits table, scenarios and the exit-name list. No existing assertion was weakened; the `FIVE_K` table gained the new explicit default `daily_target_action: "flatten"`. |
| `backtesting/experiments/EXP-trend_join_optimized-*.json` (19) | Scenarios C–G, the research variants and the spread-relaxed stress variants. None is applied to `rules.json`. |

## 3. Final `trend_join_optimized` configuration (rules.json)

```jsonc
"time_filter": {"earliest_entry_et": "09:45", "latest_entry_et": "15:15", "force_close_et": "15:51"},
"entry": [ min_prior_close 3, D2 prior_close_above_sma 200, min_price 3, D3 min_gap_pct 1.5,
           D1 above_prior_day_high, I1 above_premarket_high, I2 new_high_of_day, I3 min_rvol 1.5/14d,
           L1 min_dollar_volume 20M/20d, L2 max_spread_bps 10,
           Q1 quality_score {minimum_score 55, w_relative_volume 25 (rvol_min 2.0), w_vwap_alignment 20,
                             w_relative_strength null, w_breakout_confirmation 20 (ratio 1.5),
                             w_liquidity 15 (20M)} ],
"stop":   {"type": "atr_intraday", "multiple": 1.5, "period": 6},
"manage": [{"type": "breakeven_net", "activate_at_r": 1.0, "min_net_profit_usd": 1.0},
           {"type": "trail_atr", "activation_r": 1.5, "atr_multiple": 1.0, "atr_period": 6}],
"exit":   [{"type": "take_profit_r"}, {"type": "force_close"}],
"risk": { "capital_usd": 5000, "daily_profit_target_usd": 100, "daily_target_action": "flatten",
          "max_daily_loss": 50, "max_drawdown_usd": 500,
          "position_sizing": {"mode": "risk_adjusted", "target_notional_usd": 5000,
                              "max_portfolio_exposure_pct": 95, "minimum_position_value_usd": 250,
                              "allow_partial_allocation": true, "allow_leverage": false},
          "trade_target_r": 2.0, "min_net_reward_risk": 1.8, "max_risk_per_trade_pct": 0.5,
          "costs": {"commission_per_share": 0.005, "commission_min_usd": 1.0,
                    "commission_max_pct_of_value": 1.0, "fees_per_share": 0, "exit_slippage_bps": 4},
          "max_position_size_pct_of_portfolio": 95, "max_concurrent_positions": 1, "max_open_orders": 1,
          "max_order_value": 4750, "max_quantity_per_order": 2000, "max_orders_per_day": 8,
          "max_commission_pct_of_risk": 10 }
```

`max_concurrent_positions` is 1 because the existing envelope test (`positions × max_order_value ≤ capital`)
would fail with 2 × 4750. The test was kept and the configuration made to satisfy it.

## 4. Tests

- `python -m pytest -q` → **730 passed** (6 warnings, no failures). The baseline before this work was 703. The 27 new tests are in `test_optimized.py`.
- `.venv python -m unittest discover -s tests` → **Ran 730 tests, OK**.
- No existing test was deleted, skipped or loosened.

## 5. Backtest comparison (A–H, identical data, $5k real account, 1× costs)

Scenario definitions:
- A: `trend_join_long` benchmark.
- B: `trend_join_dynamic` (mapped sizing).
- C: B with risk-adjusted sizing.
- D: C with a 2R target, breakeven at 1R and `halt_new_entries`.
- E: C with liquidity filters (20M dollar volume, ≤10 bps spread).
- F: C with the quality score (min 55).
- G: C with volatility exits (ATR 1.5× stop, breakeven 1R, ATR trail from 1.5R).
- H: the full `trend_join_optimized` (all of the above, 0.5% risk).

| | Trades | Win % | Avg W / L | Exp/trade | 95% CI (mean) | PF | Net $ | Max DD $ | Comm $ | Slip $ | Days ≥ +$100 / ≤ −$50 | Daily mean ± sd |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **A** benchmark | 103 | 46.6 | 8.62 / −9.11 | −0.85 | [−3.05, +1.45] | 0.82 | **−87.73** | 173 | 217 | 38 | 0 / 0 | −1.35 ± 15.8 |
| **B** dynamic | 35 | 14.3 | 54.79 / −19.32 | −8.73 | [−18.74, +3.09] | 0.47 | **−305.50** | 382 | 70 | 113 | 2 / 4 | −4.70 ± 27.3 |
| **C** sizing fix | 85 | 25.9 | 61.01 / −19.43 | +1.39 | [−7.65, +11.44] | 1.10 | +118.19 | 395 | 172 | 269 | 6 / 8 | +1.82 ± 50.0 |
| **D** R targets | 88 | 28.4 | 49.53 / −19.33 | +0.24 | [−8.14, +8.79] | 1.02 | +20.87 | 441 | 180 | 284 | 6 / 8 | +0.32 ± 51.4 |
| **E** liquidity | 77 | 27.3 | 64.64 / −19.03 | +3.79 | [−5.99, +14.48] | 1.27 | +291.76 | 338 | 155 | 240 | 6 / 8 | +4.49 ± 49.6 |
| **F** quality | 73 | 30.1 | 51.24 / −18.86 | +2.27 | [−6.72, +11.47] | 1.17 | +165.72 | 326 | 149 | 225 | 5 / 6 | +2.55 ± 44.1 |
| **G** vol exits | 63 | 44.4 | 34.53 / −29.47 | −1.02 | [−10.64, +8.41] | 0.94 | −64.53 | 482 | 127 | 150 | 2 / 7 | −0.99 ± 38.2 |
| **H** optimized | 50 | 46.0 | 19.15 / −15.74 | +0.31 | [−5.09, +5.83] | 1.04 | +15.51 | 188 | 100 | 76 | 0 / 0 | +0.24 ± 17.0 |

Segments (60/20/20 split) and walk-forward fold expectancy:

| | IS / VAL / OOS exp (n) | 3 walk-forward folds | Sharpe-like |
|---|---|---|---|
| A | −1.45(69) / +1.91(16) / −1.00(18) | −2.36, +0.03, +0.44 | −1.32 |
| B | −11.16(27) / +46.84(2) / −16.30(6) | −9.21, −18.01, −0.51 | −2.70 |
| C | +4.23(55) / +3.63(13) / **−9.49(17)** | −1.83, +15.29, −9.74 | 0.65 |
| D | +5.50(55) / −1.13(13) / **−13.35(20)** | −1.00, +14.44, −12.15 | 0.18 |
| E | +5.11(52) / +6.36(12) / **−3.87(13)** | −0.76, +15.81, −5.38 | 1.49 |
| F | +1.49(46) / +7.99(12) / +0.09(15) | −1.04, +8.94, −1.82 | 0.98 |
| G | +1.33(39) / −14.71(12) / +5.00(12) | +8.12, −13.62, −0.04 | −0.35 |
| H | +3.98(30) / −4.40(11) / **−6.18(9)** | +6.82, −2.43, −3.78 | 0.25 |

Exit mix:
- C: initial stop 62, daily target close 9, min-net stop 5, reversal 4, take profit 3, force close 2.
- D: initial stop 61, take profit 15, min-net stop 10, force close 2.
- G: initial stop 31, min-net stop 19, force close 10, daily target 3.
- H: initial stop 25, min-net stop 13, force close 8, take profit 4.
- Gap-through-stop fills: A 3, B 11, C 15, D 17, E 15, F 14, G 7, H 5.

### Cost sensitivity

The same trades were re-costed at k × (commission + spread + slippage) with `recost.py` and a 2,000-sample bootstrap. Separately, full re-simulations were run with 2× (4 + 4 bps) and 3× (6 + 6 bps) execution settings.

| | Net 1× | Net 2× (re-cost) | Net 3× (re-cost) | Full sim 2× | Full sim 3×† |
|---|---|---|---|---|---|
| C | +118.18 | −322.34 | −762.86 | – | – |
| D | +20.85 | −444.09 | −909.03 | – | – |
| E | +291.76 | −103.42 | −498.60 | −42.43 (PF 0.97) | −350.53 (PF 0.76) |
| F | +165.74 | −207.57 | −580.88 | −0.75 (PF 1.00) | −370.95 (PF 0.70) |
| G | −64.56 | −341.64 | −618.72 | – | – |
| H | +15.50 | −160.02 | −335.54 | −121.63 (PF 0.75) | −99.19 (PF 0.79) |

† The engine's built-in 3× stress run produced **0 trades** for H. At 3× the simulated quoted spread is 12 bps, which exceeds the 10 bps `max_spread_bps` filter, so every entry was correctly refused. The 3× column therefore uses copies with the filter at 15 bps (`EXP-…-{H,E,F}-spread15`).

Pre-cost (gross) edge: C +$559, E +$687, F +$539, H +$191 over 65 days. Costs take 50–90% of it.

### Other execution scenarios

- **Reduced liquidity** (participation 0.10 → 0.02, H): 50 trades, +$16.71, 1 partial fill. This is immaterial at $5k notional.
- **Gaps:** gap-through-stop fills are recorded per trade (see above). The model fills at the bar open when it gaps past the stop.
- **Missed fills:** H had 1 expired entry in 51. In C–F, 7–10 entries per run were rejected because the $50 daily-loss halt latched between signal and order (the reason is recorded). This is the correct guard behaviour.

## 6. Signal-to-order conversion

| | Passing signals | Entries sent | Main skip reason |
|---|---|---|---|
| A | 211 | 106 (50%) | commission > 10% of R (62), below 1 share (43) |
| B | 397 | 39 (10%) | **mapped investment limited by capital (356)** |
| C | 133 | 98 (74%) | commission > % of R (4); the rest were daily-loss/target halts |
| D | 139 | 102 (73%) | commission (6); halts |
| E | 123 | 90 (73%) | commission (2); halts |
| F | 114 | 84 (74%) | commission (2); halts |
| G | 74 | 67 (91%) | commission (1) |
| H | 55 | 51 (93%) | below minimum position value (2), commission (2) |

Fix R1 removes the mapped-sizing bottleneck completely. The remaining gap between signals and entries
comes from the daily halts (loss/target), which are working as intended. In H the quality and liquidity filters
cut upstream candidates: Q1 rejected 61, L1 rejected 17 and the intraday ATR warm-up 69, according to the funnel of the run
truncated at 10-23.

## 7. Parameter research and candidates

The research was bounded: one parameter moved at a time from E, F or H, all on the same data, and no combined
grid. **Fourteen variants plus eight scenarios were tried on one 65-day sample**, so the best result
is an optimistic estimate (multiple-comparison bias).

| Variant (base) | n | Exp | CI | PF | Net | OOS exp (n) | Net @2× re-cost |
|---|---|---|---|---|---|---|---|
| E, liquidity 10M | 83 | +2.03 | [−6.3, +12.0] | 1.14 | +168.69 | −7.17(15) | – |
| E, liquidity 20M (E) | 77 | +3.79 | [−6.0, +14.5] | 1.27 | +291.76 | −3.87(13) | −103.42 |
| E, liquidity 50M | 62 | +3.53 | [−8.2, +15.9] | 1.24 | +219.01 | −4.40(11) | −93.80 |
| F, quality ≥ 40 | 79 | +0.11 | [−8.4, +9.0] | 1.01 | +9.04 | −5.53(18) | – |
| F, quality ≥ 55 (F) | 73 | +2.27 | [−6.7, +11.5] | 1.17 | +165.72 | +0.09(15) | −207.57 |
| F, quality ≥ 70 | **17** | +25.12 | [+0.53, +50.6] | 3.74 | +427.04 | −16.28(**1**) | +340.81 |
| H, target 1.5R | 50 | +0.38 | [−5.1, +6.2] | 1.04 | +19.10 | −5.64(9) | – |
| H, target 3R | 50 | +0.10 | [−5.4, +5.6] | 1.01 | +4.80 | −6.39(9) | – |
| H, ATR stop 1.0× | 63 | −2.21 | [−7.5, +3.2] | 0.77 | −139.19 | −5.95(11) | – |
| H, ATR stop 2.0× | 43 | +3.23 | [−3.1, +9.3] | 1.42 | +138.65 | −9.74(7) | +5.44 |
| H, risk 1.0% | 50 | +4.32 | [−6.5, +15.9] | 1.31 | +216.17 | −6.56(9) | −10.46 |
| H, entries before 11:00 | 27 | +6.66 | [−1.4, +14.8] | 2.05 | +179.94 | −4.18(4) | +97.07 |
| C, 08-14..10-23 only | 66 | +4.97 | [−5.5, +16.4] | 1.38 | +327.81 | +10.24(10) | – |
| C + relative strength vs SPY, same window | 66 | identical to above | | | | | |

Parameter stability findings:
- **Liquidity floor:** 10M → 20M → 50M gives +2.0 → +3.8 → +3.5 per trade. This is a broad plateau rather than a spike, and it was the most stable improvement. OOS is still negative at every level.
- **Quality threshold:** 40 → 55 → 70 gives +0.1 → +2.3 → +25.1. This is monotone but not stable. The ≥ 70 result rests on 17 trades: the top 3 make $342 of the $427, the OOS sample has 1 trade, and the recost bootstrap interval touches zero ([−0.33, +52.85]). **This is a hypothesis to test forward. It is not a candidate.**
- **R target:** 1.5R/2R/3R are all about 0 (+0.38/+0.31/+0.10). The take-profit level is not what drives results.
- **ATR stop multiple:** 1.0× fails (−2.21) and 2.0× looks better (+3.23), but 2.0× has a negative OOS and is flat at 2× costs.
- **Relative strength:** the R1 filter never rejected a candidate, which makes it **structurally redundant**. `new_high_of_day` with a ≥ 1.5% gap already implies the stock beat SPY since the open. The factor is left disabled (`w_relative_strength: null`).
- **Recommended parameter candidates for forward (paper) observation only:**
  - E-style liquidity floor of 20M, plus quality ≥ 55.
  - If anything is tested further: quality ≥ 70 and entries before 11:00, each as a separate pre-registered hypothesis with a fresh data window.

## 8. Profitability and drawdown assessment

- The benchmark A loses $87.73 (PF 0.82); it has a small pre-cost edge (+$167) that commissions remove.
- The defects in B made it worse than the benchmark (−$305.50). With the fixes in C, the same dynamic logic turns +$118.
- The best full-period scenario, E, made +$291.76, i.e. **+$4.49/day** with a **$49.56 daily standard deviation** and a $338 max drawdown (6.2%).
  - It had 6 days ≥ +$100 and 8 days ≤ −$50.
  - It turns negative at 2× costs (−$42 in full re-simulation, −$103 re-costed).
  - OOS expectancy is −$3.87 per trade.
- H (the configured strategy) has the lowest variance of the new scenarios: daily sd $17.0, max DD $188, no −$50 days. Its expectancy is +$0.31 per trade, which is indistinguishable from zero. It is negative in both VAL and OOS and negative at 2× costs (−$121.63).
- **$100/day:** no scenario comes close. E reached ≥ $100 on 6 of 65 days, and those days were offset by losses on others. There is no evidence that $100/day is achievable with $5k under these rules.

## 9. Out-of-sample limitations

- **Single, already-used period.** All 65 days were examined during the earlier dynamic-exit work. The "OOS" segment (the last 20%, about 13 days) is not untouched data. Walk-forward folds are re-splits of the same data, not independent tests.
- **Sample size.** 9–20 OOS trades per scenario; confidence intervals of ±$5–10 per trade cannot resolve edges of a few dollars.
- **Multiple comparisons.** 22 configurations were tried on one sample.
- **Survivorship bias.** The symbol list comes from current index membership plus a gap prefilter; delisted or removed symbols are absent.
- **Benchmark data gap.** The SPY 5-minute cache ends on 2026-10-23, so relative strength could only be evaluated on 08-14..10-23. It is disabled in the final configuration.
- **Regime.** One quarter (Aug–Nov 2026); no bear-market or high-volatility regime was tested.

## 10. Remaining execution risks and unresolved defects

| Item | Type | Detail |
|---|---|---|
| Constant simulated spread | Backtest limitation | The sim quotes close ± `half_spread_bps`, so `max_spread_bps` always passes at 1×–2× and always fails at 3×. Backtests cannot measure the spread filter's real effect; it needs live quote data. |
| Quote freshness | Unresolved / not implemented | `max_spread_bps` fails closed when there is no quote, but quote *age* is not tracked, so a stale quote can pass. |
| Intraday ATR warm-up | Design consequence | `atr_intraday` period 6 on 5-minute bars needs about 7 RTH bars, so in practice entries start around 10:05 (69 "intraday" skips in the funnel). |
| Gap-through-stop | Market risk | 5–17 per run, with fills modelled at the open. Losses can exceed 1R on these trades. |
| Daily-loss overshoot | Known behaviour | The $50 limit was exceeded on some days (e.g. −$57, −$69) because the stop fills after the halt latches. The guard works; the size of the overshoot depends on gap behaviour. |
| Paper vs real account capital model | Modelling | These runs use a real $5k account. In the paper account (capital capped from a larger net liq), mapped sizing behaves differently (see `DYNAMIC_EXIT_BACKTEST.md`). Risk-adjusted sizing behaves the same under both models. |
| Commission model | Approximation | IBKR Fixed (0.005/share, $1 minimum) is modelled; exchange/regulatory fees are set to 0. |
| Single position | Configuration | `max_concurrent_positions: 1` because of the envelope test. Running two positions would need either a smaller `max_order_value` or a policy change. |

## 11. Paper-trading readiness verdict

**Not ready for promotion. Keep `trend_join_long` as the benchmark.**

- **Implemented and tested:**
  - Risk-adjusted sizing (fix R1).
  - `daily_target_action` (fix R2).
  - R-based target and reward/risk filter.
  - Quality score and liquidity/spread filters.
  - ATR stop, R-based breakeven and ATR trail.
  - All of the above are configurable from rules.json; 730/730 tests pass.
- **Hypotheses that failed:**
  - Volatility-aware exits (G: −$64.53).
  - R-target level as a performance driver (1.5R–3R all about 0).
  - ATR 1.0× stop (−$139).
  - Relative strength vs SPY (redundant, never binding).
  - The full combination H (+$0.31 per trade, negative VAL/OOS, negative at 2× costs).
- **Need more data:**
  - Liquidity floor around 20M (the most stable result, OOS still negative).
  - Quality ≥ 70 (17 trades).
  - Entries before 11:00 (27 trades).
  - Spread-filter effect (needs real quotes).
- **Unresolved defects or limitations:** quote freshness is not tracked; the sim spread is constant; the period has been used before (no untouched OOS).

If the strategy is run at all, it should be **observation-only paper trading**: `trend_join_optimized` is a
research candidate in rules.json and is not activated by this change. Before considering promotion, at least
60–100 new trades from a fresh period should be compared against A, with pre-registered parameters
(liquidity 20M, quality 55), and with live spreads and quote ages recorded.

---

Reproduction: `PYTHONPATH=src python offline_ibkr.py experiment EXP-trend_join_optimized-<name> --start 2026-08-14 --end 2026-11-13 --capital 5000 --symbols-from backtesting/results/trend_join_long/20261116T124320Z-693fb6/run_metadata.json`.
The cache-only replay wrapper is a local research tool and is not part of the repo.

Run folders (`backtesting/results/`):
- A `trend_join_long/20261119T103657Z-ffc419`
- B `trend_join_dynamic/20261119T104032Z-373526`
- `trend_join_optimized/`:
  - C `20261119T150923Z-e008a9`
  - D `…151410Z-2697c3`
  - E `…151900Z-588d34`
  - F `…152346Z-dfd65f`
  - G `…152845Z-903302`
  - H `…153023Z-2e3c95`
  - H-x2 `…161220Z-37103d`
  - H-x3 `…162225Z-605e78`
  - E-x2 `…161559Z-5cc7ae`
  - E-x3 `…162553Z-f354ae`
  - F-x2 `…161912Z-61fecc`
  - F-x3 `…162907Z-198456`
  - research variants `…153508Z` through `…161002Z`
