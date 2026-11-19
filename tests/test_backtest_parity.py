"""Backtest/live parity for the daily profit target (F1) and the capital_usd cap (F2).

SYNTHETIC scenarios (tests/backtest_fixtures.py): AAA enters at the 10:10 open
(~105.55 incl. fee, 283 shares on the scenario risk section) and is otherwise
force-closed at 15:51. Run: python -m pytest tests/test_backtest_parity.py
"""
import os

os.environ["PAPERBOT_NOTIFY"] = "off"

import datetime as dt
import unittest

import backtest_fixtures as F

from paperbot.backtesting.data import MarketData
from paperbot.backtesting.engine import SimOrder, SimPosition, Simulator
from paperbot.core.risk import OrderIntent, RiskGuard

N = (105.5, 105.6, 105.4, 105.5)  # a quiet bar
UP = (105.5, 106.6, 105.4, 106.5)  # 283 x ~0.95 = ~ +270 USD open P&L at its close


def by(rows, **kw):
    return [r for r in rows if all(r.get(k) == v for k, v in kw.items())]


def et(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text)


class TargetParityTest(unittest.TestCase):
    def test_target_crossing_closes_the_position_like_live(self):
        """Open P&L passes +100 at the 10:15 close: the guard latches, decide() gets
        target_hit and the position is closed by the daily-target close, not at 15:51."""
        r = F.simulate(F.scenario(after={"AAA": [N, N, UP]}),
                       prof=F.profile(daily_profit_target_usd=100.0))
        t = r.trades[0]
        self.assertEqual(t["exit_reason"], "daily target close")
        self.assertLess(et(t["exit_time_et"]).time(), dt.time(11, 0))
        self.assertTrue(r.daily[0]["halted"])
        self.assertEqual(sum(f["quantity"] for f in by(r.fills, side="SELL")),
                         sum(f["quantity"] for f in by(r.fills, side="BUY")))

    def test_without_a_target_the_same_day_is_force_closed(self):
        r = F.simulate(F.scenario(after={"AAA": [N, N, UP]}))
        self.assertEqual(r.trades[0]["exit_reason"], "force close")

    def test_target_latch_blocks_later_entries_the_same_day(self):
        """BBB breaks out at 11:00, after the target latched at 10:15: never entered."""
        r = F.simulate(F.scenario(symbols=("AAA", "BBB"), after={"AAA": [N, N, UP]},
                                  breakout={"BBB": 18}),
                       symbols=("AAA", "BBB"), prof=F.profile(daily_profit_target_usd=100.0))
        self.assertEqual([t["symbol"] for t in r.trades], ["AAA"])
        self.assertFalse(by(r.fills, symbol="BBB"))

    def test_partly_filled_entry_is_cancelled_and_only_filled_shares_are_sold(self):
        """10:10 bar volume 1,000 -> 100 of 283 shares fill; the 10:15 bar (volume 10 -> 1
        share) closes 107.50, so ~ +197 USD open P&L latches the target: the rest of the
        BUY is cancelled by the halt and the target close sells exactly what was bought."""
        after = [N, (105.5, 105.6, 105.4, 105.5, 1000), (105.5, 107.6, 105.4, 107.5, 10)]
        r = F.simulate(F.scenario(after={"AAA": after}),
                       prof=F.profile(daily_profit_target_usd=100.0))
        bought = sum(f["quantity"] for f in by(r.fills, side="BUY"))
        self.assertLess(bought, 283)
        self.assertEqual(sum(f["quantity"] for f in by(r.fills, side="SELL")), bought)
        self.assertEqual(r.trades[0]["exit_reason"], "daily target close")
        entry = by(r.orders, kind="entry")[0]
        self.assertNotEqual(entry["status"], "working")


class CapitalParityTest(unittest.TestCase):
    def sim(self, **risk) -> Simulator:
        prof = F.profile(**risk)
        data = MarketData(F.scenario(symbols=("AAA", "BBB")), None, bar="5m")
        data.load_daily(["AAA", "BBB"], F.TRADE_DAY - dt.timedelta(days=500), F.TRADE_DAY)
        return Simulator(prof, data, F.cfg(), ["AAA", "BBB"], F.TRADE_DAY, F.TRADE_DAY)

    def add(self, sim, filled: int):
        """AAA held: 20 shares at cost 2,000 (avg 100); BBB BUY 30 @ 50, `filled` filled."""
        sim.positions["AAA"] = SimPosition("AAA", 1, qty=20, cost=2000.0)
        placed = dt.datetime.combine(F.TRADE_DAY, dt.time(10, 0), F.ET)
        buy = SimOrder(7, "BBB", "entry", "BUY", 30, "paperbot:entry", placed, limit=50.0)
        buy.filled = filled
        sim.orders.append(buy)

    def test_account_counts_positions_and_unfilled_working_buys(self):
        sim = self.sim(capital_usd=5000.0)
        self.add(sim, filled=10)  # 20 of 30 still working
        self.assertAlmostEqual(sim._account().deployed_usd, 2000.0 + 20 * 50.0)

    def test_no_capital_cap_leaves_deployed_at_zero(self):
        sim = self.sim()
        self.add(sim, filled=0)
        self.assertEqual(sim._account().deployed_usd, 0.0)

    def test_guard_refuses_an_entry_above_the_capital_left(self):
        """5,000 - (2,000 + 1,500) = 1,500 left: a 2,000 USD BUY is refused by the guard
        itself, whatever the (large) simulated cash says."""
        sim = self.sim(capital_usd=5000.0, max_position_size_pct_of_portfolio=100.0,
                       max_risk_per_trade_pct=100.0, max_commission_pct_of_risk=100.0)
        self.add(sim, filled=0)
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            guard = RiskGuard(sim.profile.limits, Path(tmp) / "s.json")
            intent = OrderIntent("CCC", "BUY", 20, 100.0, stop_price=99.0)
            problems = guard.check(intent, 0, 0.0, sim._account())
        self.assertTrue(any("capital left 1500.00" in p for p in problems), problems)

    def test_simulated_exposure_never_exceeds_capital(self):
        """Both symbols break out together; position caps lifted so only capital_usd
        binds: the cost of everything bought stays within 5,000."""
        r = F.simulate(F.scenario(symbols=("AAA", "BBB"), scale={"BBB": 0.5}),
                       symbols=("AAA", "BBB"),
                       prof=F.profile(capital_usd=5000.0, max_position_size_pct_of_portfolio=100.0,
                                      max_risk_per_trade_pct=100.0,
                                      max_commission_pct_of_risk=100.0))
        cost = sum(f["quantity"] * f["price"] for f in by(r.fills, side="BUY"))
        self.assertGreater(cost, 0)
        self.assertLessEqual(cost, 5000.0)


class SkipTelemetryTest(unittest.TestCase):
    def test_commission_filter_skips_are_counted_and_recorded(self):
        """A 0.01% commission limit drops every passing signal in sizing: no trade, and
        the reason is in the funnel and in one entry_skipped event per symbol/day."""
        r = F.simulate(F.scenario(), prof=F.profile(max_commission_pct_of_risk=0.01))
        self.assertEqual(r.trades, [])
        key = "skipped: commission > max % of trade risk R"
        self.assertGreaterEqual(r.funnel.get(key, 0), 1)
        events = [e for e in r.events if e["event"] == "entry_skipped"]
        self.assertEqual([(e["symbol"], e["reason"]) for e in events],
                         [("AAA", "commission > max % of trade risk R")])
        self.assertIn("commission", events[0]["detail"])

    def test_capital_left_too_small_is_recorded(self):
        """AAA uses 47 x ~105.7 = ~4,968 of the 5,000 (position caps lifted); BBB's later
        breakout gets ~32 USD of capital left, below one share: recorded, not dropped."""
        r = F.simulate(F.scenario(symbols=("AAA", "BBB"), breakout={"BBB": 18}),
                       symbols=("AAA", "BBB"),
                       prof=F.profile(capital_usd=5000.0, max_position_size_pct_of_portfolio=100.0,
                                      max_risk_per_trade_pct=100.0,
                                      max_commission_pct_of_risk=100.0, max_order_value=4990.0))
        self.assertEqual([t["symbol"] for t in r.trades], ["AAA"])
        self.assertEqual(r.funnel.get("skipped: below 1 share (order caps / buying power)"), 1)
        events = [e for e in r.events if e["event"] == "entry_skipped"]
        self.assertEqual([e["symbol"] for e in events], ["BBB"])

    def test_skip_categories(self):
        from paperbot.backtesting.engine import skip_category
        self.assertEqual(skip_category("1 share at 412.00 exceeds the order caps or buying "
                                       "power 300.00"),
                         "below 1 share (order caps / buying power)")
        self.assertEqual(skip_category("no live quote to price the entry"), "no live quote")


if __name__ == "__main__":
    unittest.main()
