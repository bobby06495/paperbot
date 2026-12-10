# Paperbot v2 validation audit

Date: 2026-12-10. This audits the uncommitted v2 work on `enhancements` against the follow-up
validation requirements. Line numbers refer to the working tree on this date.

## 1. Configuration consistency audit

### Method

Three temporary copies of `config/rules.json` were made. In each, **only** the top-level
`portfolio` section was changed:

| Copy | capital / target / loss | Cost change |
|---|---|---|
| 1 | 5,000 / 100 / 50 (unchanged) | none |
| 2 | 10,000 / 200 / 100 (increase) | slippage 4 bps |
| 3 | 2,500 / 50 / 25 (decrease) | slippage 1 bp |

Each copy was then loaded with `load_portfolio_config()` and `profile.load()` for the three
research strategies.

### Result: the top-level portfolio does NOT propagate (defect)

| Portfolio change | `load_portfolio_config` | What each research strategy loads (capital, target, loss, max order, target notional, exposure %, exit slippage) |
|---|---|---|
| 5,000 / 100 / 50 | ok | 5000, 100, 50, 4750, 5000, 95, 4 bps |
| **10,000 / 200 / 100**, slippage 4 | ok | **5000, 100, 50, 4750, 5000, 95, 4 bps** (unchanged) |
| **2,500 / 50 / 25**, slippage 1 | **ConfigError**: `strategies.vwap_momentum.risk.capital_usd 5000 exceeds the shared portfolio.capital_usd 2500` | **5000, 100, 50, 4750, 5000, 95, 4 bps** (still loads) |

**Increasing** the allocation is silently ignored. The strategies keep USD 5,000, a USD 100 target,
a USD 50 loss limit and USD 4,750 orders.

**Decreasing** it fails closed, but only in the research portfolio validator. The strategy loader
(`core/profile.load`) never reads the `portfolio` section, so a strategy loaded on its own still uses
USD 5,000. The requirement "changing the capital or profit objective must not require Python code
changes" is met (it is a JSON edit). The requirement that **one** top-level edit drives every
research strategy is **not met**: the user has to edit four places.

### Duplicated settings and where they live

| Setting | Top-level (`config/rules.json`) | Per strategy (vwap / rsm / pullback) | Which one the engine uses |
|---|---|---|---|
| Capital | `portfolio.capital_usd` L5 | `risk.capital_usd` L663 / L799 / L928 | Per strategy (single-strategy sim); top-level only in `portfolio_sim` |
| Daily profit target | `portfolio.daily_profit_target_usd` L6 | `risk.daily_profit_target_usd` L664 / L800 / L929 | Same split |
| Daily loss | `portfolio.max_daily_loss_usd` L7 | `risk.max_daily_loss` L667 / L803 / L932 (a **different key name**) | Same split |
| Max exposure | `portfolio.max_position_pct` L13 | `risk.position_sizing.max_portfolio_exposure_pct` L671 / L807 / L936, plus `max_position_size_pct_of_portfolio` | Same split |
| Order value | none at top level | `risk.max_order_value` L691 / L827 / L956, `position_sizing.target_notional_usd` L670 / L806 / L935 | Per strategy only; neither scales with capital |
| Transaction costs | `portfolio.costs` L15–23 (half-spread 2 + slippage 2 bps, commission) | `risk.costs` (commission, `exit_slippage_bps` 4) L683 / L819 / L948 | Per-strategy sim: commission from `risk.costs`, fills from `backtesting/config/backtest.json` `execution`. `portfolio_sim` uses `portfolio.costs` |

### Conflicts and precedence problems

1. **No precedence rule.** The per-strategy sections always win inside the single-strategy
   simulation. The top-level section only governs `portfolio_sim`. The one cross-check that exists
   is `capital_usd ≤ portfolio.capital_usd` (`src/paperbot/core/portfolio.py:236-242`). It is only run
   by research tools (`src/paperbot/research/harness.py:386`) and never by `profile.load` or the
   live loader.
2. **Three cost sources.**
   - Simulated fills use `backtest.json` execution: half-spread 2 + slippage 2 bps.
   - The net-profit and liquidation estimates use `risk.costs.exit_slippage_bps` = 4.
   - `portfolio.costs` says 2 + 2.

   The totals agree today (4 bps) only by coincidence. Change one and they diverge silently.
3. **Hard-coded research values** (the "no hard-coded financial limits" requirement):

   | Location | Hard-coded value |
   |---|---|
   | `src/paperbot/research/harness.py:178` | `starting_capital` 5000 |
   | `src/paperbot/research/harness.py:180` | `half_spread_bps`/`slippage_bps` `2.0 * k` |
   | `src/paperbot/research/harness.py:364` | cost split `2.0 * k` |
   | `src/paperbot/research/harness.py:267`, `:294` | fallback 5000 |
   | `src/paperbot/research/analytics.py:167-168` | thresholds 100 and −50 |
   | `src/paperbot/research/portfolio_sim.py:136-137` | thresholds 100 and −50 |

   These match today's configuration but do not follow it.
4. **Key names differ:** `max_daily_loss_usd` at the top level, `max_daily_loss` per strategy.
5. **`max_concurrent_positions` 1 per strategy** vs `portfolio.max_open_positions` 2. These are
   consistent (two strategies × 1), but the relation is implicit.

### Recommended fix (not implemented: it changes strategy configuration, which needs approval)

`profile.load` would inherit any of capital, target, loss and costs that a research strategy leaves
out of its `risk` section from `portfolio`, and would fail if both are given with different values.
`harness.py` and `analytics.py` would read capital, thresholds and costs from
`load_portfolio_config`. `max_order_value` and `target_notional_usd` would be expressed as a
percentage of capital.

## 2. Shared-portfolio architecture audit

### What exists

| Layer | What it is | What it is not |
|---|---|---|
| `core/portfolio.PortfolioController` (`src/paperbot/core/portfolio.py:274-566`) | A deterministic shared-capital ledger with reservation, partial fills, exits, mark-to-market, the estimated liquidation cost and the daily latch | It is not connected to the backtest engine or the live bot. Nothing calls it except `portfolio_sim` and tests |
| `research/portfolio_sim.replay` (`src/paperbot/research/portfolio_sim.py:47`) | A **completed-trade replay**: trades each strategy already took in its own isolated simulation are merged in time order and passed through the controller | It is **not** a simultaneous multi-strategy backtest. The strategies never see the shared portfolio while they decide |

> **Do not read the shared-portfolio figures in the backtest report as an integrated simultaneous
> backtest.** They show what a shared USD 5,000 ledger would have allowed from trades that were
> generated independently.

### Limitations

| Topic | Limitation in the replay |
|---|---|
| Competing signals | Only signals that became trades in an isolated run compete. A signal a strategy skipped because its own single position was busy never reaches the replay, although in a shared setup it might have been the better use of capital. Ties in the same bar are ordered by strategy name (`portfolio_sim.py:44`), not by any ranking. |
| Capital reservation | Reservation and fill happen in the same bar (`portfolio_sim.py:94-100`). The engine's GTD limit-order lifetime (pending across bars) is not modelled, so reserved-but-unfilled capital is under-represented. |
| Rejected entries | A rejected or shrunk trade is removed or scaled. The strategy's **later** decisions are not re-simulated: in reality it would have been free (or not free) to take another signal, and its own daily guard would have seen a different P&L. |
| Partial fills | The controller supports them (`portfolio.py:462`; test L365). The replay always fills the approved quantity in full at the simulated entry price. A reduced quantity is a *partial allocation*, not a partial fill. The per-strategy engine does model volume-capped partial fills. |
| Subsequent decisions | Exits keep each trade's original exit time and price. After a shared-portfolio liquidation the original exit is dropped, but the strategy's own later entries that day remain candidates, and are then rejected by the latch. |
| Duplicate symbol exposure | `duplicate_symbol` is keyed by **(strategy, symbol)** (`portfolio.py:421-423`, check at L422). Two different strategies can hold the same symbol at once, doubling single-name exposure. Only the per-position cap (`max_position_pct`) limits each lot, not the combined exposure. **Defect.** |
| Portfolio-level daily halts | The controller's latch is portfolio-wide. Each isolated strategy simulation **also** had its own per-strategy guard (USD 100 / USD 50 each). The replay therefore inherits trades that were already shaped by per-strategy halts. |
| Session calendar | `start_session` uses `is_trading_day`, which defaults to weekday-only (`portfolio.py:285`). US market holidays are not excluded unless a calendar function is passed. The replay passes only days with data, so it is unaffected; a standalone controller is **partially compliant** with "reset at the next valid US trading session". |

### What a fully integrated simulation would need

One `Simulator` driving several profiles in one bar loop, with the `PortfolioController` deciding
every intent before `RiskGuard`. That was not built. The single-engine constraint means extending
`backtesting/engine.py` rather than writing a second engine.

## 3. Daily profit-and-stop validation: test evidence

All of these tests pass. File: `tests/test_paperbot_v2.py`.

| Requirement | Evidence (test, line) | What it shows |
|---|---|---|
| Cumulative net P&L across positions | `test_losses_reduce_capital_across_sessions` L375; `test_snapshot_has_every_accounting_field` L447 | Realized = price change − entry and exit commission (−42 on 40 shares); equity carries over to the next session (not reset to 5,000) |
| Estimated liquidation cost | `test_net_of_liquidation_basis_is_lower_than_equity_basis` L546 | The simulator's daily P&L with a `net_of_liquidation` basis equals the equity change minus `liquidation_cost()` (commission + spread + slippage) |
| Target latching | `test_daily_target_latch_cancels_liquidates_and_halts` L386 | +80 gross does not latch (below 100 net of costs); +120 gross latches once with the estimate stored; a second `check_daily` returns nothing |
| Pending entry cancellation | same, L386 | The pending BBB reservation is removed by `cancel_all_entries` |
| Simulated liquidation | same, L386; `test_target_latch_liquidates_at_the_next_open` L493 | Liquidation at the next bar's open less costs; the replay records `realized_day_after_liquidation` separately |
| No further entries | same, L386 | A new request is rejected with `daily_target_latched` |
| Halt persistence across restarts | `test_restart_keeps_latches_and_next_session_resets` L426; `test_replay_is_deterministic_restart_safe_and_never_overdraws` L481 | A controller rebuilt from its state file in the same session keeps its latch, positions and equity; a replay restarted mid-session gives the same equity path |
| Reset at the next session | L426 | Saturday does not reset; the next weekday does, and day-start equity is the carried equity. **US holidays are not checked** by default (section 2) |
| Daily loss handling | `test_daily_loss_halt_keeps_protective_exits_and_gap_loss_exceeds_limit` L416 | −60 latches the loss halt: entries are blocked and the position is **not** liquidated (protective exits keep working) |
| Gap and slippage | L416; L386 | A gap exit at 97 realizes −122 (well past −50); liquidation at a lower next open realizes less than the trigger estimate |
| halt_new_entries variant | `test_halt_new_entries_target_action_keeps_positions` L407 | Positions are kept and only entries are cancelled |

**Estimated vs realized.** The latch compares an **estimate**: the equity change at the last
5-minute close, minus the estimated liquidation cost (`portfolio.py:362`). The realized result comes
from the liquidation fills at the next bar's open, less spread, slippage and commission
(`portfolio.py:555`). The replay stores both (`latches[*].estimate` and
`realized_day_after_liquidation`). Section 5 of the backtest report shows them for the days that
latched.

## 4. Safety vs predictive factors

The four safety blocks are identical in every research strategy and come first. Their role is
`safety`, and ablation never removes them:

- `min_prior_close` 5;
- `min_price` 5;
- `min_dollar_volume` 20M;
- `max_spread_bps` 15.

The harness's ablation and single-factor jobs only add or remove `setup` and `trigger` blocks
(`src/paperbot/research/harness.py`, functions `only_factor` and `setup_and_trigger_types`).
