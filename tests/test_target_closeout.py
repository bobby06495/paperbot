"""Controlled case for the daily profit target close-out (daily_target_action "flatten",
trend_join_optimized): realised net crosses 100 USD while a position, its protective
stop and a pending BUY are open.

Checked here, offline with a fake IBKR connection (no orders reach IBKR):
  1. the latch cancels the pending BUY and the bot's own exits, never the protective stop;
  2. no new entries while latched; every share is closed by a SELL in the stop's OCA group;
  3. a partial exit fill: only the remaining shares are sold, never more than held;
  4. a rejected exit: the close is sent again and the stop stays;
  5. a restart: the latch survives the same day, resets the next session, and closing resumes;
  6. the day ends only when the strategy owns nothing AND IBKR shows no working order.

Not checked here (needs IBKR paper evidence): that IBKR's ocaType 2 really shrinks the
stop on a partial SELL fill, real rejections, and real disconnects.
Run: python -m pytest tests/test_target_closeout.py -v
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"  # tests must never send real notifications

import datetime as dt
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from paperbot.core import engine as bot
from paperbot.core import profile as profiles
from paperbot.core.common import ET
from paperbot.core.risk import CancelRequest, OrderIntent, RiskGuard
from paperbot.strategies import rule_strategy as strategy

from test_daily_target import LIMITS
from test_strategy import FakeIB, StrategyTestBase

KEY = "trend_join_optimized"
REF = f"paperbot:{KEY}"
ENTRY, STOP, EXIT = f"{REF}:entry", f"{REF}:stop", f"{REF}:exit"
MONDAY = dt.date(2026, 10, 19)
NOW = dt.datetime.combine(MONDAY, dt.time(11, 0, 5), ET)
FLATTEN = replace(LIMITS, daily_target_action="flatten")


def order(ref, oid, qty, action="SELL", aux=0.0, filled=0, done=False, oca="", age_s=0.0,
          symbol="AAPL", status="Submitted"):
    sent = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age_s)
    return NS(order=NS(orderRef=ref, orderId=oid, totalQuantity=qty, auxPrice=aux, lmtPrice=100.0,
                       action=action, ocaGroup=oca),
              contract=NS(symbol=symbol), orderStatus=NS(filled=filled, status=status),
              log=[NS(time=sent)], isDone=lambda: done)


def sells(reqs):
    return [r for r in reqs if isinstance(r, OrderIntent) and r.action == "SELL"]


def buys(reqs):
    return [r for r in reqs if isinstance(r, OrderIntent) and r.action == "BUY"]


class CancelIB:
    """openTrades + cancelOrder only: what update_guard()/cancel_working() touch."""

    def __init__(self, trades):
        self.trades, self.cancelled = trades, []

    def openTrades(self):
        return self.trades

    def cancelOrder(self, o):
        self.cancelled.append(o.orderId)


class LatchTest(unittest.TestCase):
    """1. Crossing 100 USD realised net latches the day and cancels entries/exits only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "risk_state.json"
        self.today = MONDAY
        self.patches = [mock.patch.object(bot, "journal", lambda *a, **k: None),
                        mock.patch.object(bot, "notify", lambda *a, **k: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def guard(self):
        return RiskGuard(FLATTEN, self.path, today=lambda: self.today)

    def book(self):
        return [order(ENTRY, 11, 20, action="BUY"),                  # pending BUY (other symbol)
                order(STOP, 12, 9, aux=95.0, oca="paperbot:AAPL:1"),  # protective stop
                order(EXIT, 13, 9)]                                   # the position's own exit

    def test_crossing_cancels_pending_buy_and_exit_but_keeps_the_stop(self):
        guard, ib = self.guard(), CancelIB(self.book())
        bot.update_guard(ib, guard, 99.99)
        self.assertFalse(bot.target_hit(guard))
        self.assertEqual(ib.cancelled, [])
        bot.update_guard(ib, guard, 100.00)
        self.assertTrue(bot.target_hit(guard))
        self.assertEqual(sorted(ib.cancelled), [11, 13])  # BUY and exit; stop 12 stays

    def test_cancels_happen_once_not_every_pass(self):
        guard, ib = self.guard(), CancelIB(self.book())
        bot.update_guard(ib, guard, 120.0)
        bot.update_guard(ib, guard, 130.0)
        self.assertEqual(sorted(ib.cancelled), [11, 13])

    def test_falling_back_below_100_keeps_the_latch(self):
        guard = self.guard()
        bot.update_guard(CancelIB([]), guard, 101.0)
        bot.update_guard(CancelIB([]), guard, 60.0)  # closing at a loss after the latch
        self.assertTrue(bot.target_hit(guard))

    def test_restart_same_day_keeps_the_latch_next_session_resets(self):
        bot.update_guard(CancelIB([]), self.guard(), 100.0)
        self.assertTrue(bot.target_hit(self.guard()))      # new process, same session
        self.today = MONDAY + dt.timedelta(days=1)
        self.assertFalse(bot.target_hit(self.guard()))     # next trading session

    def test_entries_blocked_while_latched(self):
        guard = self.guard()
        bot.update_guard(CancelIB([]), guard, 100.0)
        self.assertTrue(guard.halted)
        self.assertIn("daily profit target 100.00 reached", guard.halt_reason)


class CloseOutTest(StrategyTestBase):
    """2-5. decide(target_hit=True) for trend_join_optimized, mid-session."""

    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(strategy, "ACTIVE", KEY),
                  mock.patch.object(strategy, "_find_entries",
                                    side_effect=AssertionError("entry scan while latched"))):
            p.start()
            self.patches.append(p)
        self.assertEqual(profiles.load(KEY).limits.daily_target_action, "flatten")

    def decide(self, ib, now=NOW):
        with mock.patch.object(strategy, "_now", lambda: now):
            return strategy.decide(ib, "DU1", target_hit=True)

    def test_every_share_is_sold_in_the_stops_oca_group_and_the_stop_stays(self):
        self.own()
        ib = FakeIB(9, [order(STOP, 12, 9, aux=95.0, oca="paperbot:AAPL:1")], 101.0, NOW)
        reqs = self.decide(ib)
        self.assertFalse(any(isinstance(r, CancelRequest) and r.order_id == 12 for r in reqs))
        self.assertEqual([(s.quantity, s.oca_group, s.closing) for s in sells(reqs)],
                         [(9, "paperbot:AAPL:1", True)])
        self.assertIn("daily target", sells(reqs)[0].reason)
        self.assertEqual(buys(reqs), [])

    def test_pending_buy_left_at_ibkr_is_cancelled_by_the_close(self):
        self.own()
        trades = [order(STOP, 12, 9, aux=95.0, oca="g1"), order(ENTRY, 11, 5, action="BUY")]
        reqs = self.decide(FakeIB(9, trades, 101.0, NOW))
        self.assertIn(11, [r.order_id for r in reqs if isinstance(r, CancelRequest)])
        self.assertEqual(buys(reqs), [])

    def test_partial_exit_fill_sells_only_what_is_left(self):
        """5 of 9 sold; IBKR now shows 4. The stale part-filled SELL is replaced by a SELL
        for the 4 held, never 9: working + new SELLs never exceed the position."""
        self.own(force_attempts=1)
        trades = [order(STOP, 12, 4, aux=95.0, oca="g1"),
                  order(EXIT, 13, 9, filled=5, oca="g1", age_s=120)]
        reqs = self.decide(FakeIB(4, trades, 101.0, NOW))
        self.assertIn(13, [r.order_id for r in reqs if isinstance(r, CancelRequest)])
        self.assertEqual([s.quantity for s in sells(reqs)], [4])
        self.assertFalse(any(isinstance(r, CancelRequest) and r.order_id == 12 for r in reqs))

    def test_fresh_part_filled_exit_is_left_working(self):
        self.own(force_attempts=1)
        trades = [order(STOP, 12, 4, aux=95.0, oca="g1"),
                  order(EXIT, 13, 9, filled=5, oca="g1", age_s=5)]
        self.assertEqual(sells(self.decide(FakeIB(4, trades, 101.0, NOW))), [])

    def test_rejected_exit_is_sent_again_and_the_stop_stays(self):
        """IBKR rejected the closing SELL (isDone, so not working): the next pass sends a
        new one, wider (attempt 2), and does not touch the stop."""
        self.own(force_attempts=1)
        trades = [order(STOP, 12, 9, aux=95.0, oca="g1"),
                  order(EXIT, 13, 9, done=True, status="Inactive")]
        reqs = self.decide(FakeIB(9, trades, 101.0, NOW))
        self.assertEqual([(s.quantity, s.oca_group) for s in sells(reqs)], [(9, "g1")])
        self.assertIn("attempt 2", sells(reqs)[0].reason)
        self.assertFalse(any(isinstance(r, CancelRequest) and r.order_id == 12 for r in reqs))

    def test_after_restart_closing_resumes_from_ibkr_state(self):
        """A new process with the latch on and IBKR still holding: same close, no entry."""
        self.own(force_attempts=2)
        strategy._profile = None
        reqs = self.decide(FakeIB(9, [order(STOP, 12, 9, aux=95.0, oca="g1")], 101.0, NOW))
        self.assertEqual([s.quantity for s in sells(reqs)], [9])
        self.assertEqual(buys(reqs), [])


class DayDoneTest(StrategyTestBase):
    """6. The session ends only when nothing is owned by state AND at IBKR."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(strategy, "ACTIVE", KEY)
        p.start()
        self.patches.append(p)
        self.guard = NS(target_hit=True)

    def test_not_done_while_a_position_is_in_state(self):
        self.own()
        self.assertFalse(bot.day_done(self.guard, CancelIB([])))

    def test_not_done_while_a_stop_is_still_working_at_ibkr(self):
        self.assertFalse(bot.day_done(self.guard, CancelIB([order(STOP, 12, 4, aux=95.0)])))

    def test_not_done_while_a_closing_sell_is_still_working(self):
        self.assertFalse(bot.day_done(self.guard, CancelIB([order(EXIT, 13, 4)])))

    def test_done_when_flat_with_nothing_working(self):
        self.assertTrue(bot.day_done(self.guard, CancelIB([])))

    def test_never_done_without_the_latch(self):
        self.assertFalse(bot.day_done(NS(target_hit=False), CancelIB([])))


if __name__ == "__main__":
    unittest.main()
