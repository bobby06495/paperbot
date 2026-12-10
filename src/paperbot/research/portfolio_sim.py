"""Shared-capital replay: several strategies' simulated trades through ONE PortfolioController.

Each strategy is first simulated on its own (backtesting.engine, the real strategy code).
This replay then merges their completed trades in time order on the 5-minute grid and
lets the shared controller decide what the USD 5,000 portfolio could actually have taken:

  * an entry is approved, reduced (partial allocation: fewer shares) or rejected with a
    code (no cash, too many positions, strategy allocation cap, daily risk budget,
    target latched, loss halt);
  * open positions are marked at each 5-minute close (cached IBKR bars);
  * the daily controller compares the ESTIMATED net daily P&L (equity change less the
    estimated liquidation cost) with the thresholds: on the profit target it latches,
    cancels pending entries and liquidates every position at the NEXT bar's open less
    spread, slippage and commission (so the realized result can differ from the estimate);
    on the loss limit it halts entries and lets positions keep their own exits;
  * a reduced trade exits with the shares it holds at the strategy's simulated exit price.

Approximation (reported): the per-strategy simulations had their own guards and sizing; a
trade the shared portfolio truncates or shrinks would in reality have changed later
decisions of that strategy, which this replay cannot re-simulate.
"""
import datetime as dt
from pathlib import Path

from paperbot.backtesting.data import ET
from paperbot.core.portfolio import PortfolioConfig, PortfolioController
from paperbot.research.analytics import _f, bootstrap_ci, max_drawdown, read_csv

BAR = dt.timedelta(minutes=5)


def load_trades(run_dirs: dict[str, Path]) -> list[dict]:
    out = []
    for strategy, d in run_dirs.items():
        for t in read_csv(d / "trades.csv"):
            if t.get("status") != "closed" or not t["entry_time_et"] or not t["exit_time_et"]:
                continue
            out.append({"strategy": strategy, "symbol": t["symbol"],
                        "entry": dt.datetime.fromisoformat(t["entry_time_et"]),
                        "exit": dt.datetime.fromisoformat(t["exit_time_et"]),
                        "qty": int(_f(t["quantity"])), "entry_price": _f(t["entry_price"]),
                        "exit_price": _f(t["exit_price"]), "stop": _f(t["initial_stop"]),
                        "net": _f(t["net_pnl"])})
    return sorted(out, key=lambda t: (t["entry"], t["strategy"], t["symbol"]))


def replay(trades: list[dict], cfg: PortfolioConfig, provider, days: list[str],
           state_path: Path | None = None, restart_at: dt.time | None = None) -> dict:
    """The day-by-day result of the shared portfolio. With restart_at, the controller is
    rebuilt from its saved state at that time every day (simulated restart)."""
    ctl = PortfolioController(cfg, state_path)
    bars_cache: dict = {}

    def bar(symbol, start):
        day = start.date()
        if (symbol, day) not in bars_cache:
            got = provider.intraday(symbol, [day], "5m").get(day, [])
            bars_cache[(symbol, day)] = {b.date.astimezone(ET): b for b in got}
        return bars_cache[(symbol, day)].get(start)

    by_day: dict[str, list] = {}
    for t in trades:
        by_day.setdefault(t["entry"].date().isoformat(), []).append(t)
    rows, decisions, latches = [], [], []
    for day_s in days:
        day = dt.date.fromisoformat(day_s)
        ctl.start_session(day)
        start_equity = ctl.equity
        todays = by_day.get(day_s, [])
        held: dict[int, dict] = {}  # id(trade) -> {"qty", "trade"}
        open_ = dt.datetime.combine(day, dt.time(9, 30), ET)
        liquidate_next = False
        for k in range(78):
            t0 = open_ + k * BAR
            if restart_at is not None and t0.time() == restart_at and state_path is not None:
                ctl.save()
                ctl = PortfolioController(cfg, state_path)  # a fresh process reading the state
            if liquidate_next:
                prices = {}
                for h in held.values():
                    b = bar(h["trade"]["symbol"], t0)
                    prices[h["trade"]["symbol"]] = b.open if b else h["last"]
                realized = ctl.liquidate_all(prices, t0, "daily target liquidation")
                latches[-1]["realized_from_liquidation"] = round(realized, 2)
                latches[-1]["realized_day_after_liquidation"] = round(ctl.s["realized_today"], 2)
                held.clear()
                liquidate_next = False
            for key, h in list(held.items()):  # the strategy's own exit fills in this bar
                if h["trade"]["exit"] <= t0:
                    ctl.exit(h["trade"]["strategy"], h["trade"]["symbol"], h["qty"],
                             h["trade"]["exit_price"], t0, "strategy exit")
                    del held[key]
            for t in [t for t in todays if t["entry"] == t0]:
                d = ctl.request_entry(t["strategy"], t["symbol"], t["qty"], t["entry_price"],
                                      t["stop"], t0)
                decisions.append({"time": t0.isoformat(), "strategy": t["strategy"],
                                  "symbol": t["symbol"], "requested": t["qty"],
                                  "approved": d.quantity, "code": d.code})
                if d.approved:
                    ctl.fill_entry(d.order_id, d.quantity, t["entry_price"], t0)
                    held[id(t)] = {"qty": d.quantity, "trade": t, "last": t["entry_price"]}
                    if t["exit"] <= t0:  # exit inside the entry bar
                        ctl.exit(t["strategy"], t["symbol"], d.quantity, t["exit_price"], t0)
                        del held[id(t)]
            prices = {}
            for h in held.values():
                b = bar(h["trade"]["symbol"], t0)
                if b:
                    h["last"] = b.close
                    prices[h["trade"]["symbol"]] = b.close
            ctl.mark(prices, t0 + BAR)
            assert ctl.available_cash >= -1e-6, "shared capital overdrawn"
            actions = ctl.check_daily(t0 + BAR)
            if actions:
                latches.append({"date": day_s, **ctl.s["latch"]})
                if "liquidate_all" in actions and held:
                    liquidate_next = True
        if held:  # anything still open at the close leaves at its simulated exit price
            for h in held.values():
                ctl.exit(h["trade"]["strategy"], h["trade"]["symbol"], h["qty"],
                         h["trade"]["exit_price"], open_ + 78 * BAR, "end of day")
        rows.append({"date": day_s, "start_equity": round(start_equity, 2),
                     "end_equity": round(ctl.equity, 2), "pnl": round(ctl.equity - start_equity, 2),
                     "realized": round(ctl.s["realized_today"], 2),
                     "target_latched": ctl.s["target_latched"], "loss_latched": ctl.s["loss_latched"]})
    pnl = [r["pnl"] for r in rows]
    codes: dict[str, int] = {}
    for d in decisions:
        codes[d["code"]] = codes.get(d["code"], 0) + 1
    return {
        "sessions": len(rows), "starting_capital": cfg.capital_usd,
        "ending_equity": round(ctl.equity, 2), "net_pnl": round(ctl.equity - cfg.capital_usd, 2),
        "max_drawdown_usd": max_drawdown([cfg.capital_usd] + [r["end_equity"] for r in rows]),
        "daily_mean": round(sum(pnl) / len(pnl), 2) if pnl else None,
        "daily_mean_ci95": bootstrap_ci(pnl),
        "days_net_ge_100": sum(1 for p in pnl if p >= cfg.daily_profit_target_usd - 1e-9),
        "days_net_le_minus_50": sum(1 for p in pnl if p <= -cfg.max_daily_loss_usd + 1e-9),
        "target_latch_days": sum(1 for r in rows if r["target_latched"]),
        "loss_halt_days": sum(1 for r in rows if r["loss_latched"]),
        "decisions": codes, "latches": latches, "daily": rows,
        "entries_requested": len(decisions),
        "entries_taken": sum(1 for d in decisions if d["approved"] > 0),
    }
