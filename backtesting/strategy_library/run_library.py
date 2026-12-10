"""Validate and backtest strategy-library JSON files offline (no broker connection).

    PYTHONPATH=src py -3 backtesting/strategy_library/run_library.py validate  [FILES...]
    PYTHONPATH=src py -3 backtesting/strategy_library/run_library.py backtest  [FILES...] [--jobs 4]

Each file is a drop-in {"<strategy_key>": {...strategy section...}} for config/rules.json
"strategies". Nothing here edits rules.json: the section is inserted into an in-memory copy,
resolved with core/portfolio.resolve_research_risk (capital, daily thresholds and costs come
from the portfolio section) and run through the existing backtesting.runner.run_one with the
read-only CacheOnlyProvider (IBKR cache, no connection, missing data reported, never filled).

Common baseline (the six-month comparison): 2026-06-10 -> 2026-12-09, USD 5,000, equity carried
forward, USD 100 / USD 50 daily thresholds, IBKR Fixed commission, 2 + 2 bps spread/slippage.
Results: backtesting/results/strategy_library/ (runs/ and results.json).
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import statistics as st
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
START, END = dt.date(2026, 6, 10), dt.date(2026, 12, 9)
SMOKE = (dt.date(2026, 8, 17), dt.date(2026, 8, 21))
SYMBOLS_REF = "trend_join_long/20261116T124320Z-693fb6"  # the 1,503-symbol research universe


def load_file(path: Path) -> tuple[str, dict]:
    block = json.loads(path.read_text(encoding="utf-8"))  # 1. JSON syntax
    if not (isinstance(block, dict) and len(block) == 1):
        raise ValueError('expected {"<strategy_key>": {...}}')
    return next(iter(block.items()))


def merged_rules(key: str, section: dict) -> dict:
    from paperbot import paths
    from paperbot.core.portfolio import resolve_research_risk
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    if key in rules["strategies"] and rules["strategies"][key] != section:
        raise ValueError(f"{key} already exists in rules.json with a different section")
    rules["strategies"][key] = section
    return resolve_research_risk(rules)  # 3. inherited parameters (conflicts raise)


def validate(path: Path) -> dict:
    from paperbot.core import profile as profiles
    from paperbot.research.cache_provider import CacheOnlyProvider
    out = {"file": str(path.relative_to(ROOT)), "checks": {}}
    try:
        key, section = load_file(path)
        out["strategy_key"] = key
        out["checks"]["json_syntax"] = "PASS"
        rules = merged_rules(key, section)
        out["checks"]["inheritance_resolved"] = "PASS"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "rules.json"
            p.write_text(json.dumps(rules), encoding="utf-8")
            prof = profiles.load(key, p, {"limits": {"allowed_symbols": ["*"], "limit_orders_only": True}})
        out["checks"]["loader"] = "PASS"  # 2 + 4: every block type and setting validated by the registry
        out["checks"]["blocks_exist"] = "PASS: " + ", ".join(
            [b.type for b in prof.entry] + [prof.stop.type] + [b.type for b in prof.manage + prof.exit])
        try:
            profiles.ensure_live_allowed(prof)
            out["checks"]["research_only"] = "FAIL: live start would be allowed"
        except profiles.ResearchOnlyError:
            out["checks"]["research_only"] = "PASS: live start refused"
        # 5. warm-up / data availability: the longest daily look-back vs. cached daily history
        need = max([getattr(b, a, 0) or 0 for b in prof.entry + (prof.stop,) for a in
                    ("period", "lookback_days")] + [1])
        prov = CacheOnlyProvider()
        syms = prof.universe.get("symbols") or ["SPY"]
        short = [s for s in syms if len(prov.daily(s, START - dt.timedelta(days=int(need * 1.6) + 30),
                                                    START - dt.timedelta(days=1))) < need]
        out["checks"]["warmup"] = f"PASS ({need} daily bars before {START})" if not short \
            else f"FAIL: under {need} daily bars for {short}"
        out["status"] = "PASS" if all(str(v).startswith("PASS") for v in out["checks"].values()) else "FAIL"
    except Exception as e:  # noqa: BLE001
        out["status"] = "FAIL"
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def run(path: Path, start: dt.date, end: dt.date, tag: str) -> dict:
    os.environ["PAPERBOT_BACKTEST"] = "1"
    from paperbot import paths
    from paperbot.backtesting import runner
    from paperbot.backtesting.strategies import StrategySpec
    from paperbot.research import harness
    from paperbot.research.cache_provider import CacheOnlyProvider
    key, section = load_file(path)
    rules = merged_rules(key, section)
    spec = StrategySpec(key, section["label"], section.get("summary", ""), section["timeframe"],
                        section["holding"], paths.RULES_FILE)
    cfg = harness.research_config(rules, 1)
    provider = CacheOnlyProvider()
    watchlist = section["universe"].get("source") == "watchlist"
    out_dir = paths.BACKTEST_RESULTS_DIR / "strategy_library" / "runs"
    try:
        d = runner.run_one(spec, cfg, provider, start=start, end=end,
                           symbols=harness._symbols(SYMBOLS_REF) if watchlist else None,
                           stress=False, results_dir=out_dir, rules_override=rules,
                           kind="research", publish=False, notes=[f"strategy library {tag}"])
        status = "ok"
    except Exception as e:  # noqa: BLE001
        d, status = getattr(e, "run_dir", None), f"failed: {type(e).__name__}: {e}"
        traceback.print_exc()
    res = {"file": str(path.relative_to(ROOT)), "strategy_key": key, "tag": tag, "status": status,
           "run_dir": str(d) if d else None,
           "cache_misses": {"daily": provider.misses["daily"],
                            "intraday_symbol_days": sum(len(v) for v in provider.misses["intraday"].values())}}
    if d:
        res.update(summarise(Path(d)))
    return res


def summarise(d: Path) -> dict:
    from paperbot.research.analytics import _f, bootstrap_ci, max_drawdown, read_csv
    seen, trades = set(), []
    for t in read_csv(d / "trades.csv"):
        if t.get("status") == "closed" and t["trade_id"] not in seen:  # engine ledger-duplicate guard
            seen.add(t["trade_id"])
            trades.append(t)
    daily = read_csv(d / "daily_performance.csv")
    if not daily:
        return {}
    net = [_f(t["net_pnl"]) for t in trades]
    comm = sum(_f(t["commission"]) for t in trades)
    slip = sum(_f(t["slippage_cost"]) for t in trades)
    w, l = [x for x in net if x > 0.005], [x for x in net if x < -0.005]
    pnl = [_f(r["pnl"]) for r in daily]
    start, end = _f(daily[0]["start_equity"]), _f(daily[-1]["end_equity"])
    funnel = json.loads((d / "metrics.json").read_text(encoding="utf-8")).get("stage_funnel", {})
    quality = json.loads((d / "validation.json").read_text(encoding="utf-8"))["data_quality"]
    return {"sessions": len(daily), "first": daily[0]["date"], "last": daily[-1]["date"],
            "start_capital": start, "end_capital": end, "return_pct": round(100 * (end / start - 1), 2),
            "trades": len(trades), "trades_per_session": round(len(trades) / len(daily), 2),
            "gross_pnl": round(sum(net) + comm + slip, 2), "costs": round(comm + slip, 2),
            "commission": round(comm, 2), "spread_slippage": round(slip, 2), "net_pnl": round(sum(net), 2),
            "win_rate_pct": round(100 * len(w) / len(net), 1) if net else None,
            "avg_win": round(st.mean(w), 2) if w else None, "avg_loss": round(st.mean(l), 2) if l else None,
            "profit_factor": round(sum(w) / -sum(l), 2) if l else None,
            "expectancy": round(st.mean(net), 2) if net else None, "expectancy_ci95": bootstrap_ci(net),
            "max_drawdown": max_drawdown([start] + [_f(r["end_equity"]) for r in daily]),
            "days_ge_100": sum(p >= 100 for p in pnl), "days_le_minus_50": sum(p <= -50 for p in pnl),
            "qualified_signals": funnel.get("qualified_symbol_days"),
            "intraday_days_missing": len(quality.get("intraday_days_missing", [])),
            "symbols_without_data": quality.get("symbols_without_data", [])}


def main(argv=None):
    sys.path.insert(0, str(ROOT.parents[1] / "src"))
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["validate", "backtest"])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args(argv)
    files = [Path(f).resolve() for f in a.files] or sorted((ROOT / "compatible").glob("*.json"))
    if a.cmd == "validate":
        print(json.dumps([validate(f) for f in files], indent=1))
        return
    from paperbot import paths
    out = paths.BACKTEST_RESULTS_DIR / "strategy_library" / "results.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    jobs = [(f, *SMOKE, "smoke") for f in files] + [(f, START, END, "six_month") for f in files]
    with cf.ProcessPoolExecutor(max_workers=a.jobs) as pool:
        futs = {pool.submit(run, *j): j for j in jobs}
        for fut in cf.as_completed(futs):
            r = fut.result()
            done[f"{r['strategy_key']}:{r['tag']}"] = r
            out.write_text(json.dumps(done, indent=1), encoding="utf-8")
            print("DONE", r["strategy_key"], r["tag"], r["status"], r.get("trades"), r.get("net_pnl"), flush=True)


if __name__ == "__main__":
    main()
