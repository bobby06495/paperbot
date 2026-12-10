"""Trend indicators."""


def sma(values: list[float], period: int) -> float | None:
    """Simple moving average of the last `period` values; None with fewer values."""
    return sum(values[-period:]) / period if len(values) >= period else None


def swing_low(bars: list, left: int, right: int) -> float | None:
    """Most recent pivot low: lower than `left` bars before it and no higher
    than `right` bars after it."""
    for i in range(len(bars) - right - 1, left - 1, -1):
        low = bars[i].low
        if (all(low < b.low for b in bars[i - left:i])
                and all(low <= b.low for b in bars[i + 1:i + right + 1])):
            return low
    return None


def ema(values: list[float], period: int) -> float | None:
    """Exponential moving average of the last value (alpha = 2 / (period + 1)), seeded
    with the simple average of the first `period` values. None with fewer values."""
    if period <= 0 or len(values) < period:
        return None
    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period
    for v in values[period:]:
        value = alpha * v + (1 - alpha) * value
    return value


def period_return_pct(closes: list[float], lookback: int) -> float | None:
    """Percent change of the last close vs. the close `lookback` values earlier.
    None with too few values or a non-positive base."""
    if lookback <= 0 or len(closes) < lookback + 1 or closes[-lookback - 1] <= 0:
        return None
    return (closes[-1] / closes[-lookback - 1] - 1) * 100


def excess_return_pct(closes: list[float], bench_closes: list[float], lookback: int) -> float | None:
    """Benchmark-relative return: the series' `lookback` return minus the benchmark's
    over the same number of values (both lists must end on the same date)."""
    mine, theirs = period_return_pct(closes, lookback), period_return_pct(bench_closes, lookback)
    if mine is None or theirs is None:
        return None
    return mine - theirs
