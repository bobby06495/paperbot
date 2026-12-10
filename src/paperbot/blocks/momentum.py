"""Research entry and stop blocks for the three Paperbot v2 research strategies
(vwap_momentum, relative_strength_momentum, momentum_pullback).

Every block is one independent, separately configurable factor, so factors can be
compared one at a time (ablation) before they are combined. Look-ahead rules, the
same as every other block:

  * intraday values use only today's COMPLETED bars (ctx.rth(): a bar counts once
    its start + bar length <= the decision time);
  * daily values use only daily bars BEFORE today (ctx.daily(), md.daily_bars);
  * a factor whose data is missing or too short raises DataFail (fails closed and
    is counted as a data failure, not as a strategy rejection).

Default roles (rules.json may override them per block): setup = context factor,
trigger = timing factor. None of these blocks is a safety check; the safety checks
(min_price, min_dollar_volume, max_spread_bps, ...) live in blocks/entry.py.
"""
from paperbot.blocks.context import DataFail, EvalContext, Fail
from paperbot.blocks.registry import REQUIRED, register
from paperbot.blocks.entry import EntryBlock
from paperbot.blocks.stop import StopBlock
from paperbot.core import market_data as md
from paperbot.core.sizing import to_tick
from paperbot.indicators import excess_return_pct, vwap_series


def _bench_closes(ctx: EvalContext, symbol: str) -> list[float]:
    """Daily closes of a benchmark before today (never today's bar)."""
    c = md.contract(ctx.ib, symbol)
    bars = md.daily_bars(ctx.ib, c, ctx.now.date()) if c else []
    return [b.close for b in bars]


def _aligned_closes(ctx: EvalContext, benchmark: str, need: int) -> tuple[list[float], list[float]]:
    """The symbol's and the benchmark's daily closes before today, aligned on the dates
    both have (a missing day in either series would otherwise shift the comparison).
    DataFail with fewer than `need` common days."""
    mine = {b.date: b.close for b in ctx.daily()}
    c = md.contract(ctx.ib, benchmark)
    theirs = {b.date: b.close for b in (md.daily_bars(ctx.ib, c, ctx.now.date()) if c else [])}
    dates = sorted(set(mine) & set(theirs))
    if len(dates) < need:
        raise DataFail(f"fewer than {need} common daily bars with {benchmark}")
    return [mine[d] for d in dates], [theirs[d] for d in dates]


# ---------------------------------------------------------------- VWAP momentum

@register("entry", "vwap_persistence")
class VwapPersistence(EntryBlock):
    """Trend persistence relative to VWAP: of the last `bars` completed bars, at least
    `min_fraction` closed at or above the session VWAP as it stood after that bar."""
    PARAMS = {"bars": (int, 6), "min_fraction": (float, REQUIRED)}
    NEEDS = "intraday"

    def validate(self, where):
        from paperbot.core.risk import ConfigError
        if self.min_fraction > 1:
            raise ConfigError(f"{where}: vwap_persistence min_fraction must be <= 1")

    def check(self, ctx):
        rth = ctx.rth()
        if len(rth) < self.bars:
            raise DataFail(f"{self.prefix}VWAP persistence n/a: {len(rth)} < {self.bars} bars")
        series = vwap_series(rth)
        recent = list(zip(rth, series))[-self.bars:]
        if any(v is None for _, v in recent):
            raise DataFail(f"{self.prefix}VWAP persistence n/a: no volume yet")
        above = sum(1 for b, v in recent if b.close >= v) / self.bars
        ctx.result["vwap_persistence"] = round(above, 3)
        text = f"{self.prefix}{above:.0%} of last {self.bars} bars closed >= VWAP (min {self.min_fraction:.0%})"
        if above < self.min_fraction:
            raise Fail(text)
        return text


@register("entry", "vwap_slope")
class VwapSlope(EntryBlock):
    """The session VWAP is rising: VWAP now vs. `bars` completed bars ago is up at least
    min_bps basis points."""
    PARAMS = {"bars": (int, 6), "min_bps": (float, REQUIRED)}
    NEEDS = "intraday"

    def check(self, ctx):
        rth = ctx.rth()
        if len(rth) <= self.bars:
            raise DataFail(f"{self.prefix}VWAP slope n/a: {len(rth)} <= {self.bars} bars")
        series = vwap_series(rth)
        now, then = series[-1], series[-1 - self.bars]
        if not now or not then:
            raise DataFail(f"{self.prefix}VWAP slope n/a: no volume yet")
        bps = (now / then - 1) * 10_000
        ctx.result["vwap_slope_bps"] = round(bps, 1)
        text = f"{self.prefix}VWAP slope {bps:+.1f} bps over {self.bars} bars (min {self.min_bps:g})"
        if bps < self.min_bps:
            raise Fail(text)
        return text


@register("entry", "max_vwap_extension")
class MaxVwapExtension(EntryBlock):
    """Not chasing: the last completed close is at most max_pct percent above VWAP."""
    PARAMS = {"max_pct": (float, REQUIRED)}
    NEEDS = "intraday"

    def check(self, ctx):
        series = vwap_series(ctx.rth())
        if not series[-1]:
            raise DataFail(f"{self.prefix}VWAP extension n/a: no volume yet")
        ext = (ctx.price() / series[-1] - 1) * 100
        ctx.result["vwap_extension_pct"] = round(ext, 3)
        text = f"{self.prefix}{ext:+.2f}% from VWAP (max +{self.max_pct:g}%)"
        if ext > self.max_pct:
            raise Fail(text)
        return text


@register("entry", "close_above_prior_bar_high")
class CloseAbovePriorBarHigh(EntryBlock):
    """Timing: the last completed bar closed above the high of the bar before it."""
    NEEDS = "intraday"
    ROLE = "trigger"

    def check(self, ctx):
        rth = ctx.rth()
        prev, last = rth[-2], rth[-1]
        if last.close <= prev.high:
            raise Fail(f"{self.prefix}close {last.close:.2f} not above prior bar high {prev.high:.2f}")
        return f"{self.prefix}close {last.close:.2f} > prior bar high {prev.high:.2f}"


# ---------------------------------------------------------------- relative strength momentum

@register("entry", "relative_strength_daily")
class RelativeStrengthDaily(EntryBlock):
    """Benchmark-relative momentum: the symbol's return over the last lookback_days
    completed sessions minus the benchmark's over the same sessions is at least
    min_pct percentage points. Daily bars before today only (no look-ahead)."""
    PARAMS = {"benchmark": (str, "SPY"), "lookback_days": (int, 20), "min_pct": (float, REQUIRED)}

    def check(self, ctx):
        mine, theirs = _aligned_closes(ctx, self.benchmark, self.lookback_days + 1)
        edge = excess_return_pct(mine, theirs, self.lookback_days)
        if edge is None:
            raise DataFail(f"{self.prefix}relative strength vs {self.benchmark} n/a")
        ctx.result[f"rs_{self.lookback_days}d_{self.benchmark}"] = round(edge, 3)
        text = (f"{self.prefix}{self.lookback_days}d return {edge:+.2f} pts vs {self.benchmark} "
                f"(min {self.min_pct:g})")
        if edge < self.min_pct:
            raise Fail(text)
        return text


@register("entry", "relative_strength_persistence")
class RelativeStrengthPersistence(EntryBlock):
    """Persistence of outperformance: on at least min_days of the last `days` completed
    sessions the symbol's daily return beat the benchmark's."""
    PARAMS = {"benchmark": (str, "SPY"), "days": (int, 10), "min_days": (int, REQUIRED)}

    def validate(self, where):
        from paperbot.core.risk import ConfigError
        if self.min_days > self.days:
            raise ConfigError(f"{where}: min_days must be <= days")

    def check(self, ctx):
        mine, theirs = _aligned_closes(ctx, self.benchmark, self.days + 1)
        wins = sum(1 for i in range(len(mine) - self.days, len(mine))
                   if mine[i] / mine[i - 1] > theirs[i] / theirs[i - 1])
        ctx.result["rs_days_won"] = wins
        text = f"{self.prefix}beat {self.benchmark} on {wins}/{self.days} days (min {self.min_days})"
        if wins < self.min_days:
            raise Fail(text)
        return text


@register("entry", "intraday_outperformance")
class IntradayOutperformance(EntryBlock):
    """Today's move since the open (last completed close vs. the first regular-hours
    open) beats the benchmark's move over its completed bars by min_pct points. Needs
    the benchmark's intraday bars; without them it is a data failure."""
    PARAMS = {"benchmark": (str, "SPY"), "min_pct": (float, None)}
    NEEDS = "intraday"

    def check(self, ctx):
        rth = ctx.rth()
        bench = md.rth_bars(ctx.ib, self.benchmark, ctx.now, ctx.profile.timeframe)
        if not bench:
            raise DataFail(f"{self.prefix}no {self.benchmark} intraday bars")
        edge = (ctx.price() / rth[0].open - 1) * 100 - (bench[-1].close / bench[0].open - 1) * 100
        ctx.result["rs_intraday"] = round(edge, 3)
        floor = self.min_pct or 0.0
        text = f"{self.prefix}intraday {edge:+.2f} pts vs {self.benchmark} (min {floor:g})"
        if edge < floor or (self.min_pct is None and edge <= 0):
            raise Fail(text)
        return text


# ---------------------------------------------------------------- momentum pullback

def _high_index(rth: list) -> int:
    """Index of today's highest high so far (the first one on a tie)."""
    high = max(b.high for b in rth)
    return next(i for i, b in enumerate(rth) if b.high == high)


@register("entry", "intraday_trend_structure")
class IntradayTrendStructure(EntryBlock):
    """An established intraday up-move: today's high so far is at least min_run_pct
    above the first regular-hours open, and (require_above_vwap) the last completed
    close is still at or above the session VWAP."""
    PARAMS = {"min_run_pct": (float, REQUIRED), "require_above_vwap": (bool, True)}
    NEEDS = "intraday"

    def check(self, ctx):
        rth = ctx.rth()
        run = (max(b.high for b in rth) / rth[0].open - 1) * 100
        ctx.result["run_pct"] = round(run, 3)
        if run < self.min_run_pct:
            raise Fail(f"{self.prefix}run {run:.2f}% from the open < {self.min_run_pct:g}%")
        text = f"{self.prefix}run {run:.2f}% from the open"
        if self.require_above_vwap:
            vwap = vwap_series(rth)[-1]
            if not vwap:
                raise DataFail(f"{self.prefix}VWAP n/a: no volume yet")
            if ctx.price() < vwap:
                raise Fail(f"{text}; price {ctx.price():.2f} below VWAP {vwap:.2f}")
            text += f", price >= VWAP {vwap:.2f}"
        return text


@register("entry", "pullback_depth")
class PullbackDepth(EntryBlock):
    """A temporary pullback: the lowest low since today's high retraced between
    min_retrace and max_retrace of the open-to-high run, lasting at least min_bars
    completed bars after the high bar."""
    PARAMS = {"min_retrace": (float, REQUIRED), "max_retrace": (float, REQUIRED),
              "min_bars": (int, 2)}
    NEEDS = "intraday"

    def validate(self, where):
        from paperbot.core.risk import ConfigError
        if not self.min_retrace < self.max_retrace <= 1:
            raise ConfigError(f"{where}: needs min_retrace < max_retrace <= 1")

    def check(self, ctx):
        rth = ctx.rth()
        i = _high_index(rth)
        after = rth[i + 1:]
        if len(after) < self.min_bars:
            raise Fail(f"{self.prefix}{len(after)} bars since today's high (min {self.min_bars})")
        high, base = rth[i].high, rth[0].open
        if high <= base:
            raise Fail(f"{self.prefix}no up-move from the open to pull back from")
        low = min(b.low for b in after)
        retrace = (high - low) / (high - base)
        ctx.result["retrace"] = round(retrace, 3)
        ctx.result["pullback_low"] = low
        text = (f"{self.prefix}pullback {retrace:.0%} of the run "
                f"({self.min_retrace:.0%}-{self.max_retrace:.0%}) over {len(after)} bars")
        if not self.min_retrace <= retrace <= self.max_retrace:
            raise Fail(text)
        return text


@register("entry", "pullback_recovery")
class PullbackRecovery(EntryBlock):
    """Recovery from the pullback: the last completed bar closed above the prior bar's
    high and up on the bar, while still below today's high (an entry inside the
    pullback, not at a new high)."""
    NEEDS = "intraday"
    ROLE = "trigger"

    def check(self, ctx):
        rth = ctx.rth()
        prev, last = rth[-2], rth[-1]
        high = max(b.high for b in rth[:-1])
        if not (last.close > prev.high and last.close > last.open):
            raise Fail(f"{self.prefix}no recovery bar (close {last.close:.2f}, prior high {prev.high:.2f})")
        if last.close >= high:
            raise Fail(f"{self.prefix}close {last.close:.2f} is a new high: not a pullback entry")
        return f"{self.prefix}recovery bar close {last.close:.2f} > prior high {prev.high:.2f}"


# ---------------------------------------------------------------- stops

@register("stop", "pullback_low")
class PullbackLow(StopBlock):
    """pct percent below the lowest low since today's high (the pullback low)."""
    PARAMS = {"pct": (float, REQUIRED)}
    NEEDS = "intraday"

    def compute(self, ctx):
        rth = ctx.rth()
        after = rth[_high_index(rth) + 1:] or rth[-1:]
        stop = to_tick(min(b.low for b in after) * (1 - self.pct / 100), "STOP")
        if stop >= ctx.price():
            raise Fail(f"pullback-low stop {stop:.2f} not below price {ctx.price():.2f}")
        return stop


@register("stop", "vwap_minus_pct")
class VwapMinusPct(StopBlock):
    """pct percent below the session VWAP (the level the momentum thesis depends on)."""
    PARAMS = {"pct": (float, REQUIRED)}
    NEEDS = "intraday"

    def compute(self, ctx):
        vwap = vwap_series(ctx.rth())[-1]
        if not vwap:
            raise DataFail("VWAP stop n/a: no volume yet")
        stop = to_tick(vwap * (1 - self.pct / 100), "STOP")
        if stop >= ctx.price():
            raise Fail(f"VWAP stop {stop:.2f} not below price {ctx.price():.2f}")
        return stop
