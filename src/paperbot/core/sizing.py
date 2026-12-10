"""Position sizing and price rounding, shared by every strategy.

A strategy supplies only the entry signal (its stop) and the live ask; this
module turns that into whole shares and tick-rounded prices:

  shares   floor(min(risk %, position %, share cap, order-value cap, buying power)),
           whole shares only, so rounding can never exceed a limit; < 1 share = skip.
           Then the commission-drag check on the rounded share count.
  prices   to the $0.01 tick (to_tick).
  partial  split_shares(): nearest share, always leaving at least one.
"""
import datetime as dt
import math

from paperbot.core.common import log
from paperbot.core.risk import Limits, OrderIntent, commission_drag, round_trip_commission

LIMIT_SLIPPAGE = 0.002  # marketable limits: 0.2% through the quote (x attempt on force close)
TICK = 0.01  # US stocks and ETFs priced at $1 or more


def to_tick(price: float, side: str) -> float:
    """price on the $0.01 tick, rounded in the safe direction for `side`:
      "BUY"   limit rounds UP   (stays marketable through the ask)
      "SELL"  limit rounds DOWN (stays marketable through the bid)
      "STOP"  long stop rounds DOWN (never tighter than the rule asked for)
    A price already on the tick (within float noise) is left unchanged."""
    if side not in ("BUY", "SELL", "STOP"):
        raise ValueError(f"unknown side {side!r}")
    cents = price / TICK
    nearest = round(cents)
    if abs(cents - nearest) < 1e-6:  # on the tick: 100.2 is 10019.999999999998 cents
        return round(nearest * TICK, 2)
    step = math.ceil(cents) if side == "BUY" else math.floor(cents)
    return round(step * TICK, 2)


def split_shares(quantity: int, fraction: float) -> int:
    """Shares to sell for a partial exit: the nearest share (0.3333 of 9 = 3, not 2),
    always leaving a remainder. 0 means the position is too small to split."""
    return min(int(quantity * fraction + 0.5), quantity - 1)


def size_entry(symbol: str, signal: dict, limits: Limits, net_liq: float, buying_power: float,
               ask: float, reason: str, good_till: dt.datetime | None = None,
               deployed: float = 0.0) -> OrderIntent | None:
    """A marketable BUY limit 0.2% through the live ask, sized to the smallest of the
    limits; None (logged) when below one share or when the commission is too large a
    share of the trade's R."""
    limit = to_tick(ask * (1 + LIMIT_SLIPPAGE), "BUY")
    per_share_risk = limit - signal["stop"]
    if per_share_risk <= 0:
        return None
    named = {"max_quantity_per_order": limits.max_quantity_per_order,
             "max_order_value": limits.max_order_value / limit,
             "available capital / buying power": buying_power / limit}
    if limits.max_risk_per_trade_pct is not None:  # optional limits: None = not enforced
        named["max_risk_per_trade_pct"] = net_liq * limits.max_risk_per_trade_pct / 100 / per_share_risk
    if limits.max_position_size_pct_of_portfolio is not None:
        named["max_position_size_pct_of_portfolio"] = \
            net_liq * limits.max_position_size_pct_of_portfolio / 100 / limit
    sizing = limits.position_sizing
    if sizing is not None and sizing.mode == "risk_adjusted":
        return _size_risk_adjusted(symbol, signal, limits, net_liq, limit, named, deployed,
                                   reason, good_till)
    if limits.mapped_investment() is not None:
        return _size_mapped(symbol, signal, limits, limit, named, reason, good_till)
    qty = math.floor(min(named.values()))
    if qty < 1:
        log.info("signal %s skipped: 1 share at %.2f exceeds the order caps or buying power "
                 "%.2f", symbol, limit, buying_power)
        return None
    drag = commission_drag(qty, limit, signal["stop"], limits.max_commission_pct_of_risk,
                           limits.costs)
    if drag:
        log.info("signal %s skipped: %s", symbol, drag)
        return None
    return OrderIntent(symbol, "BUY", qty, limit, reason=reason, stop_price=signal["stop"],
                       good_till=good_till)


def closing_market_sell(symbol: str, quantity: int, reason: str,
                        oca_group: str | None = None) -> OrderIntent:
    """A market SELL that reduces a long position: the force close's last resort once
    its marketable limits have not filled (OrderIntent.market_fallback)."""
    return OrderIntent(symbol, "SELL", quantity, None, reason=reason, closing=True,
                       oca_group=oca_group, market_fallback=True)


def _size_mapped(symbol: str, signal: dict, limits: Limits, limit: float, named: dict,
                 reason: str, good_till) -> OrderIntent | None:
    """Whole shares of the investment mapped to the per-trade profit target. The mapped
    notional is a maximum: when any cap (capital allocation, capital left after open
    positions and working BUYs, order value, risk, ...) would buy less, the signal is
    skipped with the binding cap named; it is never resized (the target's exit price
    assumes the mapped size) and never sized up."""
    mapped = limits.mapped_investment()
    target = limits.trade_profit_target_usd
    if limits.capital_usd is not None and mapped > limits.capital_usd:
        log.info("signal %s skipped: mapped investment %.0f for trade target %.0f exceeds the "
                 "capital allocation %.0f (capital_usd)", symbol, mapped, target, limits.capital_usd)
        return None
    shares = math.floor(mapped / limit + 1e-9)
    if shares < 1:
        log.info("signal %s skipped: mapped investment %.0f buys no whole share at %.2f",
                 symbol, mapped, limit)
        return None
    binding = min(named, key=named.get)
    if named[binding] < shares:
        log.info("signal %s skipped: mapped investment %.0f needs %d shares at %.2f; %s allows "
                 "%d (%.0f USD); not resized", symbol, mapped, shares, limit, binding,
                 max(0, math.floor(named[binding])), max(0, math.floor(named[binding])) * limit)
        return None
    drag = commission_drag(shares, limit, signal["stop"], limits.max_commission_pct_of_risk,
                           limits.costs)
    if drag:
        log.info("signal %s skipped: %s", symbol, drag)
        return None
    return OrderIntent(symbol, "BUY", shares, limit, reason=reason, stop_price=signal["stop"],
                       good_till=good_till)


def net_reward_risk(limits: Limits, quantity: int, limit: float, stop: float) -> tuple[float, float, float]:
    """(ratio, net reward, net loss at the stop) under risk.net_reward_risk_basis
    "all_costs", at the worst-case entry fill (the limit price):

      R_exec  = qty x (limit - stop) + entry commission   (the R take_profit_r scales: it
                uses IBKR avgCost, which includes the buy commission)
      reward  = trade_target_r x R_exec                    (take_profit_r exits where this
                is NET of exit commission and exit slippage: no cost is subtracted again)
      loss    = R_exec + qty x stop x exit_slippage_bps + exit commission at that fill

    Entry spread/slippage are inside the limit price; the exit spread is modelled by
    exit_slippage_bps (CostModel). Each cost is counted exactly once."""
    costs = limits.costs
    entry_fee = costs.per_order(quantity, limit)
    r_exec = quantity * (limit - stop) + entry_fee
    stop_fill = stop * (1 - costs.exit_slippage_bps / 10_000)
    loss = r_exec + quantity * (stop - stop_fill) + costs.per_order(quantity, stop_fill)
    reward = limits.trade_target_r * r_exec
    return reward / loss, reward, loss


def reward_risk_problem(limits: Limits, quantity: int, limit: float, stop: float) -> str | None:
    """Why the trade's net reward/risk is too low, or None. Basis "commission" (legacy,
    live): (trade_target_r x R - round-trip commission) / R >= min_net_reward_risk. Basis
    "all_costs" (research only): net_reward_risk() >= min_net_reward_risk."""
    if limits.trade_target_r is None or limits.min_net_reward_risk is None:
        return None
    risk = quantity * (limit - stop)
    if risk <= 0:
        return "no risk distance"
    if getattr(limits, "net_reward_risk_basis", "commission") == "all_costs":
        ratio, reward, loss = net_reward_risk(limits, quantity, limit, stop)
        if ratio < limits.min_net_reward_risk:
            return (f"net reward/risk {ratio:.2f} < {limits.min_net_reward_risk:g} (all costs: "
                    f"net reward {reward:.2f} vs net loss at stop {loss:.2f})")
        return None
    fees = round_trip_commission(quantity, limit, limits.costs)
    ratio = (limits.trade_target_r * risk - fees) / risk
    if ratio < limits.min_net_reward_risk:
        return (f"net reward/risk {ratio:.2f} < {limits.min_net_reward_risk:g} "
                f"({limits.trade_target_r:g}R target, costs {fees:.2f} on R {risk:.2f})")
    return None


def _size_risk_adjusted(symbol, signal, limits: Limits, net_liq: float, limit: float,
                        named: dict, deployed: float, reason: str, good_till) -> OrderIntent | None:
    """position_sizing mode risk_adjusted: whole shares of the smallest of the target
    notional, the exposure left under max_portfolio_exposure_pct of the (capped) account,
    the risk-per-trade size, buying power / capital left and the order caps. A smaller
    size than the target is accepted unless allow_partial_allocation is false or it is
    below minimum_position_value_usd. Never above the capital (no leverage)."""
    ps = limits.position_sizing
    caps = dict(named)
    caps["target_notional_usd"] = ps.target_notional_usd / limit
    if ps.max_portfolio_exposure_pct is not None:
        caps["max_portfolio_exposure_pct"] = max(
            0.0, net_liq * ps.max_portfolio_exposure_pct / 100 - deployed) / limit
    binding = min(caps, key=caps.get)
    qty = math.floor(caps[binding] + 1e-9)
    full = math.floor(caps["target_notional_usd"] + 1e-9)
    if qty < 1:
        log.info("signal %s skipped: risk-adjusted size below 1 share at %.2f (%s binds)",
                 symbol, limit, binding)
        return None
    if qty < full and not ps.allow_partial_allocation:
        log.info("signal %s skipped: risk-adjusted size %d < target %d shares (%s binds) and "
                 "allow_partial_allocation is false", symbol, qty, full, binding)
        return None
    if ps.minimum_position_value_usd is not None and qty * limit < ps.minimum_position_value_usd:
        log.info("signal %s skipped: risk-adjusted position %.0f USD < minimum %.0f (%s binds)",
                 symbol, qty * limit, ps.minimum_position_value_usd, binding)
        return None
    problem = (commission_drag(qty, limit, signal["stop"], limits.max_commission_pct_of_risk,
                               limits.costs)
               or reward_risk_problem(limits, qty, limit, signal["stop"]))
    if problem:
        log.info("signal %s skipped: %s", symbol, problem)
        return None
    return OrderIntent(symbol, "BUY", qty, limit, reason=reason, stop_price=signal["stop"],
                       good_till=good_till)


def net_profit_at(avg_cost: float, quantity: int, price: float, costs) -> float:
    """Estimated net USD of selling `quantity` shares (IBKR avgCost, which includes the
    buy commission) on a trigger at `price`: the fill lands costs.exit_slippage_bps
    lower and the sell order pays its commission and fees."""
    fill = price * (1 - costs.exit_slippage_bps / 10_000)
    return quantity * (fill - avg_cost) - costs.per_order(quantity, fill)


def net_exit_price(avg_cost: float, quantity: int, net_usd: float, costs) -> float:
    """The lowest tick price whose net_profit_at() is at least `net_usd` (rounded UP,
    so the estimate never falls short of the target)."""
    keep = 1 - costs.exit_slippage_bps / 10_000
    price = avg_cost
    for _ in range(5):  # the sell fee depends on the price only through its % cap
        fees = costs.per_order(quantity, price * keep)
        price = (quantity * avg_cost + net_usd + fees) / (quantity * keep)
    price = to_tick(price, "BUY")
    while net_profit_at(avg_cost, quantity, price, costs) < net_usd - 1e-9:
        price = round(price + TICK, 2)
    return price


def closing_sell(symbol: str, quantity: int, price: float, reason: str,
                 slippage: float = LIMIT_SLIPPAGE, oca_group: str | None = None) -> OrderIntent:
    """A marketable SELL limit `slippage` below `price` that reduces a long position."""
    limit = to_tick(price * (1 - slippage), "SELL")
    return OrderIntent(symbol, "SELL", quantity, limit, reason=reason, closing=True,
                       oca_group=oca_group)
