# Paperbot v2 architecture: multi-strategy research and simulation

Date: 2026-12-10. Branch: `enhancements`, uncommitted working tree. Nothing was committed, pushed,
merged or deployed. No broker connection was opened and no order was placed.

> **Scope.** Paperbot v2 is a research and simulation layer on top of the existing bot. The three
> new strategies are **research-only**: every live start path refuses them. The five existing
> strategies, the live bot and its protective-exit behaviour are unchanged.

## 1. Design decision: extend, don't rebuild

Paperbot already ran every strategy through **one** engine: `strategies/rule_strategy.py`
evaluates the `blocks/` that `config/rules.json` names. The backtester (`backtesting/engine.py`)
drives that same code against a simulated broker. A second execution engine would have duplicated
fill logic, risk checks and state handling, and the two would drift apart. So v2 does three things:

1. It adds new **blocks**, which are the strategy factors.
2. It adds a **shared portfolio layer**, which handles configuration, costs, capital and daily control.
3. It adds a **research harness**, which handles offline data, the experiment matrix and analytics.

Every component in the target diagram maps to existing or new code:

```text
US Equity Universe ............ market/universe.py, backtest symbol lists (4 indexes, 1,503 symbols)
        |
Market Data Provider .......... backtesting/data.py (IBKR, cache) + research/cache_provider.py (offline replay)
        |
Shared Indicator Engine ....... indicators/ (sma, ema, rsi, atr, vwap_bands, vwap_series, returns)
        |                        + market_data per-pass caches (daily, volume history, bars)
Market Scanner ................ backtesting/engine.Simulator.watchlist(): gap rank (live parity) or
        |                        relative-strength rank (universe.scanner, research-only)
Strategy Registry ............. rules.json "strategies" + blocks/registry.py (typed, validated blocks)
   |        |        |
  VWAP     RSM      Pullback .. blocks/momentum.py (independent factor blocks, each with a role)
   |        |        |
Candidate Evaluation .......... rule_strategy.evaluate() + funnel attribution (LAST_FAILURE, roles)
        |
Portfolio & Risk Controller ... core/risk.RiskGuard (per strategy, live parity)
        |                        + core/portfolio.PortfolioController (shared USD 5,000)
Simulated Execution Engine .... backtesting/engine.Simulator (one engine, unchanged fill model)
        |
Position & Exit Manager ....... core/orders.py + manage/exit blocks (unchanged)
        |
Daily P&L Controller .......... RiskGuard (per strategy; new daily_target_basis)
        |                        + PortfolioController.check_daily (shared, latched, persisted)
Trade Ledger / Analytics ...... run folders (trades/fills/orders/equity) + research/analytics.py
```

## 2. Component responsibilities

| Component | File(s) | Responsibility |
|---|---|---|
| Block registry | `blocks/registry.py` | Typed, validated blocks. **New:** optional `role` (`safety` / `setup` / `trigger`) on entry blocks, with a class default. The role never changes a decision; it only drives the signal funnel. |
| Data-failure type | `blocks/context.py` | **New** `DataFail(Fail)`: missing or short data still fails closed, but is counted as a *data* failure rather than a strategy rejection. |
| Research factor blocks | `blocks/momentum.py` (new) | Ten entry blocks and two stop blocks for the three research strategies (section 4). |
| Indicators | `indicators/trend.py`, `indicators/volume.py` | **New:** `ema`, `period_return_pct`, `excess_return_pct`, `vwap_series` (prefix-stable cumulative VWAP). |
| Evaluation attribution | `strategies/rule_strategy.py` | `LAST_FAILURE` records the failing block's type, role and data flag. The evaluate result and the safety log are unchanged; the golden test is byte-identical. |
| Research-only guard | `core/profile.py`, `core/selector.py`, `core/scheduled_pass.py`, `rule_strategy.load_profile` | `ensure_live_allowed()` refuses `research_only` strategies on every live start path. The menu marks them `[RESEARCH ONLY]`. |
| Portfolio configuration | `core/portfolio.py` (new) | Validates the top-level `research_only`, `portfolio`, `market` and `strategy_selection` sections with errors that name the key. Returns `None` for a legacy rules.json without them. |
| Transaction costs | `core/portfolio.TransactionCosts` | One cost model covering commission (min/max), half-spread and slippage, with a `multiplier` for stress tests. |
| Shared portfolio controller | `core/portfolio.PortfolioController` | Simulated capital accounting and the daily profit/loss controller for strategies that share the allocation (section 6). |
| Daily target basis | `core/risk.py` (`daily_target_basis`), `backtesting/engine.py` | `equity` (the default and live behaviour) or `net_of_liquidation`: the equity change less the **estimated** cost of closing open positions. |
| Scanner ranking | `market/universe.py` (`scanner`), `backtesting/engine.py` | `gap` (the live prefilter, default) or `relative_strength` (20-day excess return vs. SPY from prior daily closes). The latter is simulated only and requires `research_only`. |
| Signal funnel | `backtesting/engine.py` (`stage_funnel`), `runner.py` | Per symbol-day: universe → scanned → valid data → evaluated → eligible → candidate → qualified → risk-approved → filled → completed. Rejections are split into data / safety / strategy / risk / sizing. |
| Offline data | `research/cache_provider.py` (new) | Reads the IBKR cache read-only. It never connects or writes, and never substitutes Yahoo. Misses are recorded. |
| Analytics | `research/analytics.py` (new) | Expectancy, PF, drawdown, MFE/MAE, holding time, cost split, re-costing at 1×/2×/3×, 60/20/20 splits, folds, bootstrap CIs, SPY regimes. |
| Shared-capital replay | `research/portfolio_sim.py` (new) | Several strategies' simulated trades through one PortfolioController, including the daily target latch → next-bar liquidation, the loss halt and restart checks. |
| Skill adapters | `research/skill_adapters/` (new) | Deterministic ports of selected day-trader-skill methods (see `DAY_TRADER_SKILL_INTEGRATION.md`). |
| Experiment harness | `research/harness.py` (new) | A 75-job matrix (63 ran; the 12 execution-only stress jobs are defined but were not run in this session) in a process pool, plus `summary.json`. |

## 3. Files

**Added:** `src/paperbot/blocks/momentum.py`, `src/paperbot/core/portfolio.py`,
`src/paperbot/research/{__init__,cache_provider,analytics,portfolio_sim,harness}.py`,
`src/paperbot/research/skill_adapters/{__init__,timemachine,risk_check,scanner_setups,budget}.py`,
`src/paperbot/research/skill_adapters/NOTICE.md`, `tests/test_paperbot_v2.py`, and the three `docs/` reports.

**Modified (all backward compatible):**

| File | Change |
|---|---|
| `config/rules.json` | **Insertions only:** the top-level `research_only`, `portfolio`, `market` and `strategy_selection` sections, plus three strategies. The five existing strategy sections are unchanged; the diff has no removed lines. |
| `blocks/registry.py` | `role` parameter and validation (`ROLES`). |
| `blocks/context.py` | `DataFail`. The two context data errors raise it. |
| `blocks/entry.py` | Default roles (`safety` for price, liquidity and spread; `trigger` for new-high and breakout volume). `relative_strength` raises `DataFail` without benchmark bars. |
| `blocks/__init__.py` | Registers `momentum`. |
| `indicators/*` | New pure functions (above). |
| `core/risk.py` | `Limits.daily_target_basis` (default `"equity"`), `DAILY_TARGET_BASES`, validation. |
| `core/profile.py` | `research_only`, `enabled`, `hypothesis` keys; `ResearchOnlyError`; `ensure_live_allowed`; `require()` enforces it. A simulated `scanner` requires `research_only`. |
| `core/selector.py`, `core/scheduled_pass.py`, `strategies/rule_strategy.py` | Live start paths call `ensure_live_allowed`. `rule_strategy` also records `LAST_FAILURE`. |
| `market/universe.py` | Optional `scanner` key, validated. |
| `backtesting/engine.py` | Stage funnel, relative-strength scanner ranking, `liquidation_cost()` and `_daily_pnl()` for the net basis. |
| `backtesting/runner.py` | Writes `stage_funnel` to `metrics.json`. |
| `backtesting/data.py` | `MarketData` skips the cache writer for an `uncached` provider. |
| `tests/test_risk_policy.py`, `tests/test_multi_index_universe.py` | Approval tables and the strategy list gained the three research strategies and the explicit `daily_target_basis: "equity"` default, following the same procedure used when `trend_join_optimized` was added. No assertion was weakened or removed. |

**Preserved unchanged:** `trend_join_long`, `trend_join_dynamic`, `trend_join_optimized`,
`macro_swing_etf`, `equity_mean_reversion`; the live engine and order path (`core/engine.py`,
`core/orders.py`); the fill model; protective stops, OCA groups and reconciliation.

## 4. Implemented research strategies

Every strategy has the same four **safety** checks, listed first. These are tradability checks,
not predictive factors:

- `min_prior_close` ≥ 5;
- `min_price` ≥ 5;
- `min_dollar_volume` ≥ 20M (20-day);
- `max_spread_bps` ≤ 15.

Each strategy then has independent **setup** factors and one **trigger**. Exits are shared so that
the comparison isolates the entry logic: a 2R net take profit (`take_profit_r`), break-even at 1R
net, and a force close at 15:51. Sizing is the risk-adjusted model (0.5% risk, ≤ 95% exposure, no
leverage).

| Strategy | Hypothesis (rules.json `hypothesis`) | Setup factors | Trigger | Stop |
|---|---|---|---|---|
| `vwap_momentum` | Stocks that keep closing above a rising session VWAP, with above-normal participation, continue upward more often than they reverse, net of costs. | `vwap_persistence` (≥ 80% of the last 6 bars closed ≥ VWAP-at-that-bar), `vwap_slope` (≥ +10 bps over 6 bars), `min_rvol` ≥ 1.5, `max_vwap_extension` (≤ +1.5%, no chasing) | `close_above_prior_bar_high` | 1.5 × intraday ATR(6) |
| `relative_strength_momentum` | Stocks that have outperformed SPY over 20 sessions, persistently, keep outperforming intraday. | `relative_strength_daily` (20-day excess return ≥ 5 points, date-aligned with SPY), `relative_strength_persistence` (beat SPY on ≥ 6 of 10 days), `above_vwap`, `min_rvol` ≥ 1.2 | `close_above_prior_bar_high` | 1.5 × intraday ATR(6) |
| `momentum_pullback` | Within an intraday up-move, buying the recovery from a 25–60% retracement beats buying a new high. | `intraday_trend_structure` (run ≥ 2% from the open, price ≥ VWAP), `pullback_depth` (25–60% of the run, ≥ 2 bars after the high), `min_rvol` ≥ 1.2 | `pullback_recovery` (close > prior bar high, an up bar, **below** the high) | 0.25% under the pullback low |

**Look-ahead prevention.** Intraday factors use only today's *completed* bars: a bar counts once
its start plus the bar length is at or before the decision time (tested). Daily factors use bars
*before* today. Benchmark comparisons are aligned on common dates, so a missing day cannot shift the
window (tested). `vwap_series` is prefix-stable: the value after bar *i* never sees a later bar (tested).

**No redundant mandatory conditions.** Each setup factor measures a different property: location,
slope, participation, extension, multi-day relative return, persistence, run size and retracement.
The ablation jobs drop each factor in turn and also run each factor alone, so redundancy shows up
as "no change when removed".

## 5. Final configuration schema (rules.json, logical view)

```jsonc
{
  "default_strategy": "trend_join_long",          // unchanged
  "research_only": true,                          // portfolio mode = simulation only
  "portfolio": {
    "capital_usd": 5000, "daily_profit_target_usd": 100, "max_daily_loss_usd": 50,
    "allow_leverage": false,                      // anything else is a ConfigError
    "daily_target_action": "flatten_and_halt",    // | "halt_new_entries"
    "daily_loss_action": "halt_and_manage_exits",
    "daily_target_basis": "net_of_liquidation",   // | "equity"
    "max_open_positions": 2, "max_position_pct": 95, "max_strategy_allocation_pct": 95,
    "enforce_daily_risk_budget": true,
    "costs": {"commission_per_share": 0.005, "commission_min_usd": 1.0,
              "commission_max_pct_of_value": 1.0, "fees_per_share": 0.0,
              "half_spread_bps": 2.0, "slippage_bps": 2.0}
  },
  "market": {"region": "US", "asset_class": "equities", "direction": "long_only"},
  "strategy_selection": {
    "mode": "independent_comparison",             // | "shared_portfolio" (research_only strategies only)
    "enabled_strategies": ["vwap_momentum", "relative_strength_momentum", "momentum_pullback"],
    "benchmark_strategies": ["trend_join_long", "trend_join_dynamic", "trend_join_optimized"]
  },
  "strategies": {
    "<existing five>": { ... unchanged ... },
    "vwap_momentum": {
      "research_only": true, "enabled": true, "hypothesis": "...",
      "universe": {...}, "time_filter": {...},
      "entry": [ {"type": "min_price", "min_usd": 5.0}, ...,
                 {"type": "vwap_persistence", "role": "setup", "bars": 6, "min_fraction": 0.8}, ... ],
      "stop": {...}, "manage": [...], "exit": [...],
      "risk": { "capital_usd": 5000, "daily_profit_target_usd": 100, "max_daily_loss": 50,
                "daily_target_action": "flatten", "daily_target_basis": "net_of_liquidation", ... }
    },
    "relative_strength_momentum": {...}, "momentum_pullback": {...}
  }
}
```

**Validation:**

- Missing, mistyped, ≤ 0 or unknown keys fail with an error that names the key.
- `allow_leverage` must be false, and any percentage above 100 is refused.
- `market` must be US / equities / long_only.
- Enabled strategies must exist and must not be `enabled: false`.
- A strategy's `capital_usd` may not exceed the shared `portfolio.capital_usd`.
- `shared_portfolio` mode accepts research-only strategies only.

Changing the capital or the target is a rules.json edit; this is tested with 8,000 / 150 and no code change.

## 6. Capital accounting and the daily controller

`PortfolioController` (simulation only; `simulated=False` raises) tracks:

- starting capital, equity, cash, available cash (cash minus pending reservations), deployed capital;
- pending entries (reserved at the buy price plus spread, slippage and commission);
- realized P&L (total and today, net of entry and exit commissions);
- unrealized P&L;
- the **estimated** liquidation cost;
- the daily P&L estimate;
- the remaining daily risk budget: `max_daily_loss + min(0, today's estimate) − risk to stops of open and pending positions`.

**Allocation.** An entry is approved, reduced to fewer shares (partial allocation), or rejected
with a code: `insufficient_cash`, `max_open_positions`, `duplicate_symbol`, `strategy_allocation`,
`daily_risk_budget`, `daily_target_latched`, `daily_loss_halt` or `invalid_request`. Two strategies
cannot both commit the full USD 5,000: the second signal in the same bar is reduced to what is left.
This is tested.

**Losses.** Equity carries over between sessions; nothing resets it to USD 5,000. After a loss, the
next session starts from the lower equity and sizes smaller. This is tested.

**Partial fills.** A partial fill moves that part of the reservation into a position and charges
commission on it. Cancelling the remainder releases the rest of the reservation. This is tested.

**Daily profit target** (estimate ≥ the target; `flatten_and_halt`):

1. The event is latched, with its time and the estimate.
2. Pending entries are cancelled.
3. Every position is liquidated at the **next** bar's open, less spread, slippage and commission.
4. The realized result is recorded separately from the estimate.
5. No further entries are accepted that session.
6. The latch persists across restarts, because the state is a JSON file and a restart within the
   same session keeps it.
7. The latch resets only when a new valid trading session starts; a weekend leaves it in place.

All seven steps are tested. The replay records the estimate at the latch and the realized result
after liquidation, which can be lower.

**Daily loss limit.** Entries are halted and protective exits keep working; there is no
liquidation. A gap through the stop can lose more than USD 50. This is tested: the threshold is a
trigger, not a guaranteed price.

**Live parity.** The per-strategy `RiskGuard` still runs the single-strategy bot exactly as before.
`daily_target_basis` defaults to `equity`, which is the live behaviour. The research strategies use
`net_of_liquidation` in simulation.

## 7. How to run

```bash
# offline only: reads backtesting/data_cache/ibkr, never connects
PYTHONPATH=src py -3 -m paperbot.research.harness list
PYTHONPATH=src py -3 -m paperbot.research.harness run --jobs 6     # resumable; ok jobs are skipped
PYTHONPATH=src py -3 -m paperbot.research.harness analyse          # -> backtesting/results/research_v2/summary.json
PYTHONPATH=src py -3 -m pytest -q tests
```

## 8. Known architectural limitations

The full list, with file and line references, is in `PAPERBOT_V2_VALIDATION_AUDIT.md`: the top-level `portfolio` section does not propagate to the strategies, duplicate symbol exposure is possible across strategies, the session calendar is weekday-only, and some research values are hard-coded.


- **Per-strategy simulation, then a shared replay.** Each strategy is simulated on its own and then
  merged by `portfolio_sim`. A trade the shared portfolio shrinks or truncates cannot change that
  strategy's later decisions, because the replay does not re-simulate them. A fully joint
  multi-strategy simulator would need the engine to drive several profiles in one pass. That was
  deliberately not built, to avoid a second engine.
- **The scanner is the live gap prefilter** (the top 20 by opening gap) for every strategy in the
  main comparison. The relative-strength scanner exists but is limited by cache coverage (see the
  report).
- **The live bot still runs one strategy at a time.** Multi-strategy portfolio mode is research-only by design.
