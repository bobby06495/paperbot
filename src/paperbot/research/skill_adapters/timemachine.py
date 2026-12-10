"""Adapted from day-trader-skill trader-timemachine (MIT, see NOTICE.md).

The method: build a pool, for every 5-minute slot of the day, of past FULL sessions' bars
expressed as ratios to the previous bar's close; replay the rest of today's session many
times by drawing, for each remaining slot i, a past bar from a slot within +-window of i
and scaling it to the running price. The stop is checked before the target in every bar
(conservative). Outputs are probabilities estimated from the stock's own recent bars: an
uncertain research estimate, not a forecast.

Adapter changes: the pool comes from Paperbot's cached IBKR 5-minute bars of the sessions
BEFORE the trade date (no Yahoo); the replay count is configurable; only the outcome
probabilities are returned (no fan chart).
"""
import random
import statistics

SESSION_BARS = 78  # 09:30-16:00 in 5-minute bars


def build_pool(sessions: list[list]) -> list[list[tuple]] | None:
    """sessions: full past sessions, each a list of 78 regular-hours bars in order.
    Returns pool[slot] = [(o, h, l, c) / previous close] for slots 1..77."""
    full = [s for s in sessions if len(s) == SESSION_BARS]
    if not full:
        return None
    pool = [[] for _ in range(SESSION_BARS)]
    for s in full:
        for i in range(1, SESSION_BARS):
            prev = s[i - 1].close
            if prev > 0:
                b = s[i]
                pool[i].append((b.open / prev, b.high / prev, b.low / prev, b.close / prev))
    return pool


def simulate(pool, entry: float, stop: float, target: float, k: int, last: int = SESSION_BARS - 1,
             replays: int = 2000, seed: int = 19, window: int = 2) -> dict:
    """Replays of bars k+1..last after an entry at bar k (long only). Same draw order as
    the original: a slot jitter, then one random past bar from that slot."""
    risk = entry - stop
    if risk <= 0 or target <= entry:
        raise ValueError("needs stop < entry < target")
    r_target = (target - entry) / risk
    rng = random.Random(seed)
    outcomes, rs = {"target": 0, "stop": 0, "close": 0}, []
    for _ in range(replays):
        p, outcome = entry, None
        for i in range(k + 1, last + 1):
            j = i if window == 0 else min(SESSION_BARS - 1, max(1, i + rng.randint(-window, window)))
            if not pool[j]:
                continue
            _, h, lo, c = rng.choice(pool[j])
            if outcome is None:
                if p * lo <= stop:
                    outcome = "stop"
                elif p * h >= target:
                    outcome = "target"
            p = p * c
        outcome = outcome or "close"
        outcomes[outcome] += 1
        rs.append(r_target if outcome == "target" else -1.0 if outcome == "stop" else (p - entry) / risk)
    n = float(replays)
    return {"p_target": round(outcomes["target"] / n, 4), "p_stop": round(outcomes["stop"] / n, 4),
            "p_neither": round(outcomes["close"] / n, 4), "avg_r": round(statistics.mean(rs), 3),
            "r_at_target": round(r_target, 3), "replays": replays, "seed": seed}


def breakeven_share(r_target: float) -> float:
    """Share of decided replays (target or stop) that breaks even at r_target: 1/(1+R)."""
    return 1 / (1 + r_target)


def brier(pairs: list[tuple[float, int]]) -> float | None:
    """Mean squared error of probability forecasts vs. 0/1 outcomes (lower is better)."""
    return round(sum((p - o) ** 2 for p, o in pairs) / len(pairs), 4) if pairs else None
