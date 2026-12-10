"""Adapted from day-trader-skill trader-scanner scan.py find_setups (MIT, see NOTICE.md).

Daily, closes-only setup tags evaluated on COMPLETED daily closes before the session
(today's bar is never included), as the original drops the live daily bar:

  breakout_20d     the last close is above every one of the 20 closes before it
  bull_flag        up more than 10% over the 10 sessions before the last 5, then the
                   last 5 closes inside a 5% range
  reclaim_ma20     closed under its 20-day average, then closed above it
  oversold         RSI 14 (Wilder) under 30
  oversold_bounce  RSI 14 was under 30 the session before and the last close was up

Used here only to TAG candidates for research (does a tagged symbol-day behave
differently?), never as an entry rule.
"""
from paperbot.indicators import rsi

MIN_CLOSES = 30


def find_setups(closes: list[float]) -> list[str]:
    """closes: oldest first, completed sessions only (>= 30)."""
    if len(closes) < MIN_CLOSES:
        return []
    c = closes
    last = c[-1]
    tags = []
    if last > max(c[-21:-1]):
        tags.append("breakout_20d")
    run = c[-6] / c[-16] - 1
    rng5 = (max(c[-5:]) - min(c[-5:])) / last
    if run > 0.10 and rng5 < 0.05:
        tags.append("bull_flag")
    ma20, ma20_prev = sum(c[-20:]) / 20.0, sum(c[-21:-1]) / 20.0
    if c[-2] < ma20_prev and last > ma20:
        tags.append("reclaim_ma20")
    r, r_prev = rsi(c, 14), rsi(c[:-1], 14)
    if r is not None and r < 30:
        tags.append("oversold")
    if r_prev is not None and r_prev < 30 and last > c[-2]:
        tags.append("oversold_bounce")
    return tags
