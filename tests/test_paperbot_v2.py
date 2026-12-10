"""Paperbot v2 research layer: strategy registration, configuration validation, the new
indicators and research blocks (timestamp alignment, no look-ahead), the shared portfolio
controller (allocation, simultaneous signals, losses, partial fills, daily target and loss
latches, restarts, session resets), transaction costs, replay consistency, the offline
cache provider, the day-trader-skill adapters and research-only enforcement.
Market data here is SYNTHETIC test data only.
Run: python -m pytest tests/test_paperbot_v2.py
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"

import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import backtest_fixtures as F

from paperbot import blocks, paths
from paperbot.backtesting.data import Bar
from paperbot.blocks import build
from paperbot.blocks.context import DataFail, Fail
from paperbot.core import market_data as md
from paperbot.core import profile as profiles
from paperbot.core.common import ET
from paperbot.core.portfolio import (PortfolioConfig, PortfolioController, TransactionCosts,
                                     load_portfolio_config)
from paperbot.core.risk import ConfigError
from paperbot.indicators import ema, excess_return_pct, period_return_pct, vwap_series
from paperbot.research import portfolio_sim
from paperbot.research.cache_provider import CacheOnlyProvider
from paperbot.research.skill_adapters import budget, risk_check, scanner_setups, timemachine

RESEARCH = ("vwap_momentum", "relative_strength_momentum", "momentum_pullback")
LIMITS = {"limits": {"allowed_symbols": ["*"], "limit_orders_only": True}}


def rules() -> dict:
    return json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))


def inheriting_rules() -> dict:
    """rules.json with the research strategies' duplicated portfolio keys removed, so they
    inherit capital, limits and costs from the portfolio section."""
    r = rules()
    for key in RESEARCH:
        risk = r["strategies"][key]["risk"]
        for k in ("capital_usd", "daily_profit_target_usd", "max_daily_loss"):
            risk.pop(k)
        risk.pop("costs")
    return r


def bar(o, h, lo, c, v=1000, date=None):
    return NS(open=o, high=h, low=lo, close=c, volume=v, date=date)


class FakeCtx:
    """The EvalContext surface the research blocks use."""

    def __init__(self, rth, price=None, daily=None, timeframe="5m"):
        self._rth, self._price, self._daily = rth, price, daily or []
        self.result, self.ib, self.symbol, self.contract = {}, None, "AAA", NS(symbol="AAA")
        self.now = dt.datetime(2025, 6, 2, 11, 0, tzinfo=ET)
        self.profile = NS(timeframe=timeframe)

    def rth(self):
        return self._rth

    def price(self):
        return self._price if self._price is not None else self._rth[-1].close

    def daily(self):
        return self._daily


def entry(spec):
    return build("entry", spec, "test")


def cfg(**over) -> PortfolioConfig:
    base = dict(capital_usd=5000.0, daily_profit_target_usd=100.0, max_daily_loss_usd=50.0,
                max_open_positions=2, enforce_daily_risk_budget=False,
                costs=TransactionCosts(half_spread_bps=0.0, slippage_bps=0.0))
    base.update(over)
    return PortfolioConfig(**base)


# ---------------------------------------------------------------- registration / config

class RegistrationTest(unittest.TestCase):
    def test_research_blocks_are_registered(self):
        for name in ("vwap_persistence", "vwap_slope", "max_vwap_extension",
                     "close_above_prior_bar_high", "relative_strength_daily",
                     "relative_strength_persistence", "intraday_outperformance",
                     "intraday_trend_structure", "pullback_depth", "pullback_recovery"):
            self.assertIn(name, blocks.names("entry"))
        for name in ("pullback_low", "vwap_minus_pct"):
            self.assertIn(name, blocks.names("stop"))

    def test_three_research_strategies_load_and_existing_ones_are_preserved(self):
        loaded = profiles.load_all(config=LIMITS)
        for key in ("trend_join_long", "trend_join_dynamic", "trend_join_optimized",
                    "macro_swing_etf", "equity_mean_reversion"):
            self.assertFalse(loaded[key].research_only, key)
        for key in RESEARCH:
            p = loaded[key]
            self.assertTrue(p.research_only and p.enabled and p.hypothesis, key)
            roles = [b.role for b in p.entry]
            self.assertEqual(roles[:4], ["safety"] * 4)  # safety checks first
            self.assertEqual(roles[-1], "trigger")
            self.assertEqual(p.limits.daily_target_basis, "net_of_liquidation")

    def test_strategy_selection_names_the_research_strategies(self):
        c = load_portfolio_config(rules())
        self.assertEqual(c.enabled_strategies, RESEARCH)
        self.assertEqual((c.capital_usd, c.daily_profit_target_usd, c.max_daily_loss_usd),
                         (5000.0, 100.0, 50.0))
        self.assertTrue(c.research_only)


class ConfigValidationTest(unittest.TestCase):
    def bad(self, pattern, mutate):
        r = rules()
        mutate(r)
        with self.assertRaisesRegex(ConfigError, pattern):
            load_portfolio_config(r)

    def test_legacy_rules_without_portfolio(self):
        r = rules()
        for k in ("portfolio", "market", "strategy_selection", "research_only"):
            r.pop(k)
        self.assertIsNone(load_portfolio_config(r))
        r["market"] = {"region": "US"}
        with self.assertRaisesRegex(ConfigError, "no \"portfolio\""):
            load_portfolio_config(r)

    def test_invalid_portfolio_settings(self):
        self.bad("missing 'capital_usd'", lambda r: r["portfolio"].pop("capital_usd"))
        self.bad("allow_leverage must be false", lambda r: r["portfolio"].update(allow_leverage=True))
        self.bad("daily_target_action must be one of",
                 lambda r: r["portfolio"].update(daily_target_action="sell"))
        self.bad("capital_usd must be > 0", lambda r: r["portfolio"].update(capital_usd=0))
        self.bad("must be a number", lambda r: r["portfolio"].update(capital_usd="5000"))
        self.bad("above 100 would be leverage", lambda r: r["portfolio"].update(max_position_pct=150))
        self.bad("max_daily_loss_usd must be below", lambda r: r["portfolio"].update(max_daily_loss_usd=6000))
        self.bad("unknown keys", lambda r: r["portfolio"].update(margin=True))
        self.bad("costs has unknown", lambda r: r["portfolio"]["costs"].update(rebate=1))

    def test_us_long_only_equities_only(self):
        self.bad("market.direction", lambda r: r["market"].update(direction="long_short"))
        self.bad("market.asset_class", lambda r: r["market"].update(asset_class="crypto"))
        self.bad("market.region", lambda r: r["market"].update(region="EU"))

    def test_selection_must_reference_enabled_strategies(self):
        self.bad("not in strategies", lambda r: r["strategy_selection"]["enabled_strategies"].append("nope"))
        self.bad("enabled is false", lambda r: r["strategies"]["vwap_momentum"].update(enabled=False))
        self.bad("exceeds the shared", lambda r: r["strategies"]["vwap_momentum"]["risk"].update(capital_usd=9000))
        self.bad("mode must be one of", lambda r: r["strategy_selection"].update(mode="live"))

        def shared_with_live(r):
            r["strategy_selection"]["mode"] = "shared_portfolio"
            r["strategy_selection"]["enabled_strategies"].append("trend_join_long")
        self.bad("research-only", shared_with_live)

    def test_changing_capital_needs_no_code(self):
        r = inheriting_rules()  # research strategies leave capital/limits/costs to the portfolio
        r["portfolio"]["capital_usd"], r["portfolio"]["daily_profit_target_usd"] = 8000, 150
        c = load_portfolio_config(r)
        self.assertEqual((c.capital_usd, c.daily_profit_target_usd), (8000.0, 150.0))
        self.assertEqual(PortfolioController(c).equity, 8000.0)

    def test_block_roles_and_target_basis_are_validated(self):
        with self.assertRaisesRegex(ConfigError, "role 'predictive'"):
            entry({"type": "min_price", "min_usd": 5, "role": "predictive"})
        with self.assertRaisesRegex(ConfigError, "only valid on entry"):
            build("stop", {"type": "pct_below_entry", "pct": 1, "role": "safety"}, "t")
        self.assertEqual(entry({"type": "min_price", "min_usd": 5}).role, "safety")
        self.assertEqual(entry({"type": "min_price", "min_usd": 5, "role": "setup"}).role, "setup")
        r = rules()
        r["strategies"]["vwap_momentum"]["risk"]["daily_target_basis"] = "gross"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.json"
            path.write_text(json.dumps(r), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "daily_target_basis must be one of"):
                profiles.load("vwap_momentum", path, LIMITS)

    def test_research_block_settings_are_validated(self):
        with self.assertRaisesRegex(ConfigError, "min_fraction must be <= 1"):
            entry({"type": "vwap_persistence", "min_fraction": 1.5})
        with self.assertRaisesRegex(ConfigError, "min_retrace < max_retrace"):
            entry({"type": "pullback_depth", "min_retrace": 0.6, "max_retrace": 0.3})
        with self.assertRaisesRegex(ConfigError, "min_days must be <= days"):
            entry({"type": "relative_strength_persistence", "days": 5, "min_days": 6})


# ---------------------------------------------------------------- indicators / look-ahead

class IndicatorTest(unittest.TestCase):
    def test_ema(self):
        self.assertIsNone(ema([1, 2], 3))
        self.assertAlmostEqual(ema([1, 2, 3], 3), 2.0)
        self.assertAlmostEqual(ema([1, 2, 3, 4], 3), 0.5 * 4 + 0.5 * 2.0)

    def test_returns_and_excess_return(self):
        self.assertAlmostEqual(period_return_pct([100, 105, 110], 2), 10.0)
        self.assertIsNone(period_return_pct([100], 1))
        self.assertAlmostEqual(excess_return_pct([100, 110], [200, 202], 1), 9.0)

    def test_vwap_series_is_prefix_stable(self):
        bars = [bar(10, 11, 9, 10, 100), bar(10, 12, 10, 11, 300), bar(11, 11, 10, 10.5, 0),
                bar(10.5, 13, 10.5, 12.5, 600)]
        full = vwap_series(bars)
        for i in range(1, len(bars) + 1):  # value i never depends on later bars
            self.assertEqual(vwap_series(bars[:i]), full[:i])
        self.assertAlmostEqual(full[0], 10.0)
        self.assertIsNone(vwap_series([bar(1, 1, 1, 1, 0)])[0])

    def test_session_bars_exclude_the_incomplete_bar(self):
        day = dt.datetime(2025, 6, 2, tzinfo=ET)
        bars = [bar(1, 1, 1, 1, 1, date=day.replace(hour=9, minute=30) + dt.timedelta(minutes=5 * i))
                for i in range(4)]
        now = day.replace(hour=9, minute=48)  # the 09:45 bar is still forming
        with mock.patch.object(md, "bars", return_value=bars):
            _, rth = md.session_bars(None, NS(symbol="AAA"), now, "5m")
        self.assertEqual(len(rth), 3)


class ResearchBlockTest(unittest.TestCase):
    UP = [bar(100, 100.6, 99.9, 100.5, 1000), bar(100.5, 101, 100.4, 100.9, 1000),
          bar(100.9, 101.4, 100.8, 101.3, 1200), bar(101.3, 101.8, 101.2, 101.7, 1500),
          bar(101.7, 102.2, 101.6, 102.1, 1500), bar(102.1, 102.6, 102.0, 102.5, 2000),
          bar(102.5, 103.0, 102.4, 102.9, 2000)]

    def test_vwap_persistence_and_slope(self):
        ok = entry({"type": "vwap_persistence", "bars": 6, "min_fraction": 0.8})
        self.assertIn("100%", ok.check(FakeCtx(self.UP)))
        with self.assertRaises(DataFail):
            ok.check(FakeCtx(self.UP[:3]))
        down = [bar(b.open, b.high, b.low, 2 * 100 - b.close, b.volume) for b in self.UP]
        with self.assertRaises(Fail):
            ok.check(FakeCtx(down))
        slope = entry({"type": "vwap_slope", "bars": 3, "min_bps": 10})
        self.assertIn("VWAP slope +", slope.check(FakeCtx(self.UP)))
        with self.assertRaises(Fail):
            entry({"type": "vwap_slope", "bars": 3, "min_bps": 500}).check(FakeCtx(self.UP))

    def test_vwap_extension_and_trigger(self):
        ext = entry({"type": "max_vwap_extension", "max_pct": 1.5})
        self.assertIn("from VWAP", ext.check(FakeCtx(self.UP)))
        with self.assertRaises(Fail):
            ext.check(FakeCtx(self.UP, price=110))
        trig = entry({"type": "close_above_prior_bar_high"})
        self.assertEqual(trig.role, "trigger")
        with self.assertRaises(Fail):  # close 102.55 is not above the prior bar high 102.6
            trig.check(FakeCtx(self.UP[:-1] + [bar(102.5, 102.6, 102.0, 102.55)]))
        self.assertIn("prior bar high", trig.check(FakeCtx(self.UP)))

    def test_relative_strength_daily_aligns_dates_and_uses_prior_closes(self):
        d0 = dt.date(2025, 5, 1)
        days = [d0 + dt.timedelta(days=i) for i in range(25)]
        mine = [Bar(d, 0, 0, 0, 100 + i, 0) for i, d in enumerate(days)]
        bench = [Bar(d, 0, 0, 0, 400, 0) for i, d in enumerate(days) if i != 10]  # a missing day
        rs = entry({"type": "relative_strength_daily", "benchmark": "SPY", "lookback_days": 20,
                    "min_pct": 5.0})
        ctx = FakeCtx(self.UP, daily=mine)
        with mock.patch.object(md, "contract", return_value=NS(symbol="SPY")), \
                mock.patch.object(md, "daily_bars", return_value=bench):
            text = rs.check(ctx)
        # common dates: 24; the last 21 common closes are 103..124 minus the gap -> computed
        # on aligned dates only
        self.assertIn("vs SPY", text)
        common = [b.close for b in mine if b.date != days[10]]
        self.assertAlmostEqual(ctx.result["rs_20d_SPY"], round((common[-1] / common[-21] - 1) * 100, 3))
        with mock.patch.object(md, "contract", return_value=NS(symbol="SPY")), \
                mock.patch.object(md, "daily_bars", return_value=bench[:5]), self.assertRaises(DataFail):
            rs.check(FakeCtx(self.UP, daily=mine))

    def test_relative_strength_persistence(self):
        d0 = dt.date(2025, 5, 1)
        days = [d0 + dt.timedelta(days=i) for i in range(12)]
        mine = [Bar(d, 0, 0, 0, 100 * 1.01 ** i, 0) for i, d in enumerate(days)]
        bench = [Bar(d, 0, 0, 0, 100 * 1.005 ** i, 0) for i, d in enumerate(days)]
        rp = entry({"type": "relative_strength_persistence", "days": 10, "min_days": 6})
        with mock.patch.object(md, "contract", return_value=NS()), \
                mock.patch.object(md, "daily_bars", return_value=bench):
            self.assertIn("10/10", rp.check(FakeCtx(self.UP, daily=mine)))

    def test_intraday_outperformance_without_benchmark_is_a_data_failure(self):
        blk = entry({"type": "intraday_outperformance"})
        with mock.patch.object(md, "rth_bars", return_value=[]), self.assertRaises(DataFail):
            blk.check(FakeCtx(self.UP))
        rs = entry({"type": "relative_strength"})  # the existing block, same rule
        with mock.patch.object(md, "rth_bars", return_value=[]), self.assertRaisesRegex(DataFail, "no SPY"):
            rs.check(FakeCtx(self.UP))

    PULL = [bar(100, 101, 99.8, 100.9, 2000), bar(100.9, 102.2, 100.8, 102.0, 2500),
            bar(102.0, 103.0, 101.9, 102.8, 3000),  # high of day 103.0
            bar(102.8, 102.9, 102.0, 102.1, 1500), bar(102.1, 102.2, 101.6, 101.8, 1200),
            bar(101.8, 102.5, 101.7, 102.4, 1800)]  # recovery: close 102.4 > prior high 102.2

    def test_pullback_structure_depth_recovery_and_stop(self):
        ctx = FakeCtx(self.PULL)
        self.assertIn("run 3.00%", entry({"type": "intraday_trend_structure", "min_run_pct": 2.0}).check(ctx))
        depth = entry({"type": "pullback_depth", "min_retrace": 0.25, "max_retrace": 0.6, "min_bars": 2})
        self.assertIn("pullback 47%", depth.check(ctx))  # (103.0 - 101.6) / (103.0 - 100.0)
        self.assertIn("recovery bar", entry({"type": "pullback_recovery"}).check(ctx))
        stop = build("stop", {"type": "pullback_low", "pct": 0.25}, "t").compute(ctx)
        self.assertAlmostEqual(stop, 101.34, places=2)
        new_high = self.PULL[:-1] + [bar(101.8, 103.5, 101.7, 103.4, 1800)]
        with self.assertRaisesRegex(Fail, "new high"):
            entry({"type": "pullback_recovery"}).check(FakeCtx(new_high))
        with self.assertRaisesRegex(Fail, "bars since today's high"):
            depth.check(FakeCtx(self.PULL[:3]))


# ---------------------------------------------------------------- transaction costs

class TransactionCostTest(unittest.TestCase):
    def test_commission_min_max_and_multiplier(self):
        c = TransactionCosts()
        self.assertAlmostEqual(c.commission(100, 50), 1.0)  # min 1.00
        self.assertAlmostEqual(c.commission(1000, 50), 5.0)  # 0.005 x 1000
        self.assertAlmostEqual(c.commission(10, 1), 0.1)  # capped at 1% of 10 USD
        self.assertAlmostEqual(c.spread(100, 50), 1.0)  # 2 bps of 5,000
        self.assertAlmostEqual(c.slippage(100, 50), 1.0)
        self.assertAlmostEqual(c.per_order(100, 50), 3.0)
        self.assertAlmostEqual(c.scaled(3).per_order(100, 50), 9.0)
        self.assertAlmostEqual(c.buy_price(100), 100.04)
        self.assertAlmostEqual(c.sell_price(100), 99.96)
        self.assertEqual(c.commission(0, 50), 0.0)


# ---------------------------------------------------------------- the portfolio controller

class PortfolioControllerTest(unittest.TestCase):
    def setUp(self):
        self.ctl = PortfolioController(cfg())
        self.day = dt.date(2025, 6, 2)
        self.ctl.start_session(self.day)

    def test_research_only(self):
        with self.assertRaisesRegex(ConfigError, "live"):
            PortfolioController(cfg(), simulated=False)

    def test_shared_allocation_across_simultaneous_signals(self):
        a = self.ctl.request_entry("vwap_momentum", "AAA", 47, 100.0, 99.0)
        b = self.ctl.request_entry("momentum_pullback", "BBB", 47, 100.0, 99.0)
        self.assertEqual((a.code, a.quantity), ("approved", 47))
        self.assertTrue(b.approved and b.code == "approved_reduced" and b.quantity < 47)
        self.assertLessEqual(self.ctl.pending_usd, 5000.0 + 1e-6)
        self.assertGreaterEqual(self.ctl.available_cash, 0.0)
        c = self.ctl.request_entry("relative_strength_momentum", "CCC", 5, 100.0, 99.0)
        self.assertEqual(c.code, "max_open_positions")
        d = self.ctl.request_entry("vwap_momentum", "AAA", 1, 100.0, 99.0)
        self.assertEqual(d.code, "duplicate_symbol")

    def test_strategy_allocation_cap(self):
        ctl = PortfolioController(cfg(max_strategy_allocation_pct=50, max_open_positions=4))
        ctl.start_session(self.day)
        self.assertEqual(ctl.request_entry("x", "AAA", 30, 100.0, 99.0).quantity, 24)
        self.assertEqual(ctl.request_entry("x", "BBB", 30, 100.0, 99.0).code, "strategy_allocation")
        self.assertTrue(ctl.request_entry("y", "BBB", 10, 100.0, 99.0).approved)

    def test_daily_risk_budget(self):
        ctl = PortfolioController(cfg(enforce_daily_risk_budget=True))
        ctl.start_session(self.day)
        d = ctl.request_entry("x", "AAA", 40, 100.0, 98.0)  # 80 USD at risk > 50
        self.assertEqual((d.code, d.quantity), ("approved_reduced", 25))
        self.assertEqual(ctl.request_entry("y", "BBB", 10, 100.0, 98.0).code, "daily_risk_budget")

    def test_partial_fills_and_cancel_release_capital(self):
        d = self.ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
        self.ctl.fill_entry(d.order_id, 15, 100.0)
        self.assertEqual(self.ctl.positions["x|AAA"]["qty"], 15)
        self.assertAlmostEqual(self.ctl.pending_usd, 25 * 100.0 + 1.0)
        self.assertAlmostEqual(self.ctl.cash, 5000.0 - 1500.0 - 1.0)
        self.ctl.cancel_entry(d.order_id, "expired")
        self.assertEqual(self.ctl.pending_usd, 0.0)
        self.assertAlmostEqual(self.ctl.available_cash, self.ctl.cash)

    def test_losses_reduce_capital_across_sessions(self):
        d = self.ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
        self.ctl.fill_entry(d.order_id, 40, 100.0)
        realized = self.ctl.exit("x", "AAA", 40, 99.0)
        self.assertAlmostEqual(realized, -40 - 1.0 - 1.0)  # price loss + both commissions
        self.assertAlmostEqual(self.ctl.equity, 5000 - 42)
        self.ctl.start_session(self.day + dt.timedelta(days=1))
        self.assertAlmostEqual(self.ctl.s["day_start_equity"], 5000 - 42)  # not reset to 5,000
        d = self.ctl.request_entry("x", "AAA", 50, 100.0, 99.0)
        self.assertLess(d.quantity, 50)  # less capital, smaller size

    def test_daily_target_latch_cancels_liquidates_and_halts(self):
        ctl = PortfolioController(cfg(costs=TransactionCosts()))
        ctl.start_session(self.day)
        a = ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
        ctl.fill_entry(a.order_id, 40, 100.0)
        b = ctl.request_entry("y", "BBB", 5, 100.0, 99.0)  # still pending
        ctl.mark({"AAA": 102.0})  # +80 gross: below the target net of costs
        self.assertEqual(ctl.check_daily(), [])
        ctl.mark({"AAA": 103.0})  # +120 gross, estimate ~ +116 after liquidation costs
        actions = ctl.check_daily("10:30")
        self.assertEqual(actions, ["cancel_entries", "liquidate_all"])
        self.assertTrue(ctl.s["target_latched"])
        estimate = ctl.s["latch"]["estimate"]
        ctl.cancel_all_entries("daily target")
        self.assertNotIn(b.order_id, ctl.pending)
        realized = ctl.liquidate_all({"AAA": 102.6}, "10:35")  # the next open is lower
        self.assertLess(realized, estimate)  # the estimate is not a guaranteed price
        self.assertEqual(ctl.positions, {})
        self.assertEqual(ctl.request_entry("y", "CCC", 1, 10.0, 9.0).code, "daily_target_latched")
        self.assertEqual(ctl.check_daily(), [])  # latched once

    def test_halt_new_entries_target_action_keeps_positions(self):
        ctl = PortfolioController(cfg(daily_target_action="halt_new_entries"))
        ctl.start_session(self.day)
        a = ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
        ctl.fill_entry(a.order_id, 40, 100.0)
        ctl.mark({"AAA": 104.0})
        self.assertEqual(ctl.check_daily(), ["cancel_entries"])
        self.assertIn("x|AAA", ctl.positions)

    def test_daily_loss_halt_keeps_protective_exits_and_gap_loss_exceeds_limit(self):
        a = self.ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
        self.ctl.fill_entry(a.order_id, 40, 100.0)
        self.ctl.mark({"AAA": 98.5})  # -60
        self.assertEqual(self.ctl.check_daily(), ["cancel_entries"])  # no liquidation
        self.assertIn("x|AAA", self.ctl.positions)
        self.assertEqual(self.ctl.request_entry("y", "BBB", 1, 10.0, 9.0).code, "daily_loss_halt")
        realized = self.ctl.exit("x", "AAA", 40, 97.0, reason="gap through stop")
        self.assertLess(realized, -50)  # the 50 USD threshold is not a guaranteed loss cap

    def test_restart_keeps_latches_and_next_session_resets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            ctl = PortfolioController(cfg(), path)
            ctl.start_session(self.day)
            a = ctl.request_entry("x", "AAA", 40, 100.0, 99.0)
            ctl.fill_entry(a.order_id, 40, 100.0)
            ctl.mark({"AAA": 98.5})
            ctl.check_daily()
            again = PortfolioController(cfg(), path)  # a restarted process
            again.start_session(self.day)  # same session: nothing resets
            self.assertTrue(again.s["loss_latched"])
            self.assertEqual(again.positions.keys(), ctl.positions.keys())
            self.assertAlmostEqual(again.equity, ctl.equity)
            saturday = self.day + dt.timedelta(days=5)
            self.assertFalse(again.start_session(saturday))  # not a trading session
            self.assertTrue(again.s["loss_latched"])
            self.assertTrue(again.start_session(self.day + dt.timedelta(days=1)))
            self.assertFalse(again.s["loss_latched"] or again.s["target_latched"])
            self.assertAlmostEqual(again.s["day_start_equity"], again.equity)

    def test_snapshot_has_every_accounting_field(self):
        snap = self.ctl.snapshot()
        for key in ("starting_capital", "equity", "cash", "available_cash", "deployed", "pending",
                    "realized_total", "realized_today", "unrealized", "estimated_liquidation_cost",
                    "daily_pnl_estimate", "remaining_daily_risk"):
            self.assertIn(key, snap)


class CorrectionFixesTest(unittest.TestCase):
    """Fixes from docs/STRATEGY_CORRECTION_REPORT.md (2026-12-10)."""

    def test_one_position_per_symbol_across_strategies(self):
        ctl = PortfolioController(cfg(max_open_positions=4))
        ctl.start_session(dt.date(2025, 6, 2))
        a = ctl.request_entry("vwap_momentum", "AAA", 10, 100.0, 99.0)
        self.assertTrue(a.approved)
        self.assertEqual(ctl.request_entry("momentum_pullback", "AAA", 10, 100.0, 99.0).code,
                         "duplicate_symbol")  # pending in another strategy
        ctl.fill_entry(a.order_id, 10, 100.0)
        self.assertEqual(ctl.request_entry("momentum_pullback", "AAA", 10, 100.0, 99.0).code,
                         "duplicate_symbol")  # held by another strategy
        self.assertTrue(ctl.request_entry("momentum_pullback", "BBB", 10, 100.0, 99.0).approved)

    def test_session_reset_skips_us_market_holidays(self):
        from paperbot.core.portfolio import us_trading_day
        from paperbot.market import market_calendar
        holiday = next((d for d in (dt.date(2026, 11, 26), dt.date(2026, 12, 25), dt.date(2026, 7, 3))
                        if market_calendar.session(d).kind == "holiday"), None)
        if holiday is None:
            self.skipTest("market_calendar.json covers none of the sample holidays")
        self.assertFalse(us_trading_day(holiday))
        ctl = PortfolioController(cfg())
        self.assertFalse(ctl.start_session(holiday))
        self.assertTrue(us_trading_day(dt.date(2025, 6, 2)))  # outside coverage: Monday counts
        self.assertFalse(us_trading_day(dt.date(2025, 6, 7)))  # outside coverage: Saturday

    def test_risk_check_releases_cash_after_an_exit(self):
        t = dt.datetime(2025, 6, 2, 10, 0, tzinfo=ET)
        rules = {"max_daily_loss_usd": 500, "no_entries_before": "09:45", "no_entries_after": "15:30"}
        first = {"time": t, "symbol": "AAA", "qty": 40, "entry": 100.0, "stop": 99.0,
                 "exit_time": t.replace(hour=10, minute=30)}
        second = {"time": t.replace(hour=11), "symbol": "BBB", "qty": 40, "entry": 100.0, "stop": 99.0}
        v = risk_check.check([first, second], rules, cash=5000, account=5000)
        self.assertEqual([x["verdict"] for x in v], ["PASS", "PASS"])
        still_open = {**first, "exit_time": t.replace(hour=12)}
        self.assertIn("cash", risk_check.check([still_open, second], rules, 5000, 5000)[1]["reasons"])

    def test_research_config_follows_rules_json_portfolio(self):
        from paperbot.research import harness
        r = inheriting_rules()
        r["portfolio"]["capital_usd"] = 8000.0
        r["portfolio"]["costs"]["slippage_bps"] = 3.0
        c = harness.research_config(r, 2)
        self.assertEqual(c["starting_capital"], 8000.0)
        self.assertEqual((c["execution"]["half_spread_bps"], c["execution"]["slippage_bps"]), (4.0, 6.0))

    def test_corrected_breakout_job_is_not_contradictory(self):
        from paperbot.research import harness
        job = next(j for j in harness.matrix(rules()) if j["id"] == "C-momentum_pullback-breakout-corrected")
        types = [b["type"] for b in harness.variant_rules(rules(), job)["strategies"]["momentum_pullback"]["entry"]]
        self.assertIn("new_high_of_day", types)
        self.assertNotIn("pullback_depth", types)  # needs bars after the high: never a new high
        self.assertNotIn("pullback_recovery", types)


class NetRewardRiskTest(unittest.TestCase):
    """risk.net_reward_risk_basis: legacy "commission" vs research-only "all_costs"."""

    def limits(self, basis, threshold):
        import dataclasses
        lim = profiles.load("vwap_momentum", config=LIMITS).limits  # costs: 0.005/sh, min 1, 4 bps
        return dataclasses.replace(lim, net_reward_risk_basis=basis, min_net_reward_risk=threshold,
                                   trade_target_r=2.0)

    def test_hand_computed_all_costs_ratio(self):
        from paperbot.core.sizing import net_reward_risk
        ratio, reward, loss = net_reward_risk(self.limits("all_costs", 1.5), 25, 100.0, 99.0)
        # R_exec = 25 x 1 + 1.00 entry fee = 26; reward = 2 x 26 = 52 (already net at the target)
        # loss = 26 + 25 x 99 x 0.0004 (stop slippage 0.99) + 1.00 exit fee = 27.99
        self.assertAlmostEqual(reward, 52.0)
        self.assertAlmostEqual(loss, 27.99, places=2)
        self.assertAlmostEqual(ratio, 52.0 / 27.99, places=4)

    def test_threshold_is_enforced_on_the_corrected_basis(self):
        from paperbot.core.sizing import reward_risk_problem
        # legacy: (2 x 25 - 2.00) / 25 = 1.92 passes 1.9; corrected 1.858 must be refused
        self.assertIsNone(reward_risk_problem(self.limits("commission", 1.9), 25, 100.0, 99.0))
        why = reward_risk_problem(self.limits("all_costs", 1.9), 25, 100.0, 99.0)
        self.assertRegex(why, r"net reward/risk 1\.86 < 1\.9 \(all costs")
        self.assertIsNone(reward_risk_problem(self.limits("all_costs", 1.85), 25, 100.0, 99.0))
        # a tighter stop makes fixed costs a larger share of R: 9.50 / 6.75 = 1.41 < 1.5
        self.assertIsNotNone(reward_risk_problem(self.limits("all_costs", 1.5), 25, 100.0, 99.85))

    def test_legacy_basis_is_unchanged(self):
        from paperbot.core.sizing import reward_risk_problem
        lim = self.limits("commission", 1.93)
        self.assertRegex(reward_risk_problem(lim, 25, 100.0, 99.0), r"net reward/risk 1\.92 < 1\.93")
        self.assertEqual(profiles.load("trend_join_optimized", config=LIMITS).limits.net_reward_risk_basis,
                         "commission")

    def test_all_costs_basis_is_research_only(self):
        r = rules()
        r["strategies"]["trend_join_optimized"]["risk"]["net_reward_risk_basis"] = "all_costs"
        r["strategies"]["vwap_momentum"]["risk"]["net_reward_risk_basis"] = "all_costs"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.json"
            path.write_text(json.dumps(r), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "research-only"):
                profiles.load("trend_join_optimized", path, LIMITS)
            self.assertEqual(profiles.load("vwap_momentum", path, LIMITS).limits.net_reward_risk_basis,
                             "all_costs")
            r["strategies"]["vwap_momentum"]["risk"]["net_reward_risk_basis"] = "gross"
            path.write_text(json.dumps(r), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "net_reward_risk_basis must be one of"):
                profiles.load("vwap_momentum", path, LIMITS)


class DefectClosureTest(unittest.TestCase):
    """Final defect closure (docs/STRATEGY_CORRECTION_REPORT.md section 10)."""

    def test_portfolio_precedence_inherits_increase_and_decrease(self):
        from paperbot.core.portfolio import resolve_research_risk
        from paperbot.research import harness
        for cap, target, loss, slip in ((10000.0, 200.0, 100.0, 3.0), (2500.0, 50.0, 25.0, 1.0)):
            r = inheriting_rules()
            r["portfolio"].update(capital_usd=cap, daily_profit_target_usd=target, max_daily_loss_usd=loss)
            r["portfolio"]["costs"]["slippage_bps"] = slip
            load_portfolio_config(r)
            out = resolve_research_risk(r)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "rules.json"
                path.write_text(json.dumps(out), encoding="utf-8")
                for key in RESEARCH:
                    lim = profiles.load(key, path, LIMITS).limits
                    self.assertEqual((lim.capital_usd, lim.daily_profit_target_usd, lim.max_daily_loss),
                                     (cap, target, loss), key)
                    self.assertEqual(lim.costs.exit_slippage_bps, 2.0 + slip)  # half-spread + slippage
                    self.assertEqual(lim.costs.commission_per_share, 0.005)
                # live-eligible strategies are untouched by the portfolio section
                self.assertEqual(profiles.load("trend_join_long", path, LIMITS).limits.capital_usd, 5000.0)
            job = {"strategy": "vwap_momentum", "change": None, "cost": 1}
            self.assertEqual(harness.variant_rules(r, job)["strategies"]["vwap_momentum"]["risk"]["capital_usd"], cap)
            self.assertEqual(harness.research_config(r)["starting_capital"], cap)

    def test_conflicting_values_are_rejected_not_overridden(self):
        r = rules()  # strategies repeat 5,000; portfolio says 10,000
        r["portfolio"]["capital_usd"] = 10000.0
        with self.assertRaisesRegex(ConfigError, r"capital_usd 5000.0 conflicts with portfolio.capital_usd"):
            load_portfolio_config(r)
        r = rules()
        r["strategies"]["momentum_pullback"]["risk"]["costs"]["exit_slippage_bps"] = 6.0
        with self.assertRaisesRegex(ConfigError, "exit_slippage_bps 6.0 conflicts"):
            load_portfolio_config(r)

    def test_current_config_resolves_to_identical_values(self):
        from paperbot.core.portfolio import resolve_research_risk
        self.assertEqual(resolve_research_risk(rules()), rules())  # defaults preserved exactly

    def test_planned_r_expectancy_reconciles_with_the_ledger(self):
        from paperbot.research.analytics import r_expectancy
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "orders.csv").write_text("order_id,limit_price\n1,100.0\n2,50.0\n", encoding="utf-8")
            trades = [  # a gap fill below its stop (engine r_multiple blank) and a winner
                {"order_ids": "1", "initial_stop": "99.0", "quantity": "10", "net_pnl": "-30",
                 "commission": "2", "slippage_cost": "1", "r_multiple": ""},
                {"order_ids": "2", "initial_stop": "48.0", "quantity": "20", "net_pnl": "50",
                 "commission": "2", "slippage_cost": "1", "r_multiple": "1.25"}]
            out = r_expectancy(d, trades)
        self.assertEqual(out["r_planned_trades"], 2)  # the gap loser is kept
        self.assertAlmostEqual(out["r_expectancy_planned"], (-30 / 10 + 50 / 40) / 2)
        dec = out["r_decomposition"]
        self.assertAlmostEqual(dec["sum"], dec["mean_net"], places=3)
        self.assertEqual(out["engine_r_multiple_blank"], 1)

    def test_budget_crosscheck_uses_decision_time_inputs(self):
        from paperbot.research import harness
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "orders.csv").write_text("order_id,limit_price\n1,138.53\n", encoding="utf-8")
            (d / "daily_performance.csv").write_text("date,start_equity\n2026-08-19,5000\n",
                                                     encoding="utf-8")
            (d / "trades.csv").write_text(  # the MRNA gap: filled 132.54 below its 137.52 stop
                "status,symbol,order_ids,entry_price,initial_stop,quantity,entry_time_et,net_pnl,"
                "signal_time_et,exit_time_et\n"
                "closed,MRNA,1,132.543,137.52,36,2026-08-19T10:00:00-04:00,-40,"
                "2026-08-19T09:55:03-04:00,2026-08-19T10:00:00-04:00\n", encoding="utf-8")
            out = harness.budget_crosscheck(d, rules(), "trend_join_dynamic")
        self.assertEqual(out["paperbot_above_budget_formula"], 0)  # 36 x (138.53 - 137.52) = 36.36 <= 50
        self.assertEqual(out["gap_fills_at_or_below_stop"], 1)
        self.assertLessEqual(out["max_planned_risk_vs_cap"], 1.0)


class LedgerDuplicateTest(unittest.TestCase):
    """Engine ledger defect (docs/TREND_JOIN_DYNAMIC_ENHANCEMENT_REPORT.md): a partly filled entry
    whose bracket stop fires, then fills the rest in a later bar, used to list the same trade twice."""

    def test_partial_entry_refilled_after_stop_is_one_ledger_row(self):
        thin = [(101.5, 101.6, 101.0, 101.2, 1000), (101.3, 101.4, 101.0, 101.1, 1000),
                (101.2, 101.3, 101.0, 101.1, 1000), (101.1, 101.2, 101.0, 101.1, 1000)]
        r = F.simulate(F.scenario(after={"AAA": thin}))
        ids = [t["trade_id"] for t in r.trades]
        self.assertEqual(len(ids), len(set(ids)), "a trade appears twice in the ledger")
        buys = [f for f in r.fills if f["side"] == "BUY"]
        sells = [f for f in r.fills if f["side"] == "SELL"]
        self.assertGreater(len(buys), 1, "the scenario must refill the entry after the stop")
        self.assertEqual(sum(t["quantity"] for t in r.trades), sum(f["quantity"] for f in buys))
        self.assertEqual(sum(f["quantity"] for f in buys), sum(f["quantity"] for f in sells))
        net = sum(t["net_pnl"] for t in r.trades)
        self.assertAlmostEqual(r.final_equity, F.cfg()["starting_capital"] + net, places=1)


# ---------------------------------------------------------------- replay consistency

class FakeBars:
    """5-minute bars on demand for the portfolio replay (synthetic)."""

    def __init__(self, path_by_symbol):
        self.path = path_by_symbol

    def intraday(self, symbol, days, bar="5m"):
        out = {}
        for day in days:
            start = dt.datetime.combine(day, dt.time(9, 30), ET)
            closes = self.path.get(symbol, [100.0] * 78)
            out[day] = [Bar(start + i * dt.timedelta(minutes=5), c, c + 0.1, c - 0.1, c, 1000)
                        for i, c in enumerate(closes)]
        return out


class ReplayTest(unittest.TestCase):
    def trades(self, day):
        at = lambda h, m: dt.datetime.combine(day, dt.time(h, m), ET)  # noqa: E731
        return [{"strategy": "a", "symbol": "AAA", "entry": at(10, 0), "exit": at(11, 0), "qty": 40,
                 "entry_price": 100.0, "exit_price": 101.0, "stop": 99.0, "net": 38},
                {"strategy": "b", "symbol": "BBB", "entry": at(10, 0), "exit": at(12, 30), "qty": 45,
                 "entry_price": 100.0, "exit_price": 99.0, "stop": 99.0, "net": -47}]

    def test_replay_is_deterministic_restart_safe_and_never_overdraws(self):
        day = dt.date(2025, 6, 2)
        bars = FakeBars({"AAA": [100.0] * 78, "BBB": [100.0] * 78})
        a = portfolio_sim.replay(self.trades(day), cfg(), bars, [day.isoformat()])
        b = portfolio_sim.replay(self.trades(day), cfg(), bars, [day.isoformat()])
        self.assertEqual(a, b)
        self.assertEqual(a["decisions"], {"approved": 1, "approved_reduced": 1})
        with tempfile.TemporaryDirectory() as tmp:
            r = portfolio_sim.replay(self.trades(day), cfg(), bars, [day.isoformat()],
                                     state_path=Path(tmp) / "s.json", restart_at=dt.time(10, 30))
        self.assertEqual([x["end_equity"] for x in r["daily"]], [x["end_equity"] for x in a["daily"]])

    def test_target_latch_liquidates_at_the_next_open(self):
        day = dt.date(2025, 6, 2)
        up = [100.0] * 7 + [103.5] * 71  # AAA jumps at the 10:05 bar
        bars = FakeBars({"AAA": up, "BBB": [100.0] * 78})
        r = portfolio_sim.replay(self.trades(day)[:1], cfg(), bars, [day.isoformat()])
        self.assertEqual(r["target_latch_days"], 1)
        latch = r["latches"][0]
        self.assertGreaterEqual(latch["estimate"], 100.0)
        self.assertIn("realized_day_after_liquidation", latch)


# ---------------------------------------------------------------- offline data / simulator

class CacheProviderTest(unittest.TestCase):
    def test_reads_the_cache_read_only_and_reports_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ibkr" / "5m" / "AAA").mkdir(parents=True)
            (root / "ibkr" / "1d").mkdir(parents=True)
            (root / "ibkr" / "1d" / "AAA.csv").write_text(
                "date,open,high,low,close,volume\n2025-06-02,1,2,0.5,1.5,100\n", encoding="utf-8")
            (root / "ibkr" / "5m" / "AAA" / "_index.json").write_text(
                json.dumps({"2025-06-02": {"rows": 1, "hash": "x"}}), encoding="utf-8")
            (root / "ibkr" / "5m" / "AAA" / "2025-06-02.csv").write_text(
                "ts,open,high,low,close,volume\n1748871000,1,2,0.5,1.5,100\n", encoding="utf-8")
            before = sorted(p.name for p in root.rglob("*"))
            p = CacheOnlyProvider(root)
            got = p.intraday("AAA", [dt.date(2025, 6, 2), dt.date(2025, 6, 3)])
            self.assertEqual(len(got[dt.date(2025, 6, 2)]), 1)
            self.assertEqual(got[dt.date(2025, 6, 3)], [])
            self.assertEqual(p.misses["intraday"], {"AAA": ["2025-06-03"]})
            self.assertEqual(p.daily("ZZZ", dt.date(2025, 1, 1), dt.date(2025, 12, 31)), [])
            self.assertEqual(p.misses["daily"], ["ZZZ"])
            self.assertEqual(sorted(x.name for x in root.rglob("*")), before)  # nothing written
            self.assertTrue(p.uncached)


class SimulatorFunnelTest(unittest.TestCase):
    def test_stage_funnel_is_monotonic_and_attributed(self):
        r = F.simulate(F.scenario(), prof=F.profile("trend_join_long"))
        f = r.stage_funnel
        chain = [f["scanned_symbol_days"], f["valid_data_symbol_days"], f["evaluated_symbol_days"],
                 f["eligible_symbol_days"], f["candidate_symbol_days"], f["qualified_symbol_days"]]
        self.assertEqual(chain, sorted(chain, reverse=True))
        self.assertGreaterEqual(f["qualified_symbol_days"], 1)
        self.assertEqual(f["completed_trades"], len(r.trades))
        self.assertEqual(set(f["rejections"]), {"data", "safety", "strategy", "risk", "sizing"})

    def test_research_strategy_simulates_with_net_of_liquidation_basis(self):
        r = F.simulate(F.scenario(), prof=F.profile("vwap_momentum"))
        self.assertIn("rejections", r.stage_funnel)
        self.assertEqual(len(r.daily), 1)

    def test_net_of_liquidation_basis_is_lower_than_equity_basis(self):
        from paperbot.backtesting.engine import Simulator
        from paperbot.backtesting.data import MarketData
        data = MarketData(F.scenario(), None)
        sim = Simulator(F.profile("vwap_momentum"), data, F.cfg(starting_capital=5000.0), ["AAA"],
                        F.TRADE_DAY, F.TRADE_DAY)
        sim.positions["AAA"] = NS(qty=40, last_close=100.0, avg_cost=100.0, cost=4000.0)
        sim.cash = 1000.0
        self.assertAlmostEqual(sim._equity() - sim._day_start_equity, 0.0)
        self.assertLess(sim._daily_pnl(), -1.0)  # commission + spread + slippage to exit
        self.assertAlmostEqual(-sim._daily_pnl(), sim.liquidation_cost())


# ---------------------------------------------------------------- skill adapters

class SkillAdapterTest(unittest.TestCase):
    def test_timemachine_is_deterministic_and_stop_first(self):
        flat = [[bar(100, 100.2, 99.8, 100) for _ in range(78)] for _ in range(20)]
        pool = timemachine.build_pool(flat)
        a = timemachine.simulate(pool, 100.0, 99.0, 102.0, k=10, replays=300)
        self.assertEqual(a, timemachine.simulate(pool, 100.0, 99.0, 102.0, k=10, replays=300))
        self.assertEqual(a["p_stop"] + a["p_target"] + a["p_neither"], 1.0)
        self.assertEqual(a["p_target"], 0.0)  # +-0.2% bars never reach +2%
        both = [[bar(100, 103, 98, 100) for _ in range(78)] for _ in range(20)]
        b = timemachine.simulate(timemachine.build_pool(both), 100.0, 99.0, 102.0, k=10, replays=50)
        self.assertEqual(b["p_stop"], 1.0)  # a bar touching both counts as the stop
        self.assertAlmostEqual(timemachine.breakeven_share(2.0), 1 / 3)
        self.assertEqual(timemachine.brier([(1.0, 1), (0.0, 0)]), 0.0)
        with self.assertRaises(ValueError):
            timemachine.simulate(pool, 100.0, 101.0, 102.0, k=1)

    def test_risk_check_catches_combined_limits(self):
        t = dt.datetime(2025, 6, 2, 10, 0, tzinfo=ET)
        entries = [{"time": t, "symbol": "AAA", "qty": 40, "entry": 100.0, "stop": 99.4},
                   {"time": t, "symbol": "BBB", "qty": 40, "entry": 100.0, "stop": 99.4},
                   {"time": t.replace(hour=15, minute=45), "symbol": "CCC", "qty": 1,
                    "entry": 10.0, "stop": 9.0}]
        rules = {"max_order_usd": 4750, "max_loss_per_trade_usd": 25, "max_daily_loss_usd": 50,
                 "max_trades_per_day": 8, "no_entries_before": "09:45", "no_entries_after": "15:30"}
        v = risk_check.check(entries, rules, cash=5000, account=5000)
        self.assertEqual(v[0]["verdict"], "PASS")
        self.assertIn("cash", v[1]["reasons"])  # fine alone, not together
        self.assertIn("window", v[2]["reasons"])
        self.assertIn("loss", risk_check.check([{**entries[0], "stop": 99.0}], rules, 5000, 5000)[0]["reasons"])

    def test_scanner_setups(self):
        rising = [100 + i for i in range(40)]
        self.assertIn("breakout_20d", scanner_setups.find_setups(rising))
        self.assertEqual(scanner_setups.find_setups(rising[:10]), [])
        falling = [200 - 3 * i for i in range(40)]
        self.assertIn("oversold", scanner_setups.find_setups(falling))

    def test_budget_formula_and_paperbot_sizing_agree(self):
        self.assertEqual(budget.shares(100.0, 99.0, 5000, 25, 95, 4750), 25)  # max loss binds
        self.assertEqual(budget.shares(100.0, 99.9, 5000, 25, 95, 4750), 47)  # order cap binds
        self.assertEqual(budget.shares(100.0, 101.0, 5000, 25, 95, 4750), 0)
        from paperbot.core.sizing import size_entry
        prof = profiles.load("vwap_momentum", config=LIMITS)
        for stop in (99.0, 98.0, 97.0):  # Paperbot never sizes above the independent formula
            intent = size_entry("AAA", {"stop": stop}, prof.limits, 5000.0, 5000.0, 100.0, "t")
            if intent is not None:
                cap = budget.shares(intent.limit_price, stop, 5000, 25, 95, 4750)
                self.assertLessEqual(intent.quantity, cap)


# ---------------------------------------------------------------- research-only enforcement

class ResearchOnlyTest(unittest.TestCase):
    def test_live_start_paths_refuse_research_strategies(self):
        for key in RESEARCH:
            p = profiles.load(key, config=LIMITS)
            with self.assertRaises(profiles.ResearchOnlyError):
                profiles.ensure_live_allowed(p)
            with self.assertRaisesRegex(SystemExit, "research_only"):
                profiles.require(key, config=LIMITS)
        self.assertIs(profiles.ensure_live_allowed(profiles.load("trend_join_long", config=LIMITS)).key,
                      "trend_join_long")

    def test_selector_refuses_a_research_strategy(self):
        from paperbot.core import selector
        with mock.patch.object(selector, "saved", return_value=None), \
                mock.patch.object(selector, "save") as save, \
                self.assertRaisesRegex(SystemExit, "research_only"):
            selector.choose("momentum_pullback", interactive=False)
        save.assert_not_called()

    def test_simulated_scanner_requires_research_only(self):
        r = rules()
        r["strategies"]["trend_join_long"]["universe"]["scanner"] = {"rank_by": "relative_strength"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.json"
            path.write_text(json.dumps(r), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "research_only"):
                profiles.load("trend_join_long", path, LIMITS)

    def test_backtest_research_jobs_never_change_rules_json(self):
        from paperbot.research import harness
        r = rules()
        before = copy.deepcopy(r)
        jobs = harness.matrix(r)
        for job in jobs:
            harness.variant_rules(r, job)
        self.assertEqual(r, before)
        self.assertEqual(len({j["id"] for j in jobs}), len(jobs))


if __name__ == "__main__":
    unittest.main()
