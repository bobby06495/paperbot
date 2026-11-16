"""Fixes from the 2026-11-16 Trend Join Long audit:

1. the force close falls back to a market SELL (attempt 4, or 4 min past force_close_et),
2. an intraday position left over from an earlier day is closed from 09:35 ET,
3. a partly filled BUY is not counted twice against capital_usd (test_daily_target.py),
4. the bot's own exits never count against max_open_orders.
Run: python -m unittest discover -s tests -p test_audit_fixes.py -v
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import backtest_fixtures as F

from paperbot.backtesting.engine import exit_label
from paperbot.core import engine as bot
from paperbot.core.common import ET
from paperbot.core.risk import OrderIntent, RiskGuard, StopUpdate
from paperbot.strategies import rule_strategy as strategy
from test_daily_target import LIMITS
from test_strategy import REF_ENTRY, REF_EXIT, REF_STOP, FakeIB, StrategyTestBase, trade

MONDAY = dt.date(2026, 10, 19)


def at(hh, mm, ss=0, day=MONDAY):
    return dt.datetime.combine(day, dt.time(hh, mm, ss), ET)


def sells(reqs):
    return [r for r in reqs if isinstance(r, OrderIntent) and r.action == "SELL"]


class MarketFallbackTest(StrategyTestBase):
    def close(self, now, attempts=0):
        self.own(force_attempts=attempts)
        ib = FakeIB(9, [trade(REF_STOP, 5, 9, 95.0, oca="g1")], 101.0, now)
        return sells(self.decide(ib, now))[-1]

    def test_first_attempts_are_limits(self):
        sell = self.close(at(15, 52), attempts=0)
        self.assertIsNotNone(sell.limit_price)
        self.assertFalse(sell.market_fallback)

    def test_fourth_attempt_is_a_market_sell_in_the_stops_oca_group(self):
        sell = self.close(at(15, 53), attempts=3)
        self.assertIsNone(sell.limit_price)
        self.assertTrue(sell.market_fallback and sell.closing)
        self.assertEqual((sell.quantity, sell.oca_group), (9, "g1"))
        self.assertIn("force close (attempt 4), market", sell.reason)

    def test_market_sell_from_1555_whatever_the_attempt(self):
        self.assertIsNone(self.close(at(15, 55), attempts=0).limit_price)
        self.assertIsNotNone(self.close(at(15, 54, 59), attempts=0).limit_price)

    def test_market_sell_needs_no_quote(self):
        self.own(force_attempts=3)
        ib = FakeIB(9, [trade(REF_STOP, 5, 9, 95.0, oca="g1")], 101.0, at(15, 53), quote=(0.0, 0.0))
        ib.reqHistoricalData = lambda *a, **k: []  # no price data at all
        self.assertIsNone(sells(self.decide(ib, at(15, 53)))[-1].limit_price)

    def test_daily_target_close_keeps_limits_until_attempt_4(self):
        now = at(11, 0)
        self.own(force_attempts=0)
        ib = FakeIB(9, [trade(REF_STOP, 5, 9, 95.0, oca="g1")], 101.0, now)
        with mock.patch.object(strategy, "_now", lambda: now):
            reqs = strategy.decide(ib, "DU1", target_hit=True)
        self.assertIsNotNone(sells(reqs)[-1].limit_price)

    def test_early_close_moves_the_market_time(self):
        """On a 13:00 close the force close runs from 12:51, so the market SELL from 12:55."""
        early = NS(day=MONDAY, open=dt.time(9, 30), close=dt.time(13, 0), kind="early_close",
                   reason="", trading=True, is_open=lambda now: dt.time(9, 30) <= now.time() < dt.time(13, 0),
                   describe=lambda: "early close")
        with mock.patch.object(strategy, "session_for", lambda now: early):
            self.assertIsNotNone(self.close(at(12, 52)).limit_price)
            self.assertIsNone(self.close(at(12, 55)).limit_price)


class GuardMarketTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.guard = RiskGuard(LIMITS, Path(self.tmp.name) / "s.json")
        self.account = bot.AccountState(5000.0, {"AAPL": 9.0}, set(), buying_power=5000.0)

    def tearDown(self):
        self.tmp.cleanup()

    def problems(self, intent):
        return self.guard.check(intent, 0, 0.0, self.account)

    def test_market_buy_still_blocked(self):
        buy = OrderIntent("AAPL", "BUY", 1, None, stop_price=95.0, market_fallback=True)
        self.assertIn("market orders not allowed (limit_orders_only)", self.problems(buy))

    def test_closing_market_sell_needs_the_fallback_flag(self):
        plain = OrderIntent("AAPL", "SELL", 9, None, closing=True)
        self.assertIn("market orders not allowed (limit_orders_only)", self.problems(plain))
        fallback = OrderIntent("AAPL", "SELL", 9, None, closing=True, market_fallback=True)
        self.assertEqual(self.problems(fallback), [])

    def test_fallback_sell_still_cannot_exceed_the_position(self):
        big = OrderIntent("AAPL", "SELL", 10, None, closing=True, market_fallback=True)
        self.assertTrue(self.problems(big))


class CarryOverTest(StrategyTestBase):
    def run_at(self, now, opened, trades=None):
        self.own(opened_at=opened)
        ib = FakeIB(9, trades if trades is not None else [trade(REF_STOP, 5, 9, 95.0, oca="g1")],
                    101.0, now)
        return self.decide(ib, now)

    def test_closed_from_0935_on_the_next_day(self):
        self.assertEqual(sells(self.run_at(at(9, 34), "2026-10-16")), [])
        reqs = self.run_at(at(9, 35, 3), "2026-10-16")
        sell = sells(reqs)[-1]
        self.assertEqual((sell.quantity, sell.oca_group, sell.closing), (9, "g1", True))
        self.assertTrue(sell.reason.startswith("carry-over (attempt 1)"))
        self.assertFalse(any(isinstance(r, StopUpdate) for r in reqs))  # stop kept, none added

    def test_todays_position_is_left_to_the_normal_flow(self):
        self.assertEqual(sells(self.run_at(at(10, 0), MONDAY.isoformat())), [])

    def test_unknown_open_date_is_left_alone(self):
        self.assertEqual(sells(self.run_at(at(10, 0), None)), [])

    def test_carry_over_gets_no_partial_profit(self):
        """A carried position far above its partial target is closed, not part-sold."""
        self.own(opened_at="2026-10-16")
        now = at(10, 0)
        ib = FakeIB(9, [trade(REF_STOP, 5, 9, 95.0, oca="g1")], 140.0, now)
        out = sells(self.decide(ib, now))
        self.assertEqual([s.quantity for s in out], [9])
        self.assertTrue(out[0].reason.startswith("carry-over"))

    def test_carry_over_escalates_to_market(self):
        self.own(opened_at="2026-10-16", force_attempts=3)
        ib = FakeIB(9, [trade(REF_STOP, 5, 9, 95.0, oca="g1")], 101.0, at(9, 40))
        self.assertIsNone(sells(self.decide(ib, at(9, 40)))[-1].limit_price)

    def test_exit_label(self):
        self.assertEqual(exit_label("carry-over (attempt 2), market"), "carry-over close")
        self.assertEqual(exit_label("daily target (attempt 1)"), "daily target close")


class OpenOrderCountTest(unittest.TestCase):
    def count_seen_by_guard(self, refs):
        guard = mock.Mock()
        guard.check.return_value = ["stop here"]
        ib = mock.Mock()
        ib.reqAllOpenOrders.return_value = [NS(order=NS(orderRef=r)) for r in refs]
        intent = OrderIntent("AAPL", "BUY", 1, 100.0, stop_price=95.0)
        with mock.patch.object(bot, "account_state", return_value=None), \
                mock.patch.object(bot, "journal"), \
                mock.patch.object(bot.runstate, "refuse_if_backtest"):
            bot.handle_intent(ib, guard, {}, "DU1", intent, 0.0, submit=False)
        return guard.check.call_args[0][1]

    def test_exits_and_stops_do_not_count(self):
        self.assertEqual(self.count_seen_by_guard([REF_EXIT, REF_EXIT, REF_STOP, REF_STOP]), 0)

    def test_entries_and_manual_orders_count(self):
        self.assertEqual(self.count_seen_by_guard([REF_ENTRY, "manual", REF_EXIT]), 2)


class SimulatorMarketFallbackTest(unittest.TestCase):
    def test_missed_limit_close_is_filled_by_the_1555_market_sell(self):
        """The 15:55 bar opens and trades below the 15:51 limit SELL (from the 15:45 close
        105.50), so it misses; the 15:55:03 pass replaces it with a market SELL, filled at
        that bar's close 104.90 less 4 bps. Before the fix it was held overnight."""
        p = F.scenario()
        bars = p._intraday["AAA"][F.TRADE_DAY]
        last = bars[-1]
        bars[-1] = F.Bar(last.date, 105.0, 105.1, 104.8, 104.9, 3000)
        r = F.simulate(p)
        self.assertEqual(r.open_trades, [])
        t = r.trades[0]
        self.assertEqual(t["exit_reason"], "force close")
        self.assertAlmostEqual(t["exit_price"], round(104.9 * 0.9996, 4), places=4)
        market = [o for o in r.orders if o["kind"] == "exit" and o["limit_price"] == ""]
        self.assertEqual(len(market), 1)
        self.assertEqual(market[0]["status"], "filled")


if __name__ == "__main__":
    unittest.main()
