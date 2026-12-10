"""Adapted from day-trader-skill trader-budget size.py size_trade (MIT, see NOTICE.md).

Independent share count for one long day trade:

    shares = floor(min(max_loss / (entry - stop),          max loss per trade
                       budget x max_position_pct / entry,  position cap
                       max_order_usd / entry,              max order
                       (budget - cash buffer) / entry,     cash
                       cash / entry))                      cash on hand, if given

Zero shares is a refusal. Used as a cross-check of Paperbot's risk_adjusted sizing
(core/sizing.py), never to size an order.
"""
import math


def shares(entry: float, stop: float, budget: float, max_loss: float, max_position_pct: float,
           max_order_usd: float, cash_buffer_pct: float = 0.0, cash: float | None = None) -> int:
    if not (entry > 0 and 0 < stop < entry):
        return 0
    caps = [max_loss / (entry - stop), budget * max_position_pct / 100 / entry,
            max_order_usd / entry, budget * (1 - cash_buffer_pct / 100) / entry]
    if cash is not None:
        caps.append(cash / entry)
    return max(0, math.floor(min(caps) + 1e-9))
