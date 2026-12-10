"""Position exits.

force_close is applied by core/orders.force_close at time_filter.force_close_et.
Every other exit is a signal: check(ctx) returns the reason to close the
position now, or None. core/orders.signal_exits then sends a marketable SELL in
the protective stop's OCA group (the stop stays live until the SELL fills) and
re-prices it until the position is flat; a decided exit is kept across days.
Multi-day strategies never exit a position on the day it was entered.
"""
import datetime as dt

from paperbot.blocks.context import ExitContext
from paperbot.blocks.registry import REQUIRED, Block, register
from paperbot.core.common import hhmm
from paperbot.core.risk import ConfigError
from paperbot.indicators import sma, vwap_bands


class ExitBlock(Block):
    SIGNAL = True

    def check(self, ctx: ExitContext) -> str | None:
        raise NotImplementedError


def _valid_time(where: str, name: str, value):
    if value is None:
        return
    try:
        hhmm(value)
    except (ValueError, AttributeError):
        raise ConfigError(f'{where}: {name} must be "HH:MM" (ET), got {value!r}') from None


def _too_early(at_et: str | None, now: dt.datetime) -> bool:
    return at_et is not None and now.time() < hhmm(at_et)


@register("exit", "force_close")
class ForceClose(Block):
    """Flatten every position from time_filter.force_close_et until the close, with a
    marketable limit SELL in the protective stop's OCA group, re-priced each pass."""
    SIGNAL = False
    NEEDS = "intraday"


@register("exit", "close_above_sma")
class CloseAboveSmaExit(ExitBlock):
    """Exit when today's live price is above the SMA(period) of daily closes including
    today's (from at_et on, e.g. 15:50 for a close-based rule)."""
    PARAMS = {"period": (int, REQUIRED), "at_et": (str, None)}

    def validate(self, where):
        _valid_time(where, "at_et", self.at_et)

    def check(self, ctx):
        if _too_early(self.at_et, ctx.now):
            return None
        price = ctx.price()
        if price is None:
            return None
        average = sma([b.close for b in ctx.daily()] + [price], self.period)
        if average is not None and price > average:
            return f"price {price:.2f} above SMA{self.period} {average:.2f}"
        return None


@register("exit", "time_stop")
class TimeStop(ExitBlock):
    """Exit after `days` trading days held (multi-day) or `minutes` (intraday), from
    at_et on if given. Exactly one of days / minutes."""
    PARAMS = {"days": (int, None), "minutes": (int, None), "at_et": (str, None)}

    def validate(self, where):
        if (self.days is None) == (self.minutes is None):
            raise ConfigError(f"{where}: time_stop needs exactly one of days or minutes")
        _valid_time(where, "at_et", self.at_et)

    def check(self, ctx):
        if _too_early(self.at_et, ctx.now):
            return None
        if self.days is not None:
            held = ctx.held_days()
            if held is not None and held >= self.days:
                return f"held {held} trading days (time stop {self.days})"
            return None
        held = ctx.held_minutes()
        if held is not None and held >= self.minutes:
            return f"held {held:.0f} min (time stop {self.minutes})"
        return None


def _costed(ctx):
    """(avg cost, shares, cost model) of the position, or None when it cannot be priced."""
    costs = ctx.profile.limits.costs
    qty, avg = int(ctx.position.position), getattr(ctx.position, "avgCost", None)
    if costs is None or qty <= 0 or not isinstance(avg, (int, float)) or not avg > 0:
        return None
    return avg, qty, costs


@register("exit", "take_profit_net")
class TakeProfitNet(ExitBlock):
    """Exit once the live price reaches the level that nets the risk section's
    trade_profit_target_usd after estimated costs (core/sizing.net_exit_price, from
    the actual entry fills). The closing SELL is never priced below that level
    (st["exit_floor"]); if the price falls back, the protective stop handles it."""
    NEEDS = "intraday"

    def check(self, ctx):
        from paperbot.core.sizing import net_exit_price
        priced, price = _costed(ctx), ctx.price()
        target = ctx.profile.limits.trade_profit_target_usd
        if priced is None or price is None or target is None:
            return None
        avg, qty, costs = priced
        level = net_exit_price(avg, qty, target, costs)
        if price >= level:
            ctx.st["exit_floor"] = level
            return f"take profit: {price:.2f} >= {level:.2f} (net target {target:.2f} USD)"
        return None


@register("exit", "take_profit_r")
class TakeProfitR(ExitBlock):
    """Exit once the live price reaches the level that nets the risk section's
    trade_target_r x the initial risk R (shares x (avgCost - initial stop)) after
    estimated costs. Floored like take_profit_net."""
    NEEDS = "intraday"

    def check(self, ctx):
        from paperbot.core.sizing import net_exit_price
        priced, price = _costed(ctx), ctx.price()
        target_r = ctx.profile.limits.trade_target_r
        if priced is None or price is None or target_r is None:
            return None
        avg, qty, costs = priced
        risk_usd = qty * (avg - ctx.st.get("initial_stop", avg))
        if risk_usd <= 0:
            return None
        level = net_exit_price(avg, qty, target_r * risk_usd, costs)
        if price >= level:
            ctx.st["exit_floor"] = level
            return (f"take profit: {price:.2f} >= {level:.2f} ({target_r:g}R = "
                    f"{target_r * risk_usd:.2f} USD net)")
        return None


@register("exit", "reversal_exit")
class ReversalExit(ExitBlock):
    """After breakeven_net has activated: exit when the price gives back giveback_pct
    of the best gain since entry (st["peak"], tracked by core/orders.raise_stops). The
    SELL is never priced below the min_net_profit_usd level; a price already below it
    is left to the raised stop, which sits at that level."""
    PARAMS = {"giveback_pct": (float, REQUIRED)}
    NEEDS = "intraday"

    def validate(self, where):
        if not self.giveback_pct < 100:
            raise ConfigError(f"{where}: giveback_pct must be below 100, got {self.giveback_pct!r}")

    def check(self, ctx):
        if not ctx.st.get("be_active"):
            return None
        priced, price, floor = _costed(ctx), ctx.price(), ctx.st.get("be_price")
        peak = ctx.st.get("peak")
        if priced is None or price is None or floor is None or peak is None:
            return None
        avg = priced[0]
        trigger = avg + (peak - avg) * (1 - self.giveback_pct / 100)
        if floor <= price <= trigger:
            ctx.st["exit_floor"] = floor
            return (f"reversal: {price:.2f} gave back {self.giveback_pct:g}% of the peak "
                    f"{peak:.2f} (min-profit level {floor:.2f})")
        return None


@register("exit", "target_vwap")
class TargetVwap(ExitBlock):
    """Exit when the live price is back at or above today's VWAP (the mean)."""
    NEEDS = "intraday"

    def check(self, ctx):
        price, bands = ctx.price(), vwap_bands(ctx.rth())
        if price is None or bands is None:
            return None
        if price >= bands[0]:
            return f"price {price:.2f} back at VWAP {bands[0]:.2f}"
        return None
