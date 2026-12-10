"""strategies.trend_join_optimized: risk-adjusted sizing, separated daily/per-trade
targets, entry-quality and execution filters, and the volatility-aware exit states.
Simulator tests use SYNTHETIC bars (tests/backtest_fixtures.py).
Run: python -m pytest tests/test_optimized.py
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"

import dataclasses
import datetime as dt
import json
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import backtest_fixtures as F

from paperbot import paths
from paperbot.blocks import build
from paperbot.blocks.context import ExitContext, Fail
from paperbot.core import market_data as md
from paperbot.core import orders
from paperbot.core import profile as profiles
from paperbot.core.common import ET
from paperbot.core.risk import ConfigError, halt_roles
from paperbot.core.sizing import net_exit_price, net_profit_at, size_entry

O = "trend_join_optimized"
LIMITS = {"limits": {"allowed_symbols": ["*"], "limit_orders_only": True}}
N = (105.5, 105.6, 105.4, 105.5)


def load(**risk):
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    section = rules["strategies"][O]["risk"]
    for k, v in risk.items():
        if v is None:
            section.pop(k, None)
        else:
            section[k] = v
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rules.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        return profiles.load(O, path, LIMITS)


def sizing(**changes):
    raw = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))["strategies"][O]["risk"]["position_sizing"]
    return {**raw, **changes}


class ConfigTest(unittest.TestCase):
    def test_live_profile(self):
        lim = profiles.load(O, config=LIMITS).limits
        self.assertEqual(lim.position_sizing.mode, "risk_adjusted")
        self.assertEqual((lim.capital_usd, lim.daily_profit_target_usd, lim.max_daily_loss,
                          lim.daily_target_action), (5000.0, 100.0, 50.0, "flatten"))

    def test_leverage_and_overexposure_are_refused(self):
        with self.assertRaisesRegex(ConfigError, "allow_leverage must be false"):
            load(position_sizing=sizing(allow_leverage=True))
        with self.assertRaisesRegex(ConfigError, "would be leverage"):
            load(position_sizing=sizing(max_portfolio_exposure_pct=150))

    def test_invalid_settings_are_refused(self):
        with self.assertRaisesRegex(ConfigError, "unknown keys"):
            load(position_sizing=sizing(colour="red"))
        with self.assertRaisesRegex(ConfigError, "mode must be"):
            load(position_sizing=sizing(mode="martingale"))
        with self.assertRaisesRegex(ConfigError, "daily_target_action must be"):
            load(daily_target_action="sell_everything")
        with self.assertRaisesRegex(ConfigError, "min_net_reward_risk needs trade_target_r"):
            load(trade_target_r=None)

    def test_existing_strategies_keep_flatten(self):
        for key in ("trend_join_long", "trend_join_dynamic"):
            self.assertEqual(profiles.load(key, config=LIMITS).limits.daily_target_action, "flatten")


class RiskAdjustedSizingTest(unittest.TestCase):
    SIGNAL = {"stop": 49.0, "price": 50.0}  # limit 50.10 -> R 1.10/share; 25 USD risk -> 22 shares

    def setUp(self):
        self.lim = profiles.load(O, config=LIMITS).limits

    def size(self, lim=None, net_liq=5000.0, bp=5000.0, deployed=0.0, signal=None):
        with self.assertLogs("paperbot", "INFO") as logs:
            logging.getLogger("paperbot").info("start")
            intent = size_entry("X", signal or self.SIGNAL, lim or self.lim, net_liq, bp, 50.0,
                                "t", None, deployed)
        return intent, " ".join(logs.output)

    def test_risk_per_trade_binds_in_whole_shares(self):
        intent, _ = self.size()
        self.assertEqual(intent.quantity, 22)  # floor(25 / 1.10)
        self.assertLessEqual(intent.quantity * (intent.limit_price - 49.0), 25.0)

    def test_declining_equity_still_trades_smaller(self):
        """The defect fixed: 4,970 left after a 30 USD loss no longer blocks the entry."""
        wide = {"stop": 49.85, "price": 50.0}  # tight stop: the notional/exposure caps bind
        full, _ = self.size(signal=wide)
        after_loss, _ = self.size(net_liq=4970.0, bp=4970.0, signal=wide)
        self.assertIsNotNone(after_loss)
        self.assertLess(after_loss.quantity, full.quantity + 1)
        self.assertLessEqual(after_loss.quantity * after_loss.limit_price, 4970.0 * 0.95)

    def test_pending_orders_and_positions_reduce_the_exposure(self):
        """3,000 already in positions / working BUYs: 95% of 5,000 leaves 1,750 = 34 shares
        (the risk cap alone would allow 41 at R 0.60/share)."""
        intent, _ = self.size(deployed=3000.0, bp=2000.0, signal={"stop": 49.5, "price": 50.0})
        self.assertEqual(intent.quantity, 34)
        self.assertLessEqual(intent.quantity * intent.limit_price + 3000.0, 5000.0 * 0.95)

    def test_insufficient_cash_is_refused_below_the_minimum(self):
        intent, text = self.size(bp=200.0)
        self.assertIsNone(intent)
        self.assertIn("below minimum", text.replace("<", "below"))

    def test_no_partial_allocation_refuses_a_smaller_size(self):
        lim = dataclasses.replace(self.lim, position_sizing=dataclasses.replace(
            self.lim.position_sizing, allow_partial_allocation=False))
        intent, text = self.size(lim)
        self.assertIsNone(intent)
        self.assertIn("allow_partial_allocation is false", text)

    def test_never_above_the_capital(self):
        lim = dataclasses.replace(self.lim, capital_usd=None, max_order_value=1e9,
                                  max_risk_per_trade_pct=100.0)
        intent, _ = self.size(lim, net_liq=1e6, bp=4e6, signal={"stop": 49.85, "price": 50.0})
        self.assertLessEqual(intent.quantity * intent.limit_price, 5000.0)  # target notional

    def test_reward_risk_after_costs_is_enforced(self):
        lim = dataclasses.replace(self.lim, min_net_reward_risk=1.99)
        intent, text = self.size(lim)
        self.assertIsNone(intent)
        self.assertIn("net reward/risk", text)


class FakeCtx:
    """The EvalContext surface the entry factors use."""

    def __init__(self, rth, price=None, daily=None, profile=None):
        self._rth, self._price, self._daily = rth, price, daily or []
        self.result, self.ib, self.symbol, self.contract = {}, None, "AAA", NS(symbol="AAA")
        self.now = dt.datetime(2025, 6, 2, 11, 0, tzinfo=ET)
        self.profile = profile or NS(timeframe="5m")

    def rth(self):
        return self._rth

    def price(self):
        return self._price if self._price is not None else self._rth[-1].close

    def daily(self):
        return self._daily


def bar(o, h, lo, c, v=1000):
    return NS(open=o, high=h, low=lo, close=c, volume=v, date=None)


class EntryFactorTest(unittest.TestCase):
    RTH = [bar(100, 101, 99.5, 100.5), bar(100.5, 101, 100, 100.8), bar(100.8, 102, 100.7, 101.9, 3000)]

    def block(self, spec):
        return build("entry", spec, "test")

    def test_above_vwap(self):
        self.assertIn("VWAP", self.block({"type": "above_vwap"}).check(FakeCtx(self.RTH)))
        with self.assertRaises(Fail):
            self.block({"type": "above_vwap"}).check(FakeCtx(self.RTH, price=99.0))

    def test_relative_strength_needs_the_benchmark_and_uses_completed_bars(self):
        rs = self.block({"type": "relative_strength", "benchmark": "SPY"})
        with mock.patch.object(md, "rth_bars", return_value=[]), self.assertRaisesRegex(Fail, "no SPY"):
            rs.check(FakeCtx(self.RTH))
        spy = [bar(500, 501, 499, 500.5), bar(500.5, 501, 500, 501)]  # +0.2%
        with mock.patch.object(md, "rth_bars", return_value=spy):
            self.assertIn("relative strength +1.70%", rs.check(FakeCtx(self.RTH)))  # +1.9% - 0.2%

    def test_breakout_volume_confirmation(self):
        self.assertIn("3.00x", self.block({"type": "breakout_volume", "min_ratio": 1.5}).check(FakeCtx(self.RTH)))
        with self.assertRaises(Fail):
            self.block({"type": "breakout_volume", "min_ratio": 4.0}).check(FakeCtx(self.RTH))

    def test_dollar_volume_uses_only_prior_days(self):
        daily = [bar(10, 10, 10, 10, 3_000_000)] * 20  # 30M a day
        ok = self.block({"type": "min_dollar_volume", "min_usd": 20e6})
        self.assertIn("30.0M", ok.check(FakeCtx(self.RTH, daily=daily)))
        with self.assertRaisesRegex(Fail, "fewer than 20"):
            ok.check(FakeCtx(self.RTH, daily=daily[:5]))
        with self.assertRaises(Fail):
            self.block({"type": "min_dollar_volume", "min_usd": 50e6}).check(FakeCtx(self.RTH, daily=daily))

    def test_spread_and_quote_validity(self):
        spread = self.block({"type": "max_spread_bps", "max_bps": 10})
        with mock.patch.object(md, "quote", return_value=None), self.assertRaisesRegex(Fail, "no valid live quote"):
            spread.check(FakeCtx(self.RTH))
        with mock.patch.object(md, "quote", return_value=(100.0, 100.05)):
            self.assertIn("spread", spread.check(FakeCtx(self.RTH)))
        with mock.patch.object(md, "quote", return_value=(100.0, 100.5)), self.assertRaisesRegex(Fail, "bps > 10"):
            spread.check(FakeCtx(self.RTH))

    def test_quality_score_adds_the_weights_of_passing_factors_and_explains_them(self):
        q = self.block({"type": "quality_score", "minimum_score": 40, "w_vwap_alignment": 20,
                        "w_breakout_confirmation": 20, "breakout_volume_ratio": 1.5,
                        "w_liquidity": 15, "min_dollar_volume_usd": 20e6})
        ctx = FakeCtx(self.RTH, daily=[bar(10, 10, 10, 10, 100)] * 20)  # illiquid
        text = q.check(ctx)
        self.assertEqual(ctx.result["quality_score"], 40.0)
        self.assertIn("liquidity 0", text)
        self.assertIn("vwap_alignment +20", text)
        with self.assertRaisesRegex(Fail, "quality score 40/55"):
            self.block({"type": "quality_score", "minimum_score": 55, "w_vwap_alignment": 20,
                        "w_breakout_confirmation": 20, "w_liquidity": 15}).check(ctx)

    def test_score_needs_a_weight(self):
        with self.assertRaisesRegex(ConfigError, "at least one factor weight"):
            self.block({"type": "quality_score", "minimum_score": 10})


class ExitStateTest(unittest.TestCase):
    def setUp(self):
        self.profile = profiles.load(O, config=LIMITS)
        self.pos = NS(position=20.0, avgCost=100.05, contract=NS(symbol="AAA", secType="STK"))
        self.st = {"initial_stop": 99.0, "stop": 99.0, "breakeven": False, "partial_done": True}

    def test_breakeven_activates_at_1r_net(self):
        be = self.profile.block("manage", "breakeven_net")
        orders._breakeven_net(self.profile, be, "AAA", self.pos, self.st, 100.9)  # < 1R net
        self.assertFalse(self.st.get("be_active"))
        orders._breakeven_net(self.profile, be, "AAA", self.pos, self.st, 101.3)  # ~ +23 >= 21
        self.assertTrue(self.st["be_active"])
        self.assertGreaterEqual(net_profit_at(100.05, 20, self.st["stop"], self.profile.limits.costs), 1.0)

    def test_atr_trail_activates_at_1_5r_and_only_rises(self):
        trail = self.profile.block("manage", "trail_atr")
        flat = [bar(100, 100.4, 99.9, 100.2)] * 7
        orders._trail_atr(trail, "AAA", self.pos, self.st, flat)
        self.assertEqual(self.st["stop"], 99.0)  # not 1.5R up yet
        up = flat + [bar(101, 101.8, 101.0, 101.7)]  # +1.65 >= 1.5 x 1.05
        orders._trail_atr(trail, "AAA", self.pos, self.st, up)
        raised = self.st["stop"]
        self.assertGreater(raised, 99.0)
        self.assertTrue(self.st["trailing"])
        orders._trail_atr(trail, "AAA", self.pos, self.st, up + [bar(101.7, 101.7, 100.0, 100.1)])
        self.assertEqual(self.st["stop"], raised)  # never loosened

    def test_take_profit_r_nets_two_r_after_costs(self):
        tp = next(b for b in self.profile.exit if b.type == "take_profit_r")
        ctx = ExitContext(None, self.profile, "AAA", self.pos, self.st, None,
                          dt.datetime(2025, 6, 2, 11, 0, tzinfo=ET))
        level = net_exit_price(100.05, 20, 2.0 * 20 * 1.05, self.profile.limits.costs)
        ctx._price, ctx._priced = round(level - 0.01, 2), True
        self.assertIsNone(tp.check(ctx))
        ctx._price = level
        self.assertIn("2R", tp.check(ctx))
        self.assertEqual(self.st["exit_floor"], level)

    def test_daily_target_halt_keeps_exit_orders_only_when_configured(self):
        guard = NS(target_hit=True, limits=NS(daily_target_action="halt_new_entries"))
        self.assertEqual(halt_roles(guard, was_target=False), ("entry",))
        guard.limits.daily_target_action = "flatten"
        self.assertEqual(halt_roles(guard, was_target=False), ("entry", "exit"))
        loss = NS(target_hit=False, limits=NS(daily_target_action="halt_new_entries"))
        self.assertEqual(halt_roles(loss, was_target=False), ("entry", "exit"))


class SimulatorTest(unittest.TestCase):
    LOSS = [N, N, (105.0, 105.1, 103.0, 103.2)]
    RUN_UP = [N, N, (105.5, 108.1, 105.4, 108.0), (108.0, 110.0, 107.9, 109.8),
              (109.8, 110.0, 109.7, 109.9)]

    def sim(self, after, symbols=("AAA",), prof=None, cash=5000.0, **scenario):
        return F.simulate(F.scenario(symbols=symbols, after={"AAA": after}, **scenario),
                          symbols=symbols, prof=prof or F.profile(O), c=F.cfg(starting_capital=cash))

    def test_after_a_loss_the_next_entry_is_still_taken(self):
        r = self.sim(self.LOSS, symbols=("AAA", "BBB"), breakout={"BBB": 18})
        self.assertEqual([t["symbol"] for t in r.trades], ["AAA", "BBB"])
        dyn = self.sim(self.LOSS, symbols=("AAA", "BBB"), breakout={"BBB": 18},
                       prof=F.profile("trend_join_dynamic"))
        self.assertEqual([t["symbol"] for t in dyn.trades], ["AAA"])  # the defect, kept there

    def test_two_r_take_profit(self):
        t = self.sim(self.RUN_UP).trades[0]
        self.assertEqual(t["exit_reason"], "take profit")
        self.assertGreater(t["net_pnl"], 0)

    def test_daily_target_does_not_override_the_trade_exit(self):
        """A 20 USD daily target latches on the way up: halt_new_entries lets the 2R
        take profit close it; flatten would close it at the latch."""
        halt = self.sim(self.RUN_UP, prof=F.profile(O, daily_profit_target_usd=20.0,
                                                    daily_target_action="halt_new_entries")).trades[0]
        self.assertEqual(halt["exit_reason"], "take profit")
        flat = self.sim(self.RUN_UP, prof=F.profile(O, daily_profit_target_usd=20.0,
                                                    daily_target_action="flatten")).trades[0]
        self.assertEqual(flat["exit_reason"], "daily target close")

    def test_one_sell_per_exit(self):
        r = self.sim(self.RUN_UP)
        sells = [f for f in r.fills if f["side"] == "SELL"]
        self.assertEqual(sum(f["quantity"] for f in sells), r.trades[0]["quantity"])

    def test_exposure_stays_within_95_percent(self):
        r = self.sim([N], symbols=("AAA", "BBB"), scale={"BBB": 0.5})
        for t in r.trades:
            self.assertLessEqual(t["quantity"] * t["entry_price"], 5000.0 * 0.95)


if __name__ == "__main__":
    unittest.main()
