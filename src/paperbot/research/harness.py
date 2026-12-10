"""Paperbot v2 research harness: one reproducible experiment matrix, run offline.

    python -m paperbot.research.harness run   [--jobs 6] [--only PREFIX]   # simulate
    python -m paperbot.research.harness analyse                            # summary.json

Every job runs the REAL strategy code through backtesting.runner.run_one with the
CacheOnlyProvider (IBKR cache, read-only, no connection), the same symbols, period,
USD 5,000 capital, fill model and cost model for every strategy of a comparison.
config/rules.json is only read; variants are applied to an in-memory copy.

Results: backtesting/results/research_v2/ (git-ignored): runs/<strategy>/<run_id>/,
jobs.json (job -> run folder) and summary.json (everything the report quotes).
"""
import argparse
import concurrent.futures as cf
import copy
import datetime as dt
import json
import os
import sys
import traceback
from pathlib import Path

from paperbot import paths

OUT = paths.BACKTEST_RESULTS_DIR / "research_v2"
REF_A = "trend_join_long/20261116T124320Z-693fb6"     # 1,503-symbol four-index universe
REF_B = "trend_join_optimized/20261127T071547Z-80afcd"  # the 100-stock list
DATASETS = {
    # primary: the existing 65-session regression dataset
    "A": {"start": "2026-08-14", "end": "2026-11-13", "symbols_from": REF_A},
    # second period, earlier and never used to design the three research strategies
    "B": {"start": "2026-05-27", "end": "2026-08-13", "symbols_from": REF_B},
}
BENCHMARKS = ["trend_join_long", "trend_join_dynamic", "trend_join_optimized"]
RESEARCH = ["vwap_momentum", "relative_strength_momentum", "momentum_pullback"]
SENSITIVITY = {  # chosen before any run: one step either side of the baseline value
    "vwap_momentum": [("vwap_persistence", "min_fraction", [0.67, 1.0]),
                      ("vwap_slope", "min_bps", [5.0, 20.0])],
    "relative_strength_momentum": [("relative_strength_daily", "min_pct", [2.5, 10.0]),
                                   ("relative_strength_daily", "lookback_days", [10, 40])],
    "momentum_pullback": [("pullback_depth", "max_retrace", [0.5, 0.75]),
                          ("intraday_trend_structure", "min_run_pct", [1.5, 3.0])],
}


# ---------------------------------------------------------------- rule variants

def _entry(rules, key):
    return rules["strategies"][key]["entry"]


def remove_block(rules, key, block_type):
    _entry(rules, key)[:] = [b for b in _entry(rules, key) if b["type"] != block_type]
    return rules


def only_factor(rules, key, keep):
    """Safety checks + the trigger + ONE setup factor (single-factor comparison)."""
    from paperbot import blocks
    kept = []
    for b in _entry(rules, key):
        role = b.get("role") or blocks.registry._REGISTRY["entry"][b["type"]].ROLE
        if role in ("safety", "trigger") or b["type"] == keep:
            kept.append(b)
    _entry(rules, key)[:] = kept
    return rules


def set_param(rules, key, block_type, param, value):
    for b in _entry(rules, key):
        if b["type"] == block_type:
            b[param] = value
    return rules


def scale_costs(rules, key, k):
    """k x commission and exit slippage in the strategy's cost model (IBKR Fixed spelled
    out for a strategy without one)."""
    risk = rules["strategies"][key]["risk"]
    base = risk.get("costs") or {"commission_per_share": 0.005, "commission_min_usd": 1.0,
                                 "commission_max_pct_of_value": 1.0, "fees_per_share": 0.0,
                                 "exit_slippage_bps": 0.0}
    risk["costs"] = {**base, "commission_per_share": base["commission_per_share"] * k,
                     "commission_min_usd": base["commission_min_usd"] * k,
                     "commission_max_pct_of_value": base["commission_max_pct_of_value"] * k,
                     "exit_slippage_bps": base["exit_slippage_bps"] * k}
    return rules


def setup_and_trigger_types(rules, key) -> list[str]:
    from paperbot import blocks
    return [b["type"] for b in _entry(rules, key)
            if (b.get("role") or blocks.registry._REGISTRY["entry"][b["type"]].ROLE) != "safety"]


def matrix(rules: dict) -> list[dict]:
    """The full job list (deterministic order)."""
    jobs = []

    def add(job_id, key, dataset="A", cost=1, change=None, note="", execution=None):
        jobs.append({"id": job_id, "strategy": key, "dataset": dataset, "cost": cost,
                     "exec": cost if execution is None else execution,
                     "change": change, "note": note})

    for key in BENCHMARKS + RESEARCH:
        add(f"A-{key}", key, note="baseline, 1x costs")
        add(f"A-{key}-cost2x", key, cost=2, note="2x commission, spread, slippage (full sim)")
        add(f"A-{key}-cost3x", key, cost=3, note="3x commission, spread, slippage (full sim)")
        # spread + slippage only: the strategies' own commission-vs-R entry filters see the
        # normal commission, so the stress is not confounded by those filters
        add(f"A-{key}-exec2x", key, execution=2, note="2x spread and slippage, 1x commission (full sim)")
        add(f"A-{key}-exec3x", key, execution=3, note="3x spread and slippage, 1x commission (full sim)")
        add(f"B-{key}", key, dataset="B", note="second period (100-stock list)")
    for key in RESEARCH:
        for t in setup_and_trigger_types(rules, key):
            add(f"A-{key}-without-{t}", key, change=["remove", t], note=f"ablation: drop {t}")
        triggers = [t for t in setup_and_trigger_types(rules, key)
                    if _role(rules, key, t) == "trigger"]
        for t in setup_and_trigger_types(rules, key):
            if t not in triggers:
                add(f"A-{key}-only-{t}", key, change=["only", t], note=f"single factor: {t}")
        for block_type, param, values in SENSITIVITY[key]:
            for v in values:
                add(f"A-{key}-{block_type}.{param}={v}", key, change=["param", block_type, param, v],
                    note="parameter sensitivity")
    # ---- strategy-correction jobs (docs/STRATEGY_CORRECTION_REPORT.md), fixed before running
    # C1: the corrected pullback-vs-breakout test. Same trend filter, RVOL and stop rule;
    #     the pullback factors are removed and the entry is a new intraday high.
    add("C-momentum_pullback-breakout-corrected", "momentum_pullback",
        change=["ops", [["remove", "pullback_depth"], ["remove", "pullback_recovery"],
                        ["append_entry", {"type": "new_high_of_day", "label": "T1"}]]],
        note="corrected breakout comparison (the A-...-breakout-entry job was contradictory)")
    # C2: costs are ~0.2R per trade on a ~1.1% stop; a stop twice as wide at the same USD
    #     risk halves the spread/slippage share of R and absorbs more intraday noise.
    wide = {"vwap_momentum": {"type": "atr_intraday", "multiple": 3.0, "period": 6},
            "relative_strength_momentum": {"type": "atr_intraday", "multiple": 3.0, "period": 6},
            "momentum_pullback": {"type": "pullback_low", "pct": 1.0},
            "trend_join_optimized": {"type": "atr_intraday", "multiple": 3.0, "period": 6}}
    for key, stop in wide.items():
        for k in (1, 2):
            add(f"C-{key}-wide-stop" + ("" if k == 1 else f"-exec{k}x"), key,
                change=["ops", [["stop", stop]]], execution=k,
                note=f"stop twice as wide, same USD risk ({k}x spread and slippage)")
    # C3: original vs corrected net reward/risk check (risk.net_reward_risk_basis "all_costs"),
    #     identical inputs; trend_join_optimized runs as an isolated research-only copy.
    for key in ("trend_join_optimized", "vwap_momentum", "relative_strength_momentum", "momentum_pullback"):
        ops = [["risk", "net_reward_risk_basis", "all_costs"]]
        if key == "trend_join_optimized":
            ops.append(["research_only"])
        add(f"C-{key}-netrr-allcosts", key, change=["ops", ops],
            note="corrected net reward/risk check (all modelled costs, counted once)")
    add("A-momentum_pullback-breakout-entry", "momentum_pullback",
        change=["swap_trigger", "pullback_recovery", {"type": "new_high_of_day", "label": "T1"}],
        note="the same trend filter, entering at a new intraday high instead of the pullback")
    add("A-relative_strength_momentum-rs-scanner", "relative_strength_momentum",
        change=["scanner", {"rank_by": "relative_strength", "lookback_days": 20, "benchmark": "SPY"}],
        note="watchlist ranked by 20-day excess return instead of the gap (cache coverage!)")
    return jobs


def _role(rules, key, block_type):
    from paperbot import blocks
    b = next(b for b in _entry(rules, key) if b["type"] == block_type)
    return b.get("role") or blocks.registry._REGISTRY["entry"][block_type].ROLE


def variant_rules(rules: dict, job: dict) -> dict:
    from paperbot.core.portfolio import resolve_research_risk
    r = resolve_research_risk(rules)  # research strategies take capital/limits/costs from portfolio
    key, ch = job["strategy"], job["change"]
    if ch:
        if ch[0] == "remove":
            remove_block(r, key, ch[1])
        elif ch[0] == "only":
            only_factor(r, key, ch[1])
        elif ch[0] == "param":
            set_param(r, key, ch[1], ch[2], ch[3])
        elif ch[0] == "swap_trigger":
            e = _entry(r, key)
            e[:] = [ch[2] if b["type"] == ch[1] else b for b in e]
        elif ch[0] == "scanner":
            r["strategies"][key]["universe"]["scanner"] = ch[1]
        elif ch[0] == "ops":  # a list of the changes above, applied in order (correction jobs)
            for op in ch[1]:
                if op[0] == "remove":
                    remove_block(r, key, op[1])
                elif op[0] == "append_entry":
                    _entry(r, key).append(op[1])
                elif op[0] == "stop":
                    r["strategies"][key]["stop"] = op[1]
                elif op[0] == "param":
                    set_param(r, key, op[1], op[2], op[3])
                elif op[0] == "risk":  # a risk-section key of this in-memory copy
                    r["strategies"][key]["risk"][op[1]] = op[2]
                elif op[0] == "research_only":  # isolate a live-eligible copy (never rules.json)
                    r["strategies"][key]["research_only"] = True
    if job["cost"] != 1:
        scale_costs(r, key, job["cost"])
    return r


# ---------------------------------------------------------------- running

def _symbols(ref: str) -> list[str]:
    m = json.loads((paths.BACKTEST_RESULTS_DIR / ref / "run_metadata.json").read_text(encoding="utf-8"))
    s = m["symbols"]
    return s if isinstance(s, list) else json.loads(s.replace("'", '"'))


def research_config(rules: dict, k: float = 1.0) -> dict:
    """Backtest settings for a research job: capital and the 1x half-spread / slippage come
    from rules.json "portfolio" (nothing hard-coded), scaled by k for execution stress."""
    from paperbot.backtesting import runner
    from paperbot.core.portfolio import load_portfolio_config
    pc = load_portfolio_config(rules)
    return runner.load_config(None, {
        "starting_capital": pc.capital_usd,
        "execution": {"reset_drawdown_breaker_next_day": True,
                      "half_spread_bps": pc.costs.half_spread_bps * k,
                      "slippage_bps": pc.costs.slippage_bps * k}})


def run_job(job: dict) -> dict:
    """One simulation in this process (called in a worker process)."""
    os.environ["PAPERBOT_BACKTEST"] = "1"
    from paperbot.backtesting import runner, strategies
    from paperbot.research.cache_provider import CacheOnlyProvider
    ds = DATASETS[job["dataset"]]
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    k = job.get("exec", job["cost"])
    cfg = research_config(rules, k)
    provider = CacheOnlyProvider()
    try:
        run_dir = runner.run_one(strategies.get(job["strategy"]), cfg, provider,
                                 start=dt.date.fromisoformat(ds["start"]),
                                 end=dt.date.fromisoformat(ds["end"]),
                                 symbols=_symbols(ds["symbols_from"]), stress=False,
                                 results_dir=OUT / "runs", rules_override=variant_rules(rules, job),
                                 kind="research", publish=False,
                                 notes=[f"research job {job['id']}: {job['note']}"])
        status = "ok"
    except Exception as e:  # noqa: BLE001 - a failed job is recorded, the matrix continues
        run_dir = getattr(e, "run_dir", None)
        status = f"failed: {e!r}"
        traceback.print_exc()
    return {**job, "run_dir": str(run_dir) if run_dir else None, "status": status,
            "cache_misses": {"daily": provider.misses["daily"],
                             "intraday_symbol_days": sum(len(v) for v in provider.misses["intraday"].values())}}


def run_all(jobs_n: int, only: str | None):
    OUT.mkdir(parents=True, exist_ok=True)
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    jobs = [j for j in matrix(rules) if not only or j["id"].startswith(only)]
    done_path = OUT / "jobs.json"
    done = json.loads(done_path.read_text(encoding="utf-8")) if done_path.exists() else {}
    todo = [j for j in jobs if done.get(j["id"], {}).get("status") != "ok"]
    print(f"{len(todo)} of {len(jobs)} jobs to run with {jobs_n} workers", flush=True)
    with cf.ProcessPoolExecutor(max_workers=jobs_n) as pool:
        for result in pool.map(run_job, todo):
            done[result["id"]] = result
            done_path.write_text(json.dumps(done, indent=1), encoding="utf-8")
            print(f"{result['id']}: {result['status']}", flush=True)


# ---------------------------------------------------------------- analysis

def _trades(run_dir: Path) -> list[dict]:
    from paperbot.research.analytics import read_csv
    return [t for t in read_csv(run_dir / "trades.csv") if t.get("status") == "closed"]


def timemachine_calibration(run_dir: Path, provider, replays: int = 1000) -> dict:
    """day-trader-skill time machine on each trade: P(2R target before the stop) from the
    symbol's own earlier cached full sessions vs. what the simulated trade did."""
    from paperbot.backtesting.data import ET
    from paperbot.research.analytics import _f
    from paperbot.research.skill_adapters import timemachine as tm
    pairs, probs, skipped = [], [], 0
    for t in _trades(run_dir):
        entry_t = dt.datetime.fromisoformat(t["entry_time_et"])
        day = entry_t.date()
        cached = sorted(d for d in provider.cached_days(t["symbol"]) if d < day.isoformat())[-20:]
        got = provider.intraday(t["symbol"], [dt.date.fromisoformat(d) for d in cached], "5m")
        sessions = []
        for d, bars in got.items():
            rth = [b for b in sorted(bars, key=lambda b: b.date)
                   if dt.time(9, 30) <= b.date.astimezone(ET).time() < dt.time(16, 0)]
            sessions.append(rth)
        pool = tm.build_pool(sessions)
        entry, stop = _f(t["entry_price"]), _f(t["initial_stop"])
        if pool is None or sum(1 for s in sessions if len(s) == tm.SESSION_BARS) < 10 or not 0 < stop < entry:
            skipped += 1
            continue
        k = int((entry_t.astimezone(ET) - entry_t.astimezone(ET).replace(hour=9, minute=30)).total_seconds() // 300)
        last = min(tm.SESSION_BARS - 1, 76)  # flat by ~15:55
        if k >= last:
            skipped += 1
            continue
        res = tm.simulate(pool, entry, stop, entry + 2 * (entry - stop), k, last, replays=replays)
        hit = 1 if "take profit" in t["exit_reason"] else 0
        pairs.append((res["p_target"], hit))
        probs.append(res["p_target"])
    base = (sum(o for _, o in pairs) / len(pairs)) if pairs else None
    return {"trades_scored": len(pairs), "skipped_insufficient_history": skipped,
            "mean_p_target": round(sum(probs) / len(probs), 3) if probs else None,
            "realized_target_rate": round(base, 3) if base is not None else None,
            "brier": tm.brier(pairs),
            "brier_base_rate": tm.brier([(base, o) for _, o in pairs]) if pairs else None}


def risk_crosscheck(run_dir: Path, rules: dict, key: str) -> dict:
    """day-trader-skill trader-risk rules re-applied to the simulated FILLED entries."""
    from paperbot.research.analytics import _f, read_csv
    from paperbot.research.skill_adapters import risk_check
    section = rules["strategies"][key]
    risk, tf = section["risk"], section["time_filter"]
    cap = risk["capital_usd"]
    params = {"max_order_usd": risk["max_order_value"],
              "max_position_pct": risk.get("max_position_size_pct_of_portfolio"),
              "max_loss_per_trade_usd": cap * (risk.get("max_risk_per_trade_pct") or 100) / 100,
              "max_daily_loss_usd": risk["max_daily_loss"], "max_trades_per_day": risk["max_orders_per_day"],
              "no_entries_before": tf["earliest_entry_et"], "no_entries_after": tf["latest_entry_et"]}
    daily = {r["date"]: _f(r["start_equity"]) for r in read_csv(run_dir / "daily_performance.csv")}
    by_day: dict[str, list] = {}
    for t in _trades(run_dir):
        by_day.setdefault(t["entry_time_et"][:10], []).append(
            {"time": dt.datetime.fromisoformat(t["signal_time_et"]), "symbol": t["symbol"],
             "qty": int(_f(t["quantity"])), "entry": _f(t["entry_price"]), "stop": _f(t["initial_stop"]),
             "exit_time": dt.datetime.fromisoformat(t["exit_time_et"]) if t["exit_time_et"] else None})
    reasons, verdicts = {}, 0
    for day, entries in by_day.items():
        eq = daily.get(day, cap)
        for v in risk_check.check(entries, params, cash=min(eq, cap), account=min(eq, cap)):
            verdicts += 1
            for r in v["reasons"]:
                reasons[r] = reasons.get(r, 0) + 1
    return {"entries_checked": verdicts, "blocked_by_reason": reasons, "rules": params}


def budget_crosscheck(run_dir: Path, rules: dict, key: str) -> dict:
    """day-trader-skill trader-budget share formula vs. the shares Paperbot bought, on the
    DECISION-TIME inputs the bot sized with: the entry order's limit price and the account
    min(equity at the signal, capital_usd), where equity at the signal = start-of-day equity
    + net P&L of that day's trades closed before it (open positions are not counted). (The fill price is not a sizing input: a gap fill
    at or below the stop would make the formula return 0 shares; those are counted apart.)"""
    from paperbot.research.analytics import _f, read_csv
    from paperbot.research.skill_adapters import budget
    risk = rules["strategies"][key]["risk"]
    cap = risk["capital_usd"]
    orders = {o["order_id"]: o for o in read_csv(run_dir / "orders.csv")}
    equity = {r["date"]: _f(r["start_equity"]) for r in read_csv(run_dir / "daily_performance.csv")}
    over, n, gaps, max_ratio = 0, 0, 0, 0.0
    trades = _trades(run_dir)
    for t in trades:
        stop, qty = _f(t["initial_stop"]), int(_f(t["quantity"]))
        limit_price = _f(orders.get(t["order_ids"].split(";")[0], {}).get("limit_price"), None)
        if not limit_price:
            continue
        day = t["entry_time_et"][:10]
        # the equity the bot sized on: start of day + trades already closed before the signal
        realized = sum(_f(x["net_pnl"]) for x in trades
                       if x["exit_time_et"][:10] == day and x["exit_time_et"] < t["signal_time_et"])
        account = min(equity.get(day, cap) + realized, cap)
        max_loss = account * (risk.get("max_risk_per_trade_pct") or 100) / 100
        allowed = budget.shares(limit_price, stop, account, max_loss,
                                risk.get("max_position_size_pct_of_portfolio") or 100,
                                risk["max_order_value"])
        n += 1
        over += qty > allowed
        gaps += _f(t["entry_price"]) <= stop
        max_ratio = max(max_ratio, qty * (limit_price - stop) / max_loss)
    return {"trades": n, "paperbot_above_budget_formula": over,
            "max_planned_risk_vs_cap": round(max_ratio, 3), "gap_fills_at_or_below_stop": gaps}


def scanner_tags(run_dir: Path, provider) -> dict:
    """Expectancy of trades by day-trader-skill daily setup tag (prior closes only)."""
    from paperbot.research.analytics import _f, trade_stats
    from paperbot.research.skill_adapters import scanner_setups
    groups: dict[str, list] = {}
    for t in _trades(run_dir):
        day = dt.date.fromisoformat(t["entry_time_et"][:10])
        closes = [b.close for b in provider.daily(t["symbol"], day - dt.timedelta(days=120),
                                                  day - dt.timedelta(days=1))]
        tags = scanner_setups.find_setups(closes) or ["no_setup"]
        for tag in tags:
            groups.setdefault(tag, []).append(_f(t["net_pnl"]))
    return {k: trade_stats(v) for k, v in sorted(groups.items())}


def walk_forward_selection(results: dict, key: str) -> dict:
    """True walk-forward: for fold 2 and 3, pick the variant (baseline + sensitivity) with the
    best expectancy over the EARLIER folds only, then score it on the next fold."""
    cands = {jid: r for jid, r in results.items()
             if r.get("strategy") == key and r.get("dataset") == "A" and r.get("cost") == 1
             and r.get("exec", 1) == 1 and (r.get("change") is None or r["change"][0] == "param") and r.get("folds")}
    out = []
    for f in (1, 2):
        def score(r):
            prior = [x for x in r["folds"][:f] if x["trades"]]
            n = sum(x["trades"] for x in prior)
            return sum(x["net_pnl"] for x in prior) / n if n else float("-inf")
        best = max(sorted(cands), key=lambda j: score(cands[j])) if cands else None
        if best:
            nxt = cands[best]["folds"][f]
            out.append({"select_on_folds": f"1..{f}", "chosen": best, "train_expectancy": round(score(cands[best]), 2),
                        "next_fold": nxt})
    total = [o["next_fold"] for o in out]
    n = sum(x["trades"] for x in total)
    return {"steps": out, "oos_trades": n,
            "oos_net": round(sum(x["net_pnl"] for x in total), 2),
            "oos_expectancy": round(sum(x["net_pnl"] for x in total) / n, 2) if n else None}


def analyse():
    from paperbot.core.portfolio import load_portfolio_config
    from paperbot.research import analytics, portfolio_sim
    from paperbot.research.cache_provider import CacheOnlyProvider
    jobs = json.loads((OUT / "jobs.json").read_text(encoding="utf-8"))
    rules = json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))
    provider = CacheOnlyProvider()
    pc = load_portfolio_config(rules)
    regime_days = {}
    results = {}
    for jid, job in sorted(jobs.items()):
        if job["status"] != "ok":
            results[jid] = {**job}
            continue
        run_dir = Path(job["run_dir"])
        daily = analytics.read_csv(run_dir / "daily_performance.csv")
        ds = job["dataset"]
        if ds not in regime_days:
            regime_days[ds] = analytics.spy_regimes(provider, [r["date"] for r in daily])
        k = job.get("exec", job["cost"])
        excursion = provider if (k == 1 and job["cost"] == 1 and not job["change"]) else None
        res = analytics.analyse_run(run_dir, excursion, regime_days[ds],
                                    cost_split=(pc.costs.half_spread_bps * k, pc.costs.slippage_bps * k),
                                    target_usd=pc.daily_profit_target_usd, loss_usd=pc.max_daily_loss_usd)
        results[jid] = {**job, **res}
        print("analysed", jid, flush=True)
    summary = {"generated": dt.datetime.now().isoformat(timespec="seconds"), "datasets": DATASETS,
               "results": results, "regime_days": {k: {"days": len(v),
                                                       "trend_up": sum(1 for d in v.values() if d.get("trend") == "up")}
                                                   for k, v in regime_days.items()}}
    # day-trader-skill adapters on the 1x baselines of dataset A
    adapters = {}
    for key in BENCHMARKS + RESEARCH:
        job = jobs.get(f"A-{key}")
        if not job or job["status"] != "ok":
            continue
        run_dir = Path(job["run_dir"])
        adapters[key] = {"timemachine": timemachine_calibration(run_dir, provider),
                         "risk_check": risk_crosscheck(run_dir, rules, key),
                         "budget_check": budget_crosscheck(run_dir, rules, key),
                         "scanner_tags": scanner_tags(run_dir, provider)}
        print("adapters", key, flush=True)
    summary["adapters"] = adapters
    summary["walk_forward"] = {key: walk_forward_selection(results, key) for key in RESEARCH}
    # shared portfolio replays (the three research strategies, then all six)
    cfg = load_portfolio_config(rules)
    days = [r["date"] for r in analytics.read_csv(Path(jobs["A-vwap_momentum"]["run_dir"]) / "daily_performance.csv")]
    for name, keys in (("research_three", RESEARCH), ("all_six", BENCHMARKS + RESEARCH)):
        dirs = {k: Path(jobs[f"A-{k}"]["run_dir"]) for k in keys if jobs.get(f"A-{k}", {}).get("status") == "ok"}
        trades = portfolio_sim.load_trades(dirs)
        plain = portfolio_sim.replay(trades, cfg, provider, days)
        state = OUT / f"portfolio_state_{name}.json"
        state.unlink(missing_ok=True)
        restarted = portfolio_sim.replay(trades, cfg, provider, days, state_path=state,
                                         restart_at=dt.time(12, 0))
        plain["restart_identical"] = (
            [r["end_equity"] for r in plain["daily"]] == [r["end_equity"] for r in restarted["daily"]])
        summary[f"portfolio_{name}"] = plain
        print("portfolio", name, plain["net_pnl"], "restart identical:", plain["restart_identical"], flush=True)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print("wrote", OUT / "summary.json")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m paperbot.research.harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--jobs", type=int, default=6)
    r.add_argument("--only")
    sub.add_parser("analyse")
    sub.add_parser("list")
    a = p.parse_args(argv)
    if a.cmd == "run":
        run_all(a.jobs, a.only)
    elif a.cmd == "analyse":
        analyse()
    else:
        for j in matrix(json.loads(paths.RULES_FILE.read_text(encoding="utf-8"))):
            print(j["id"])


if __name__ == "__main__":
    sys.exit(main())
