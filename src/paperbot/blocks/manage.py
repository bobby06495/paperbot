"""Open-position management. These blocks hold settings; the order logic that
applies them lives in core/orders.py (raise_stops, partial_profits), so every
strategy gets the same tested stop and partial-profit machinery."""
from paperbot.blocks.registry import REQUIRED, Block, register
from paperbot.core.risk import ConfigError


@register("manage", "partial_profit")
class PartialProfit(Block):
    """Sell `fraction` of the position (nearest share, always leaving one) once the
    last close reaches entry + at_R x R. Unfilled orders are retried a few times."""
    PARAMS = {"at_R": (float, REQUIRED), "fraction": (float, REQUIRED)}
    NEEDS = "intraday"

    def validate(self, where):
        if not self.fraction < 1:
            raise ConfigError(f"{where}: fraction must be below 1, got {self.fraction!r}")


@register("manage", "breakeven")
class Breakeven(Block):
    """Raise the stop to the entry price once the last close reaches entry + at_R x R."""
    PARAMS = {"at_R": (float, REQUIRED)}
    NEEDS = "intraday"


@register("manage", "breakeven_net")
class BreakevenNet(Block):
    """Fee-adjusted breakeven. Once the position's estimated net profit (after the
    sell's commission, fees and exit slippage, from IBKR's avgCost of the actual entry
    fills) reaches activate_at_net_usd, the stop rises to the price that still nets
    min_net_profit_usd. Until then the original protective stop is kept; once raised
    it never moves back down. A stop can still fill lower (gaps, fast markets).
    Activation: exactly one of activate_at_net_usd (USD) or activate_at_r (the net
    profit as a multiple of the initial risk R = shares x (avgCost - initial stop))."""
    PARAMS = {"activate_at_net_usd": (float, None), "activate_at_r": (float, None),
              "min_net_profit_usd": (float, REQUIRED)}
    NEEDS = "intraday"

    def validate(self, where):
        if (self.activate_at_net_usd is None) == (self.activate_at_r is None):
            raise ConfigError(f"{where}: breakeven_net needs exactly one of activate_at_net_usd "
                              "or activate_at_r")
        if self.activate_at_net_usd is not None and not self.min_net_profit_usd < self.activate_at_net_usd:
            raise ConfigError(f"{where}: min_net_profit_usd must be below activate_at_net_usd")

    def activation_usd(self, risk_usd: float) -> float:
        return self.activate_at_net_usd if self.activate_at_r is None else self.activate_at_r * risk_usd


@register("manage", "trail_atr")
class TrailAtr(Block):
    """Once the last close is activation_r x R above the entry (R per share = avgCost -
    initial stop), trail the stop atr_multiple x the ATR(atr_period) of today's
    completed bars below the last close. Only ever raises the stop."""
    PARAMS = {"activation_r": (float, REQUIRED), "atr_multiple": (float, REQUIRED),
              "atr_period": (int, 14)}
    NEEDS = "intraday"


@register("manage", "trail_swing_low")
class TrailSwingLow(Block):
    """After breakeven, raise the stop to the latest swing low of the strategy's bars:
    a low below the `left` bars before it and no higher than the `right` bars after."""
    PARAMS = {"left": (int, 2), "right": (int, 2)}
    NEEDS = "intraday"
