"""Research metrics computed from a finished backtest run folder (trades.csv,
daily_performance.csv, metrics.json) plus the cached IBKR bars for excursions.

Everything here is deterministic (fixed bootstrap seed) and read-only. Definitions:

  net expectancy      mean net P&L per completed trade (after commission; spread and
                      slippage are already in the simulated fill prices)
  profit factor       sum of winning nets / |sum of losing nets|
  max drawdown        largest peak-to-trough fall of end-of-day equity (USD)
  MFE / MAE           best / worst price reached between the entry fill and the exit fill
                      (5-minute bar highs / lows), per trade in USD and in R
  cost re-costing     net_k = net + (1 - k) x (commission + spread + slippage): the same
                      trades with k-times the cost (a deliberately simple stress that
                      ignores trades a higher cost would have prevented)
  splits              sessions in time order: first 60% development, next 20% validation,
                      last 20% test; a trade counts in the segment of its exit date
  confidence interval 95% percentile bootstrap of the mean (2,000 resamples, seed 7)
"""
import csv
import datetime as dt
import json
import math
import random
import statistics
from pathlib import Path

from paperbot.indicators import sma

SEED = 7
SAMPLES = 2000


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _f(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def bootstrap_ci(values: list[float], samples: int = SAMPLES, seed: int = SEED) -> list | None:
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choice(values) for _ in range(n)) / n for _ in range(samples))
    return [round(means[int(0.025 * samples)], 2), round(means[int(0.975 * samples) - 1], 2)]


def trade_stats(nets: list[float]) -> dict:
    wins, losses = [n for n in nets if n > 0.005], [n for n in nets if n < -0.005]
    gross_win, gross_loss = sum(wins), -sum(losses)
    return {
        "trades": len(nets),
        "win_rate_pct": round(100 * len(wins) / len(nets), 1) if nets else None,
        "avg_win": round(statistics.mean(wins), 2) if wins else None,
        "avg_loss": round(statistics.mean(losses), 2) if losses else None,
        "expectancy": round(statistics.mean(nets), 2) if nets else None,
        "expectancy_ci95": bootstrap_ci(nets),
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else (None if not wins else math.inf),
        "net_pnl": round(sum(nets), 2),
    }


def max_drawdown(equity: list[float]) -> float:
    peak, dd = -math.inf, 0.0
    for e in equity:
        peak = max(peak, e)
        dd = max(dd, peak - e)
    return round(dd, 2)


def segments(days: list[str], fractions=(0.6, 0.2, 0.2)) -> dict[str, tuple[str, str]]:
    n = len(days)
    a, b = int(round(n * fractions[0])), int(round(n * (fractions[0] + fractions[1])))
    return {"development": (days[0], days[a - 1]), "validation": (days[a], days[b - 1]),
            "test": (days[b], days[-1])}


def folds(days: list[str], k: int = 3) -> list[tuple[str, str]]:
    n = len(days)
    edges = [round(i * n / k) for i in range(k + 1)]
    return [(days[edges[i]], days[edges[i + 1] - 1]) for i in range(k)]


class BarSource:
    """Cached 5-minute bars for excursion analysis (read-only, offline)."""

    def __init__(self, provider):
        self.provider, self._cache = provider, {}

    def bars(self, symbol: str, day: dt.date) -> list:
        key = (symbol, day)
        if key not in self._cache:
            self._cache[key] = self.provider.intraday(symbol, [day], "5m").get(day, [])
        return self._cache[key]


def excursions(t: dict, bars: BarSource) -> dict | None:
    """MFE / MAE of one trade between its entry fill bar and its exit fill bar."""
    try:
        entry_t = dt.datetime.fromisoformat(t["entry_time_et"])
        exit_t = dt.datetime.fromisoformat(t["exit_time_et"]) if t["exit_time_et"] else None
    except ValueError:
        return None
    entry, qty, stop = _f(t["entry_price"]), _f(t["quantity"]), _f(t["initial_stop"])
    path = [b for b in bars.bars(t["symbol"], entry_t.date())
            if b.date >= entry_t and (exit_t is None or b.date <= exit_t)]
    if not path or entry <= 0:
        return None
    hi, lo = max(b.high for b in path), min(b.low for b in path)
    risk = entry - stop if stop and entry > stop else None
    return {"mfe_usd": round((hi - entry) * qty, 2), "mae_usd": round((entry - lo) * qty, 2),
            "mfe_r": round((hi - entry) / risk, 2) if risk else None,
            "mae_r": round((entry - lo) / risk, 2) if risk else None}


def spy_regimes(provider, days: list[str]) -> dict[str, dict]:
    """Per session: trend (SPY's prior close above its 50-day SMA) and volatility (10-day
    realized volatility of SPY before the session, above/below the period median).
    Daily bars before each session only."""
    bars = provider.daily("SPY", dt.date(2020, 1, 1), dt.date.fromisoformat(days[-1]))
    closes = [(b.date.isoformat(), b.close) for b in bars]
    out, vols = {}, {}
    for d in days:
        prior = [c for dd, c in closes if dd < d]
        if len(prior) < 51:
            continue
        rets = [math.log(prior[i] / prior[i - 1]) for i in range(len(prior) - 10, len(prior))]
        vols[d] = statistics.pstdev(rets) * math.sqrt(252) * 100
        out[d] = {"trend": "up" if prior[-1] > sma(prior, 50) else "down"}
    if vols:
        median = statistics.median(vols.values())
        for d, v in vols.items():
            out[d]["volatility"] = "high" if v > median else "low"
            out[d]["spy_vol_10d_pct"] = round(v, 1)
    return out


def r_expectancy(run_dir: Path, trades: list[dict]) -> dict:
    """R-normalised expectancy on the PLANNED (decision-time) risk the sizing enforced:
    R_i = qty x (entry order limit price - initial stop), always > 0. The engine's
    r_multiple column divides by (fill price - stop) instead: it is undefined (blank) when a
    gap fills the entry at or below the stop, so those losers drop out of any R average, and
    a fill just above the stop gives an extreme multiple. Identity (exact, same ledger):
    mean(net) = mean(R) x mean(r) + cov(R, r)."""
    orders = {o["order_id"]: o for o in read_csv(run_dir / "orders.csv")}
    pairs = []
    for t in trades:
        o = orders.get((t.get("order_ids") or "").split(";")[0], {})
        lim, stop, qty = _f(o.get("limit_price"), None), _f(t["initial_stop"]), _f(t["quantity"])
        if lim and lim > stop and qty > 0:
            pairs.append((_f(t["net_pnl"]), qty * (lim - stop),
                          _f(t["commission"]) + _f(t["slippage_cost"])))
    if not pairs:
        return {}
    r = [n / R for n, R, _ in pairs]
    risk = [R for _, R, _ in pairs]
    m_r, m_risk = statistics.mean(r), statistics.mean(risk)
    cov = statistics.mean(a * b for a, b in zip(risk, r)) - m_risk * m_r
    return {"r_planned_trades": len(pairs), "r_expectancy_planned": round(m_r, 4),
            "r_expectancy_planned_ci95": bootstrap_ci(r),
            "gross_r_planned": round(statistics.mean((n + c) / R for n, R, c in pairs), 4),
            "cost_r_planned": round(statistics.mean(c / R for _, R, c in pairs), 4),
            "mean_planned_risk_usd": round(m_risk, 2),
            "r_decomposition": {"mean_risk_x_mean_r": round(m_risk * m_r, 4), "cov_risk_r": round(cov, 4),
                                "sum": round(m_risk * m_r + cov, 4),
                                "mean_net": round(statistics.mean(n for n, _, _ in pairs), 4)},
            "engine_r_multiple_blank": sum(1 for t in trades if t.get("r_multiple") in ("", None))}


def analyse_run(run_dir: Path, provider=None, regimes: dict | None = None,
                cost_split=(2.0, 2.0), target_usd: float = 100.0, loss_usd: float = 50.0) -> dict:
    """Every research metric of one run. cost_split: (half_spread_bps, slippage_bps) used
    to split the simulated slippage_cost column into spread and slippage."""
    trades = [t for t in read_csv(run_dir / "trades.csv") if t.get("status") == "closed"]
    daily = read_csv(run_dir / "daily_performance.csv")
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    days = [r["date"] for r in daily]
    nets = [_f(t["net_pnl"]) for t in trades]
    out = {"run_id": meta["run_id"], "strategy": meta["strategy_id"], "status": meta["status"],
           "period": meta.get("period"), "sessions": len(days), **trade_stats(nets)}
    out["avg_trades_per_day"] = round(len(trades) / len(days), 2) if days else None
    traded_days = {t["exit_time_et"][:10] for t in trades}
    out["sessions_without_trade"] = sum(1 for d in days if d not in traded_days)
    equity = [_f(r["end_equity"]) for r in daily]
    out["max_drawdown_usd"] = max_drawdown([_f(daily[0]["start_equity"])] + equity) if daily else 0.0
    pnl = [_f(r["pnl"]) for r in daily]
    out["daily_mean"] = round(statistics.mean(pnl), 2) if pnl else None
    out["daily_sd"] = round(statistics.pstdev(pnl), 2) if pnl else None
    out["daily_mean_ci95"] = bootstrap_ci(pnl)
    # key names kept for report continuity; thresholds come from rules.json portfolio
    out["days_net_ge_100"] = sum(1 for p in pnl if p >= target_usd - 1e-9)
    out["days_net_le_minus_50"] = sum(1 for p in pnl if p <= -loss_usd + 1e-9)
    out["worst_day"] = round(min(pnl), 2) if pnl else None
    out["best_day"] = round(max(pnl), 2) if pnl else None
    hold = [_f(t["holding_minutes"]) for t in trades if t["holding_minutes"] != ""]
    out["avg_holding_minutes"] = round(statistics.mean(hold), 1) if hold else None
    comm = sum(_f(t["commission"]) for t in trades)
    slip_total = sum(_f(t["slippage_cost"]) for t in trades)
    half, slip = cost_split
    out["commission"] = round(comm, 2)
    out["spread_cost"] = round(slip_total * half / (half + slip), 2) if half + slip else 0.0
    out["slippage_cost"] = round(slip_total - out["spread_cost"], 2)
    out["gross_before_costs"] = round(sum(nets) + comm + slip_total, 2)
    recost = {}
    for k in (1, 2, 3):
        kn = [_f(t["net_pnl"]) + (1 - k) * (_f(t["commission"]) + _f(t["slippage_cost"])) for t in trades]
        recost[f"{k}x"] = {"net_pnl": round(sum(kn), 2),
                           "expectancy": round(statistics.mean(kn), 2) if kn else None,
                           "expectancy_ci95": bootstrap_ci(kn),
                           "profit_factor": trade_stats(kn)["profit_factor"]}
    out["recost"] = recost
    out["exit_mix"] = {}
    for t in trades:
        key = t["exit_reason"] or "?"
        out["exit_mix"][key] = out["exit_mix"].get(key, 0) + 1
    out["gap_through_stop"] = sum(1 for t in trades if "gap_through_stop" in (t.get("warnings") or ""))
    if days:
        seg = {}
        for name, (a, b) in segments(days).items():
            sel = [_f(t["net_pnl"]) for t in trades if a <= t["exit_time_et"][:10] <= b]
            seg[name] = {"from": a, "to": b, **trade_stats(sel)}
        out["segments"] = seg
        out["folds"] = []
        for a, b in folds(days):
            sel = [_f(t["net_pnl"]) for t in trades if a <= t["exit_time_et"][:10] <= b]
            out["folds"].append({"from": a, "to": b, **trade_stats(sel)})
    if provider is not None and trades:
        src = BarSource(provider)
        ex = [e for e in (excursions(t, src) for t in trades) if e]
        if ex:
            out["mfe_usd_mean"] = round(statistics.mean(e["mfe_usd"] for e in ex), 2)
            out["mae_usd_mean"] = round(statistics.mean(e["mae_usd"] for e in ex), 2)
            rs = [e for e in ex if e["mfe_r"] is not None]
            out["mfe_r_mean"] = round(statistics.mean(e["mfe_r"] for e in rs), 2) if rs else None
            out["mae_r_mean"] = round(statistics.mean(e["mae_r"] for e in rs), 2) if rs else None
            out["excursion_trades"] = len(ex)
    if regimes:
        reg = {}
        for dim in ("trend", "volatility"):
            for t in trades:
                r = regimes.get(t["exit_time_et"][:10], {}).get(dim)
                if r:
                    reg.setdefault(f"{dim}:{r}", []).append(_f(t["net_pnl"]))
        out["regimes"] = {k: trade_stats(v) for k, v in sorted(reg.items())}
    out.update(r_expectancy(run_dir, trades))
    out["stage_funnel"] = metrics.get("stage_funnel")
    return out
