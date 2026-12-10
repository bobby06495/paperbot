"""The rules.json-driven dynamic exit model (strategies.trend_join_dynamic): per-trade
net profit target -> mapped investment, net-USD take profit, fee-adjusted breakeven,
reversal exit, and how they interact with the daily limits.

Unit tests use the live rules.json profile; simulator tests use SYNTHETIC bars
(tests/backtest_fixtures.py): AAA enters at the 10:10 open (105.5422 incl. 4 bps)
with 47 shares (floor(5,000 / limit 105.74)), avgCost ~105.56 incl. the $1 fee.
Run: python -m pytest tests/test_dynamic_exit.py
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"

import copy
import dataclasses
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import backtest_fixtures as F

from paperbot import paths
from paperbot.blocks.context import ExitContext
from paperbot.core import orders
from paperbot.core import profile as profiles
from paperbot.core.common import ET
from paperbot.core.risk import ConfigError, CostModel, RiskGuard, round_trip_commission
from paperbot.core.sizing import net_exit_price, net_profit_at, size_entry

D = "trend_join_dynamic"
LIMITS = {"limits": {"allowed_symbols": ["*"], "limit_orders_only": True}}
N = (105.5, 105.6, 105.4, 105.5)  # a quiet bar
TIERED = {"commission_per_share": 0.0035, "commission_min_usd": 0.35,
          "commission_max_pct_of_value": 1.0, "fees_per_share": 0.0035, "exit_slippage_bps": 4.0}


def load(**risk):
    """The live trend_join_dynamic profile with some risk keys changed (None = removed)."""
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    section = rules["strategies"][D]["risk"]
    for k, v in risk.items():
        if v is None:
            section.pop(k, None)
        else:
            section[k] = v
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rules.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        return profiles.load(D, path, LIMITS)


def by(rows, **kw):
    return [r for r in rows if all(r.get(k) == v for k, v in kw.items())]


class ConfigTest(unittest.TestCase):
    def test_live_profile_maps_100_to_5000(self):
        lim = profiles.load(D, config=LIMITS).limits
        self.assertEqual((lim.trade_profit_target_usd, lim.mapped_investment()), (100.0, 5000.0))
        self.assertEqual((lim.capital_usd, lim.daily_profit_target_usd, lim.max_daily_loss),
                         (5000.0, 100.0, 50.0))

    def test_changing_the_target_selects_its_investment(self):
        self.assertEqual(load(trade_profit_target_usd=200).limits.mapped_investment(), 10000.0)
        self.assertEqual(load(trade_profit_target_usd=300).limits.mapped_investment(), 15000.0)

    def test_missing_mapping_is_refused_never_interpolated(self):
        with self.assertRaisesRegex(ConfigError, "no mapping.*never interpolated"):
            load(trade_profit_target_usd=150)

    def test_incomplete_configurations_are_refused(self):
        with self.assertRaisesRegex(ConfigError, "needs investment_by_trade_target_usd"):
            load(investment_by_trade_target_usd=None)
        with self.assertRaisesRegex(ConfigError, "needs a costs object"):
            load(costs=None)
        with self.assertRaisesRegex(ConfigError, "trade_profit_target_usd is not"):
            load(trade_profit_target_usd=None)
        with self.assertRaisesRegex(ConfigError, "greater than 0"):
            load(investment_by_trade_target_usd={"100": 0})
        with self.assertRaisesRegex(ConfigError, "missing"):
            load(costs={"commission_per_share": 0.005})

    def test_other_strategies_keep_the_fixed_commission(self):
        lim = profiles.load("trend_join_long", config=LIMITS).limits
        self.assertIsNone(lim.costs)
        self.assertEqual(round_trip_commission(47, 100.0, lim.costs), 2.0)


class SizingTest(unittest.TestCase):
    SIGNAL = {"stop": 49.75, "price": 50.0}

    def size(self, limits, net_liq=5000.0, buying_power=5000.0):
        with self.assertLogs("paperbot", "INFO") as logs:
            intent = size_entry("X", self.SIGNAL, limits, net_liq, buying_power, 50.0, "t")
            if intent is not None:
                import logging
                logging.getLogger("paperbot").info("sized")
        return intent, " ".join(logs.output)

    def test_mapped_investment_in_whole_shares_within_5000(self):
        intent, _ = self.size(profiles.load(D, config=LIMITS).limits)
        self.assertEqual(intent.quantity, 99)  # floor(5,000 / 50.10)
        self.assertLessEqual(intent.quantity * intent.limit_price, 5000.0)

    def test_higher_target_rejected_when_capital_is_insufficient(self):
        lim = load(trade_profit_target_usd=200).limits
        intent, text = self.size(lim)
        self.assertIsNone(intent)
        self.assertIn("mapped investment 10000 for trade target 200 exceeds the capital "
                      "allocation 5000", text)

    def test_capital_already_deployed_is_rejected_not_resized(self):
        intent, text = self.size(profiles.load(D, config=LIMITS).limits, buying_power=3000.0)
        self.assertIsNone(intent)
        self.assertIn("available capital / buying power allows 59", text)
        self.assertIn("not resized", text)

    def test_risk_cap_binding_is_rejected_not_resized(self):
        lim = dataclasses.replace(profiles.load(D, config=LIMITS).limits, max_risk_per_trade_pct=0.2)
        intent, text = self.size(lim)
        self.assertIsNone(intent)
        self.assertIn("max_risk_per_trade_pct allows", text)

    def test_never_sized_up_with_a_larger_account(self):
        """A large (paper) account still buys only the mapped 5,000."""
        lim = dataclasses.replace(profiles.load(D, config=LIMITS).limits, capital_usd=None,
                                  max_order_value=1e9)
        intent, _ = self.size(lim, net_liq=1e6, buying_power=4e6)
        self.assertEqual(intent.quantity, 99)

    def test_200_target_sizes_10000_only_with_configured_capital(self):
        lim = dataclasses.replace(load(trade_profit_target_usd=200).limits, capital_usd=10000.0,
                                  max_order_value=10000.0, max_quantity_per_order=5000)
        intent, _ = self.size(lim, net_liq=10000.0, buying_power=10000.0)
        self.assertEqual(intent.quantity, 199)  # floor(10,000 / 50.10)


class NetProfitTest(unittest.TestCase):
    FIXED = CostModel(0.005, 1.0, 1.0, 0.0, 4.0)

    def test_exit_level_nets_at_least_the_target_and_one_tick_less_does_not(self):
        for costs in (self.FIXED, CostModel(**TIERED)):
            for avg, qty, net in ((105.56, 47, 100.0), (50.02, 99, 100.0), (20.0, 250, 1.0)):
                with self.subTest(costs=costs, avg=avg):
                    level = net_exit_price(avg, qty, net, costs)
                    self.assertGreaterEqual(net_profit_at(avg, qty, level, costs), net)
                    self.assertLess(net_profit_at(avg, qty, round(level - 0.01, 2), costs), net)

    def test_costs_are_part_of_the_net(self):
        """47 shares at avg 105.56: +1.00/share before costs is 47 - 4 bps slippage - $1."""
        net = net_profit_at(105.56, 47, 106.56, self.FIXED)
        self.assertAlmostEqual(net, 47 * (106.56 * 0.9996 - 105.56) - 1.0, places=6)

    def test_tiered_per_order_cost(self):
        tiered = CostModel(**TIERED)
        self.assertAlmostEqual(tiered.per_order(47, 100.0), 0.35 + 0.0035 * 47)
        self.assertAlmostEqual(tiered.per_order(500, 100.0), 0.0035 * 500 + 0.0035 * 500)
        self.assertAlmostEqual(tiered.per_order(10, 2.0), 0.2 + 0.035)  # 1% of value cap


class ExitEngineTest(unittest.TestCase):
    def setUp(self):
        self.profile = profiles.load(D, config=LIMITS)
        self.pos = NS(position=47.0, avgCost=105.56, contract=NS(symbol="AAA", secType="STK"))
        self.st = {"initial_stop": 104.97, "stop": 104.97, "breakeven": False,
                   "partial_done": True, "opened_at": "2025-06-02T10:10:00-04:00"}
        self.be = self.profile.block("manage", "breakeven_net")

    def ctx(self, price):
        c = ExitContext(None, self.profile, "AAA", self.pos, self.st, dt.date(2025, 6, 2),
                        dt.datetime(2025, 6, 2, 11, 0, tzinfo=ET))
        c._price, c._priced = price, True
        return c

    def exit_block(self, name):
        return next(b for b in self.profile.exit if b.type == name)

    def test_breakeven_waits_for_the_activation_move_and_keeps_the_original_stop(self):
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.2)  # ~ +28 net
        self.assertFalse(self.st.get("be_active"))
        self.assertEqual(self.st["stop"], 104.97)

    def test_activation_raises_the_stop_to_the_min_net_profit_level_and_never_back(self):
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.6)  # ~ +46 net
        self.assertTrue(self.st["be_active"])
        level = self.st["be_price"]
        self.assertEqual(self.st["stop"], level)
        self.assertGreaterEqual(net_profit_at(105.56, 47, level, self.profile.limits.costs), 1.0)
        self.assertEqual(self.st["initial_stop"], 104.97)  # original stop preserved
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 105.0)
        self.assertEqual(self.st["stop"], level)  # a lower price never lowers it
        self.assertEqual(self.st["peak"], 106.6)

    def test_state_survives_a_restart(self):
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.6)
        self.st = json.loads(json.dumps(self.st))  # strategy_state.json round trip
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.3)
        self.assertEqual((self.st["peak"], self.st["stop"]), (106.6, self.st["be_price"]))

    def test_reversal_only_after_activation(self):
        reversal = self.exit_block("reversal_exit")
        self.st["peak"] = 106.6
        self.assertIsNone(reversal.check(self.ctx(106.0)))  # not activated: original stop rules
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.6)
        self.assertIsNone(reversal.check(self.ctx(106.3)))  # gave back < 50%
        reason = reversal.check(self.ctx(106.0))
        self.assertIn("reversal", reason)
        self.assertEqual(self.st["exit_floor"], self.st["be_price"])

    def test_reversal_below_the_min_profit_level_is_left_to_the_stop(self):
        orders._breakeven_net(self.profile, self.be, "AAA", self.pos, self.st, 106.6)
        self.assertIsNone(self.exit_block("reversal_exit").check(self.ctx(105.0)))

    def test_take_profit_fires_at_the_net_target_level(self):
        tp = self.exit_block("take_profit_net")
        level = net_exit_price(105.56, 47, 100.0, self.profile.limits.costs)
        self.assertIsNone(tp.check(self.ctx(round(level - 0.01, 2))))
        self.assertIn("take profit", tp.check(self.ctx(level)))
        self.assertEqual(self.st["exit_floor"], level)

    def test_a_net_profit_exit_is_never_priced_below_its_floor(self):
        stop = NS(order=NS(orderId=9, ocaGroup="OCA1", auxPrice=104.97, totalQuantity=47))
        w = orders.Working(stop=stop)
        with mock.patch.object(orders.md, "quote", return_value=(107.0, 107.02)):
            sell = orders._close_position(None, self.profile, "AAA", self.pos, self.st, w,
                                          None, "exit", "exit_attempts", "exit {attempt}",
                                          floor=107.75)[-1]
        self.assertEqual(sell.limit_price, 107.75)
        self.assertEqual(sell.oca_group, "OCA1")  # in the stop's OCA group: one fill only

    def test_an_emergency_close_is_never_held_back_by_a_floor(self):
        """Force close / daily target close pass no floor and fall back to a market SELL."""
        stop = NS(order=NS(orderId=9, ocaGroup="OCA1", auxPrice=104.97, totalQuantity=47))
        self.st["exit_floor"] = 107.75
        sell = orders._close_position(None, self.profile, "AAA", self.pos, self.st,
                                      orders.Working(stop=stop), None, "force close",
                                      "force_attempts", "force close {attempt}", market=True)[-1]
        self.assertIsNone(sell.limit_price)
        self.assertTrue(sell.market_fallback)


class SimulatorTest(unittest.TestCase):
    UP = [N, N, (105.5, 108.1, 105.4, 108.0), (108.0, 108.2, 107.9, 108.0)]

    def run_sim(self, after, symbols=("AAA",), prof=None, **scenario):
        return F.simulate(F.scenario(symbols=symbols, after={"AAA": after}, **scenario),
                          symbols=symbols, prof=prof or F.profile(D))

    def test_take_profit_exit_nets_the_target(self):
        """Daily target raised so it cannot pre-empt: the per-trade take profit closes."""
        r = self.run_sim(self.UP, prof=F.profile(D, daily_profit_target_usd=500.0))
        t = r.trades[0]
        self.assertEqual((t["exit_reason"], t["quantity"]), ("take profit", 47))
        self.assertGreaterEqual(t["net_pnl"], 100.0)

    def test_daily_target_preempts_the_trade_target_with_one_sell(self):
        """Both 100: the daily latch (on open P&L) closes first; one SELL, no duplicate."""
        r = self.run_sim(self.UP)
        self.assertEqual(r.trades[0]["exit_reason"], "daily target close")
        self.assertEqual(len(by(r.fills, side="SELL")), 1)
        self.assertGreaterEqual(r.trades[0]["net_pnl"], 100.0)

    def test_breakeven_then_reversal_exits_with_a_small_profit(self):
        after = [N, N, (105.5, 106.7, 105.4, 106.6), (106.6, 106.6, 105.95, 106.0),
                 (106.0, 106.0, 105.9, 105.95)]
        t = self.run_sim(after).trades[0]
        self.assertEqual(t["exit_reason"], "reversal exit")
        self.assertGreaterEqual(t["net_pnl"], 1.0)

    def test_gap_through_the_raised_stop_is_an_unavoidable_reported_loss(self):
        after = [N, N, (105.5, 106.7, 105.4, 106.6), (106.6, 106.6, 106.4, 106.5),
                 (104.0, 104.2, 103.8, 104.0)]
        t = self.run_sim(after).trades[0]
        self.assertEqual(t["exit_reason"], "min-net-profit stop")
        self.assertIn("gap_through_stop", t["warnings"])
        self.assertLess(t["net_pnl"], -50.0)  # zero loss is an objective, not a guarantee

    def test_partial_entry_fill_is_sold_exactly(self):
        after = [N, (105.5, 105.6, 105.4, 105.5, 200), (105.5, 105.6, 105.4, 105.5, 3000),
                 (105.5, 108.1, 105.4, 108.0), (108.0, 108.2, 107.9, 108.0)]
        r = self.run_sim(after)
        buys = [f["quantity"] for f in by(r.fills, side="BUY")]
        self.assertEqual(buys, [20, 27])
        self.assertEqual(sum(f["quantity"] for f in by(r.fills, side="SELL")), 47)

    def test_no_target_and_no_breakeven_is_force_closed(self):
        self.assertEqual(self.run_sim([N]).trades[0]["exit_reason"], "force close")

    def test_daily_loss_halts_later_entries(self):
        """The gap loss (~ -76) passes the 50 daily loss limit: BBB's 11:00 breakout is refused."""
        after = [N, N, (105.5, 106.7, 105.4, 106.6), (106.6, 106.6, 106.4, 106.5),
                 (104.0, 104.2, 103.8, 104.0)]
        r = self.run_sim(after, symbols=("AAA", "BBB"), breakout={"BBB": 18})
        self.assertEqual([t["symbol"] for t in r.trades], ["AAA"])
        self.assertTrue(r.daily[0]["halted"])

    def test_tiered_costs_drive_the_simulated_commission(self):
        r = self.run_sim([N], prof=F.profile(D, costs=TIERED))
        self.assertAlmostEqual(r.trades[0]["commission"], 2 * (0.35 + 0.0035 * 47), places=2)
        fixed = self.run_sim([N])
        self.assertAlmostEqual(fixed.trades[0]["commission"], 2.0, places=3)

    def test_one_position_at_a_time_within_the_capital(self):
        r = self.run_sim([N], symbols=("AAA", "BBB"), scale={"BBB": 0.5})
        self.assertEqual(len(r.trades), 1)
        self.assertLessEqual(r.trades[0]["quantity"] * r.trades[0]["entry_price"], 5000.0)


if __name__ == "__main__":
    unittest.main()
