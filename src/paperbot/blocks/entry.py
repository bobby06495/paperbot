"""Entry checks. Each returns the reason it passed (or None to log nothing) and
raises Fail(reason) when the symbol does not qualify. Messages start with the
block's optional label, e.g. "D3 gap 4.1%"."""
from paperbot.blocks.context import DataFail, EvalContext, Fail
from paperbot.blocks.registry import REQUIRED, Block, register
from paperbot.core import market_data as md
from paperbot.indicators import relative_volume, rsi, sma, vwap_bands


class EntryBlock(Block):
    def check(self, ctx: EvalContext) -> str | None:
        raise NotImplementedError


# ---------------------------------------------------------------- price

@register("entry", "min_prior_close")
class MinPriorClose(EntryBlock):
    """The previous day's close is at least min_usd."""
    ROLE = "safety"
    PARAMS = {"min_usd": (float, REQUIRED)}

    def check(self, ctx):
        close = ctx.prior().close
        if close < self.min_usd:
            raise Fail(f"{self.prefix}prior close {close:.2f} < min {self.min_usd}")
        return None


@register("entry", "min_price")
class MinPrice(EntryBlock):
    """The last completed close today is at least min_usd."""
    ROLE = "safety"
    PARAMS = {"min_usd": (float, REQUIRED)}

    def check(self, ctx):
        price = ctx.price()
        if price < self.min_usd:
            raise Fail(f"{self.prefix}price {price:.2f} < min {self.min_usd}")
        return f"{self.prefix}price {price:.2f} >= {self.min_usd}"


# ---------------------------------------------------------------- daily

@register("entry", "prior_close_above_sma")
class PriorCloseAboveSma(EntryBlock):
    """The previous close is above the simple moving average of daily closes."""
    PARAMS = {"period": (int, 200)}

    def check(self, ctx):
        close = ctx.prior().close
        average = sma([b.close for b in ctx.daily()], self.period)
        if not (average and close > average):
            shown = f"{average:.2f}" if average else f"n/a (<{self.period} days)"
            raise Fail(f"{self.prefix}prior close {close:.2f} not above SMA{self.period} {shown}")
        return f"{self.prefix}prior close {close:.2f} > SMA{self.period} {average:.2f}"


@register("entry", "above_prior_day_high")
class AbovePriorDayHigh(EntryBlock):
    """The last completed close is above the previous day's high."""

    def check(self, ctx):
        high = ctx.prior().high
        if ctx.price() <= high:
            raise Fail(f"{self.prefix}price not above prior-day high {high:.2f}")
        return f"{self.prefix}above prior-day high {high:.2f}"


# ---------------------------------------------------------------- intraday

@register("entry", "min_gap_pct")
class MinGapPct(EntryBlock):
    """Today's open gapped up at least min_pct percent from the previous close."""
    PARAMS = {"min_pct": (float, REQUIRED)}
    NEEDS = "intraday"

    def check(self, ctx):
        gap = ctx.gap()
        if gap < self.min_pct:
            raise Fail(f"{self.prefix}gap {gap:.1f}% < {self.min_pct}%")
        return f"{self.prefix}gap {gap:.1f}%"


@register("entry", "above_premarket_high")
class AbovePremarketHigh(EntryBlock):
    """The last completed close is above today's premarket high."""
    NEEDS = "intraday"

    def check(self, ctx):
        pre = ctx.premarket()
        if not pre:
            raise Fail(f"{self.prefix}no premarket bars")
        high = max(b.high for b in pre)
        if ctx.price() <= high:
            raise Fail(f"{self.prefix}price not above premarket high {high:.2f}")
        return f"{self.prefix}above premarket high {high:.2f}"


@register("entry", "new_high_of_day")
class NewHighOfDay(EntryBlock):
    """The last completed close is above every earlier regular-hours high today."""
    ROLE = "trigger"
    NEEDS = "intraday"

    def check(self, ctx):
        high = max(b.high for b in ctx.rth()[:-1])
        if ctx.price() <= high:
            raise Fail(f"{self.prefix}price not above today's high {high:.2f}")
        return f"{self.prefix}above today's high {high:.2f}"


@register("entry", "min_rvol")
class MinRvol(EntryBlock):
    """Relative volume: today's volume so far vs. the average of the last
    lookback_days at the same time of day is at least min."""
    PARAMS = {"min": (float, REQUIRED), "lookback_days": (int, 14)}
    NEEDS = "intraday"

    def check(self, ctx):
        rth = ctx.rth()
        history = md.volume_history(ctx.ib, ctx.contract, ctx.now.date(), self.lookback_days,
                                    ctx.profile.timeframe)
        rvol = relative_volume(history, [b.volume for b in rth], md.et(rth[-1]).time(),
                               self.lookback_days)
        ctx.result["rvol"] = rvol
        if rvol is None or rvol < self.min:
            shown = f"{rvol:.2f}" if rvol is not None else "n/a"
            raise Fail(f"{self.prefix}RVOL {shown} < {self.min}")
        return f"{self.prefix}RVOL {rvol:.2f}"


# ---------------------------------------------------------------- daily trend / pullback

@register("entry", "close_above_sma")
class CloseAboveSma(EntryBlock):
    """Today's price (1d: the live price; intraday: the last completed close) is
    above the simple moving average of daily closes including today's."""
    PARAMS = {"period": (int, REQUIRED)}

    def check(self, ctx):
        closes = ctx.closes()
        average, price = sma(closes, self.period), closes[-1]
        if average is None:
            raise Fail(f"{self.prefix}SMA{self.period} n/a (<{self.period} days)")
        if price <= average:
            raise Fail(f"{self.prefix}price {price:.2f} not above SMA{self.period} {average:.2f}")
        return f"{self.prefix}price {price:.2f} > SMA{self.period} {average:.2f}"


@register("entry", "rsi_below")
class RsiBelow(EntryBlock):
    """Wilder RSI of daily closes including today's is below max (a pullback)."""
    PARAMS = {"period": (int, 2), "max": (float, REQUIRED)}

    def check(self, ctx):
        value = rsi(ctx.closes(), self.period)
        if value is None:
            raise Fail(f"{self.prefix}RSI({self.period}) n/a")
        if value >= self.max:
            raise Fail(f"{self.prefix}RSI({self.period}) {value:.1f} not below {self.max}")
        return f"{self.prefix}RSI({self.period}) {value:.1f} < {self.max}"


# ---------------------------------------------------------------- mean reversion

@register("entry", "below_vwap_sigma")
class BelowVwapSigma(EntryBlock):
    """The last completed close is at or below today's VWAP minus `sigma` volume-weighted
    standard deviations (a stretch below fair value). Stores vwap/sd in the result."""
    PARAMS = {"sigma": (float, REQUIRED)}
    NEEDS = "intraday"

    def check(self, ctx):
        bands = vwap_bands(ctx.rth())
        if bands is None or bands[1] <= 0:
            raise Fail(f"{self.prefix}VWAP n/a (no volume or no spread yet)")
        vwap, sd = bands
        ctx.result["vwap"], ctx.result["sd"] = round(vwap, 4), round(sd, 4)
        price, line = ctx.price(), vwap - self.sigma * sd
        if price > line:
            raise Fail(f"{self.prefix}price {price:.2f} above VWAP {vwap:.2f} - {self.sigma}sd ({line:.2f})")
        return f"{self.prefix}price {price:.2f} <= VWAP {vwap:.2f} - {self.sigma}sd ({line:.2f})"


# ---------------------------------------------------------------- entry quality / execution
# Each factor below uses only what is known at the decision time: today's COMPLETED
# bars of the strategy's timeframe (ctx.rth()), daily bars BEFORE today, and the live
# quote. A factor without its data fails closed (the reason says which data was missing).

def _vwap_factor(ctx) -> tuple[bool, str]:
    bands = vwap_bands(ctx.rth())
    if bands is None:
        return False, "VWAP n/a (no volume yet)"
    price = ctx.price()
    return price >= bands[0], f"price {price:.2f} {'>=' if price >= bands[0] else '<'} VWAP {bands[0]:.2f}"


def _relative_strength_factor(ctx, benchmark: str, min_pct: float | None) -> tuple[bool, str]:
    """Today's move since the open (last completed close vs. the first RTH open) minus
    the benchmark's move over its completed bars of today."""
    rth = ctx.rth()
    bench = md.rth_bars(ctx.ib, benchmark, ctx.now, ctx.profile.timeframe)
    if not bench:
        return False, f"no {benchmark} bars for relative strength"
    mine = (ctx.price() / rth[0].open - 1) * 100
    theirs = (bench[-1].close / bench[0].open - 1) * 100
    edge = mine - theirs
    ok = edge > 0 if min_pct is None else edge >= min_pct
    return ok, f"relative strength {edge:+.2f}% vs {benchmark} ({mine:+.2f}% vs {theirs:+.2f}%)"


def _breakout_volume_factor(ctx, ratio: float) -> tuple[bool, str]:
    """The last completed bar's volume vs. the average of the earlier bars today."""
    rth = ctx.rth()
    earlier = [b.volume for b in rth[:-1]]
    if not earlier or sum(earlier) <= 0:
        return False, "breakout volume n/a (no earlier volume today)"
    x = rth[-1].volume / (sum(earlier) / len(earlier))
    return x >= ratio, f"breakout bar volume {x:.2f}x the session average (need {ratio:g}x)"


def _dollar_volume_factor(ctx, min_usd: float, lookback: int) -> tuple[bool, str]:
    """Average close x volume of the last `lookback` daily bars before today."""
    daily = ctx.daily()[-lookback:]
    if len(daily) < lookback:
        return False, f"fewer than {lookback} daily bars for dollar volume"
    adv = sum(b.close * b.volume for b in daily) / len(daily)
    return adv >= min_usd, f"avg daily dollar volume {adv / 1e6:.1f}M (min {min_usd / 1e6:g}M)"


@register("entry", "above_vwap")
class AboveVwap(EntryBlock):
    """The last completed close is at or above today's session VWAP."""
    NEEDS = "intraday"

    def check(self, ctx):
        ok, why = _vwap_factor(ctx)
        if not ok:
            raise Fail(f"{self.prefix}{why}")
        return f"{self.prefix}{why}"


@register("entry", "relative_strength")
class RelativeStrength(EntryBlock):
    """Outperforms `benchmark` since the open by at least min_pct percentage points
    (min_pct null: by any amount). Fails without benchmark bars."""
    PARAMS = {"benchmark": (str, "SPY"), "min_pct": (float, None)}
    NEEDS = "intraday"

    def check(self, ctx):
        ok, why = _relative_strength_factor(ctx, self.benchmark, self.min_pct)
        if not ok:
            if why.startswith("no "):  # no benchmark bars: missing data, still fails closed
                raise DataFail(f"{self.prefix}{why}")
            raise Fail(f"{self.prefix}{why}")
        return f"{self.prefix}{why}"


@register("entry", "breakout_volume")
class BreakoutVolume(EntryBlock):
    """Breakout confirmation: the last completed bar traded at least min_ratio x the
    average volume of the earlier bars today."""
    ROLE = "trigger"
    PARAMS = {"min_ratio": (float, REQUIRED)}
    NEEDS = "intraday"

    def check(self, ctx):
        ok, why = _breakout_volume_factor(ctx, self.min_ratio)
        if not ok:
            raise Fail(f"{self.prefix}{why}")
        return f"{self.prefix}{why}"


@register("entry", "min_dollar_volume")
class MinDollarVolume(EntryBlock):
    """Liquidity: average daily dollar volume of the lookback_days before today."""
    ROLE = "safety"
    PARAMS = {"min_usd": (float, REQUIRED), "lookback_days": (int, 20)}

    def check(self, ctx):
        ok, why = _dollar_volume_factor(ctx, self.min_usd, self.lookback_days)
        if not ok:
            raise Fail(f"{self.prefix}{why}")
        return f"{self.prefix}{why}"


@register("entry", "max_spread_bps")
class MaxSpreadBps(EntryBlock):
    """Execution quality: a valid two-sided live quote (none when halted, crossed or
    missing, see md.quote) whose bid-ask spread is at most max_bps of the mid."""
    ROLE = "safety"
    PARAMS = {"max_bps": (float, REQUIRED)}

    def check(self, ctx):
        quote = md.quote(ctx.ib, ctx.symbol)
        if quote is None:
            raise Fail(f"{self.prefix}no valid live quote (missing, halted or crossed)")
        bid, ask = quote
        bps = (ask - bid) / ((ask + bid) / 2) * 10_000
        if bps > self.max_bps:
            raise Fail(f"{self.prefix}spread {bps:.1f} bps > {self.max_bps:g}")
        return f"{self.prefix}spread {bps:.1f} bps"


@register("entry", "benchmark_above_sma")
class BenchmarkAboveSma(EntryBlock):
    """Market regime: the benchmark's last daily close before today is above its
    SMA(period) of daily closes before today."""
    PARAMS = {"symbol": (str, "SPY"), "period": (int, REQUIRED)}

    def check(self, ctx):
        c = md.contract(ctx.ib, self.symbol)
        closes = [b.close for b in (md.daily_bars(ctx.ib, c, ctx.now.date()) if c else [])]
        average = sma(closes, self.period)
        if average is None:
            raise Fail(f"{self.prefix}{self.symbol} SMA({self.period}) n/a")
        if closes[-1] <= average:
            raise Fail(f"{self.prefix}{self.symbol} {closes[-1]:.2f} not above "
                       f"SMA({self.period}) {average:.2f}")
        return f"{self.prefix}{self.symbol} above SMA({self.period})"


@register("entry", "quality_score")
class QualityScore(EntryBlock):
    """Weighted entry-quality score: each factor with a weight adds it when it passes;
    the entry needs minimum_score. A factor whose weight is null is not evaluated.
    Every evaluated factor's pass/fail and value is in the logged reason."""
    PARAMS = {"minimum_score": (float, REQUIRED),
              "w_relative_volume": (float, None), "rvol_min": (float, 2.0),
              "w_vwap_alignment": (float, None),
              "w_relative_strength": (float, None), "benchmark": (str, "SPY"),
              "rs_min_pct": (float, None),
              "w_breakout_confirmation": (float, None), "breakout_volume_ratio": (float, 1.5),
              "w_liquidity": (float, None), "min_dollar_volume_usd": (float, 20_000_000.0),
              "dollar_volume_lookback_days": (int, 20)}
    NEEDS = "intraday"

    def validate(self, where):
        from paperbot.core.risk import ConfigError
        if not any(getattr(self, w) for w in self.PARAMS if w.startswith("w_")):
            raise ConfigError(f"{where}: quality_score needs at least one factor weight")

    def _rvol(self, ctx) -> tuple[bool, str]:
        rvol = ctx.result.get("rvol")  # min_rvol earlier in the list already computed it
        if rvol is None:
            rth = ctx.rth()
            history = md.volume_history(ctx.ib, ctx.contract, ctx.now.date(), 14,
                                        ctx.profile.timeframe)
            rvol = relative_volume(history, [b.volume for b in rth], md.et(rth[-1]).time(), 14)
        if rvol is None:
            return False, "RVOL n/a"
        return rvol >= self.rvol_min, f"RVOL {rvol:.2f} (counts at {self.rvol_min:g})"

    def check(self, ctx):
        factors = (
            ("relative_volume", lambda: self._rvol(ctx)),
            ("vwap_alignment", lambda: _vwap_factor(ctx)),
            ("relative_strength", lambda: _relative_strength_factor(ctx, self.benchmark,
                                                                    self.rs_min_pct)),
            ("breakout_confirmation", lambda: _breakout_volume_factor(ctx, self.breakout_volume_ratio)),
            ("liquidity", lambda: _dollar_volume_factor(ctx, self.min_dollar_volume_usd,
                                                        self.dollar_volume_lookback_days)))
        score, parts = 0.0, []
        for name, evaluate in factors:
            weight = getattr(self, f"w_{name}")
            if not weight:
                continue
            ok, why = evaluate()
            score += weight if ok else 0.0
            parts.append(f"{name} {'+' if ok else '0'}{weight:g} ({why})")
        ctx.result["quality_score"] = score
        text = f"{self.prefix}quality score {score:g}/{self.minimum_score:g}: " + "; ".join(parts)
        if score < self.minimum_score:
            raise Fail(text)
        return text
