# Dynamic exit model: implementation and backtest (2026-11-19)

**Verdict:** the dynamic exit model (`strategies.trend_join_dynamic`) does **not** show a
statistically supported improvement in net expectancy. The best case is the paper-parity
run: +$1.18 per trade, 95% CI [−$8.10, +$11.60]. It loses on the out-of-sample segment
(−$10.10 per trade, 17 trades) and turns clearly negative at 2× costs. It may be
paper-traded to check **execution mechanics** (take-profit floors, breakeven raises,
OCA behaviour). It should not be paper-traded on the expectation of profit.

## 1. What was built

| Area | Change |
|---|---|
| `config/rules.json` | New strategy `trend_join_dynamic`, with the same entry blocks, universe and times as `trend_join_long`. No other strategy changed. |
| `core/risk.py` | `CostModel` (rules.json `risk.costs`). `Limits` gains `trade_profit_target_usd`, `investment_by_trade_target_usd` and `costs`. Parsing refuses a target with no exact mapping (no interpolation), a mapping without a target, a target without costs, and non-positive values. `round_trip_commission` and `commission_drag` use the strategy's cost model, falling back to IBKR Fixed for strategies without one. |
| `core/sizing.py` | `_size_mapped`: buys whole shares of the mapped investment. It refuses the trade, naming the binding limit, when the mapped investment exceeds `capital_usd` or any cap would buy less: capital left after open positions and working BUYs, buying power, order value, risk per trade, position %, or share cap. It never resizes down or up. `net_profit_at` / `net_exit_price` give the net USD after the sell commission, fees and exit slippage, and the lowest tick price that nets a target. Both use the actual entry fills (IBKR avgCost). |
| `blocks/stop.py` | `pct_below_entry`: fixed-percentage protective stop. |
| `blocks/manage.py` + `core/orders.py` | `breakeven_net`: once the estimated net profit reaches `activate_at_net_usd`, the stop rises to the price that still nets `min_net_profit_usd`. The stop never moves down, `initial_stop` is kept, and the best close since entry is tracked in `st["peak"]`. |
| `blocks/exit.py` | `take_profit_net`: exits at the level that nets `trade_profit_target_usd`. `reversal_exit`: after activation, exits when the price gives back `giveback_pct` of the peak gain. Both set a price floor. |
| `core/orders.py` | `_close_position(floor=…)`: a take-profit or reversal SELL is never priced below its floor. Force close, daily-target close and carry-over close pass no floor and still fall back to a market order. |
| `backtesting/engine.py` | Simulated commission follows the strategy's `costs`. New exit labels ("take profit", "reversal exit", "min-net-profit stop", the last chosen by the stop price actually in force). Skip reasons for mapped-investment refusals. |
| Tests | New `tests/test_dynamic_exit.py` (31 tests). Registered `trend_join_dynamic` in `test_risk_policy.py` (approved limits + reference scenario). Updated the 3 tests that listed strategies or exit blocks. **703 passed** (pytest and the venv's unittest). |

### Configuration (`strategies.trend_join_dynamic`)
```json
"stop": {"type": "pct_below_entry", "pct": 0.5},
"manage": [{"type": "breakeven_net", "activate_at_net_usd": 40.0, "min_net_profit_usd": 1.0}],
"exit": [{"type": "take_profit_net"}, {"type": "reversal_exit", "giveback_pct": 50.0},
         {"type": "force_close"}],
"risk": {
  "capital_usd": 5000.0, "daily_profit_target_usd": 100.0, "max_daily_loss": 50.0,
  "trade_profit_target_usd": 100.0,
  "investment_by_trade_target_usd": {"100": 5000.0, "200": 10000.0, "300": 15000.0},
  "costs": {"commission_per_share": 0.005, "commission_min_usd": 1.0,
            "commission_max_pct_of_value": 1.0, "fees_per_share": 0.0, "exit_slippage_bps": 4.0},
  "max_risk_per_trade_pct": 1.0, "max_position_size_pct_of_portfolio": 100.0,
  "max_concurrent_positions": 1, "max_order_value": 5000.0, "max_quantity_per_order": 2000,
  "max_orders_per_day": 8, "max_open_orders": 1, "max_commission_pct_of_risk": 10.0,
  "max_drawdown_usd": 500.0
}
```
End-of-day liquidation stays `time_filter.force_close_et` (15:51 ET). Exits still go
through the existing OCA reduce-with-block group with the protective stop, so a stop
and an exit can never both fill.

**Risk-limit changes vs `trend_join_long` (forced by the $5,000 position):**
- Risk per trade rises from 0.5% to 1%. About $36 is at risk per trade (the 0.5% stop plus entry slippage), which stays within the $50 daily loss limit.
- Only one position at a time, because the mapping uses all of `capital_usd`.

## 2. Data and method
- **Data:** cached IBKR 5-minute and daily bars, replayed offline with no Gateway and no Yahoo fallback. **0 cache misses in every run.**
- **Universe and period:** the same 1,503 symbols and the same 65 trading days, 2026-08-14 to 2026-11-13, for every scenario.
- **Costs:** spread 2 bps and slippage 2 bps per side, with commissions from the strategy's `costs`.
- **Splits:** chronological 60/20/20 in-sample / validation / out-of-sample segments, plus 3 walk-forward folds.
- **Not untouched:** this period was already analysed in the earlier audit, so the out-of-sample segment isn't clean.
- **Survivorship bias:** symbols come from today's index member lists.

**Two account models.** A strategy that maps 100% of capital behaves differently in the two:
- *Real $5,000 account* (`--capital 5000`). After any net loss the cash drops below $5,000. The mapped $5,000 then no longer fits in whole shares and is refused, which happened on 62 of 65 days. The model rarely trades: 35 trades and 356 refusals.
- *Paper-parity* (`--capital 6000`, `capital_usd` still 5,000). This matches the large IBKR paper account, where `capital_view` keeps the full $5,000 allocation after losses. This is the fair test of the exit logic itself, and the comparison below uses it.

## 3. Results (paper-parity, identical data)

| Scenario | Trades | Win % | Avg win / loss | Net expectancy per trade (95% CI) | Profit factor | Net P&L | Max drawdown | Commission / spread+slippage | Out-of-sample expectancy (n) |
|---|---|---|---|---|---|---|---|---|---|
| Original `trend_join_long` | 105 | 45.7 | +8.69 / −9.34 | −1.10 [−3.25, +1.08] | 0.78 | −115.28 | $203 | $221 / $39 | −0.90 (18) |
| **Dynamic $100 / $5k** | 84 | 25.0 | +64.21 / −19.83 | **+1.18 [−8.10, +11.60]** | 1.08 | **+98.94** | $413 | $170 / $280 | **−10.10 (17)** |
| Dynamic, no breakeven / reversal | 82 | 20.7 | +87.41 / −21.87 | +0.78 [−9.57, +12.25] | 1.05 | +64.28 | $476 | $166 / $276 | −10.10 (17) |
| Dynamic, Tiered costs (assumption) | 83 | 26.5 | — | +2.25 [−7.30, +12.52] | 1.16 | +186.56 | $402 | $98 / — | −9.29 (17) |
| **$200 / $10k, $10k capital** (separate scenario, daily target $100) | 61 | 29.5 | +84.54 / −36.26 | −0.62 [−18.38, +19.59] | 0.98 | −22.76 | $513 | $137 / $411 | −40.71 (9) |

**Walk-forward expectancy by fold:**
- Original: −2.37, −0.86, +0.51.
- Dynamic $100: −2.03, **+15.29**, −10.32. One good fold carries the total.
- $200 / $10k: +1.98, +17.99, −29.94.

**Real $5,000 account runs:**
- Dynamic $100: 35 trades, −$305.50, profit factor 0.47.
- $200 / $10k: +$941.58 with daily target $100, +$1,133.87 with daily target $200. These stayed above their capital, so they kept trading; that's luck, not edge (see §2). The out-of-sample results were −$40.71 and −$42.40 per trade.

### Exit behaviour (dynamic $100, paper-parity, 84 trades)
| Exit | Count | Note |
|---|---|---|
| initial stop | 61 (73%) | **16 gapped through the stop** and filled worse than the stop price |
| daily-target close | 9 | the take-profit level was reached; the daily latch closed the trade first (see §4) |
| min-net-profit stop | 6 (7.1%) | breakeven activated; some still filled below the min-profit level after a gap |
| reversal exit | 4 | |
| take profit | 2 | only on days that already had a loss on the books |
| force close (15:51) | 2 | |

- **Take-profit level reached:** 11 of 84 trades (13%: 2 take-profit exits plus 9 daily-target closes).
- **Trades closed at a loss:** 75%. Zero loss is an objective, not something execution can guarantee.
- **Average hold:** 28.5 minutes (original: 284 minutes).
- **Signal-to-order conversion:** 97 of 132 passing signals were sent. The other 4 recorded skips were the fee filter; the rest of the gap is signals skipped because the one position slot was taken.
- **Partial entry fills:** 1, sold exactly.

### Daily P&L (dynamic $100, paper-parity)
- Mean +$1.52, standard deviation $51.92.
- **5 days ≥ +$100, 10 days ≤ −$50.** The original strategy had 0 and 0.
- The $50 daily loss limit was overrun on gap days. A halt stops new entries but can't undo a gap.

### Cost sensitivity: the same trades re-costed (commission and spread+slippage × k)
| | ×1 | ×2 | ×3 |
|---|---|---|---|
| Original | −115 (PF 0.78) | −375 (0.45) | −635 (0.27) |
| **Dynamic $100** | **+99 (1.08)** | **−351 (0.78)** | **−800 (0.60)** |
| $200 / $10k | −38 (0.98) | −586 (0.71) | −1,134 (0.54) |

Before costs the dynamic model made +$548, against $450 of costs. Spread and slippage
($280) now cost more than commission ($170), because a $5,000 position crosses the
spread on the whole notional. A full rerun at 2× / 3× mostly measures the fee filter:
it blocks nearly every trade (1 trade and 0 trades).

### Regime, time of day, liquidity, index (dynamic $100; in-sample slicing, hypotheses only)
- **Time of day:** entries before 11:00 made +$327 (59 trades). Entries from 11:00 to 14:00 lost −$229 (22 trades).
- **Index:** small caps lost −$232 (24 trades). Mid caps made +$277 (21 trades). S&P 500 made +$75 (34 trades).
- **Liquidity:** stocks under $20M average daily dollar volume lost −$177 (11 trades).
- **Regime:** above or below SPY's 20-day average, both near break-even.

These slices are small and come from a period already analysed, so they aren't evidence on their own.

## 4. Risk findings and limitations
1. **The daily target pre-empts the per-trade target.** Both are $100 and the daily latch triggers on open P&L, so the daily-target close flattens first. It sends one SELL, with no duplicate. A per-trade take-profit exit happens only on a day that already has a loss on the books. With a $200 target and a $100 daily target, the $200 target can never be reached.
2. **Mapping 100% of capital without resizing** stops a real $5,000 account from trading after any net loss. The paper account doesn't show this, because `capital_view` doesn't reduce the allocation after realized losses. Paper results will overstate how often a real $5,000 account could trade.
3. **Gaps:** 16 of 84 trades gapped through the stop. Losses can exceed the planned ~$36 and the $50 daily limit, and a raised breakeven stop can fill below breakeven.
4. **Take profit only fires on completed bars, never intrabar.** A spike within a bar that doesn't close at or above the level is missed (conservative). Once decided, the exit is a floored limit, repriced every 60 s.
5. **A partly filled entry** targets the full $100 on fewer shares, so its take-profit level is further away. That was 1 trade here.
6. **Tiered costs are an assumption** (min $0.35, $0.0035 per share, plus an assumed $0.0035 per share of pass-through fees). They haven't been checked against an IBKR statement.
7. **Sample:** 65 days and about 84 trades. The confidence intervals are about ±$10 per trade, so an edge of a few dollars can't be measured. The period isn't untouched, and the universe has survivorship bias.

## 5. Reproduce
- **Scenarios:** experiment files `backtesting/experiments/EXP-trend_join_dynamic-*.json`.
- **Runs:** `paperbot-backtest run --strategy trend_join_dynamic --start 2026-08-14 --end 2026-11-13 --capital 6000` (paper-parity), against the cached IBKR data.
- **Result folders** (`backtesting/results/`, ignored by git):
  - original `trend_join_long/20261119T111144Z-fbfef5`;
  - dynamic `trend_join_dynamic/20261119T111510Z-771dec`;
  - no breakeven `…112107Z-e2da0d`;
  - $200 / $10k `…112548Z-c2c720`;
  - Tiered `…142840Z-412cc0`;
  - real-account runs `…104032Z-373526`, `…104715Z-2a17e5`, `…105145Z-71c31e`;
  - cost reruns `…110444Z-ef760f`, `…110806Z-432731`.
