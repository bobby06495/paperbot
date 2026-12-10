"""Shared portfolio configuration, transaction costs and the simulated portfolio controller.

rules.json top-level sections (all optional; a rules.json without them behaves exactly as
before, so existing single-strategy setups are unchanged):

    "research_only": true,            the multi-strategy portfolio mode below is simulation
                                      only; the live bot never runs it
    "portfolio": {
      "capital_usd": 5000,            ONE shared allocation for every enabled strategy
      "daily_profit_target_usd": 100, stopping threshold, not a promised return
      "max_daily_loss_usd": 50,       stopping threshold; gaps can lose more
      "allow_leverage": false,        must be false
      "daily_target_action": "flatten_and_halt" | "halt_new_entries",
      "daily_loss_action": "halt_and_manage_exits",
      "daily_target_basis": "net_of_liquidation" | "equity",
      "max_open_positions": 2,
      "max_position_pct": 95,         one position's notional, % of current equity
      "max_strategy_allocation_pct": 95,   one strategy's deployed + pending, % of equity
      "enforce_daily_risk_budget": true,   an entry's risk to its stop must fit in what is
                                           left of max_daily_loss_usd today
      "costs": {"commission_per_share": 0.005, "commission_min_usd": 1.0,
                "commission_max_pct_of_value": 1.0, "fees_per_share": 0.0,
                "half_spread_bps": 2.0, "slippage_bps": 2.0}
    },
    "market": {"region": "US", "asset_class": "equities", "direction": "long_only"},
    "strategy_selection": {"mode": "independent_comparison" | "shared_portfolio",
                           "enabled_strategies": [...], "benchmark_strategies": [...]}

load_portfolio_config() validates all of it with ConfigError messages that name the key.
Nothing here is hard-coded: every limit comes from rules.json.

PortfolioController is the one place simulated capital is accounted for when several
strategies share the allocation: cash, deployed capital, pending (reserved) entries,
realized and unrealized P&L, the estimated liquidation cost and the remaining daily risk
budget. Losses reduce equity; nothing resets capital to its starting value. The daily
controller latches the profit target (cancel pending entries, liquidate, halt) or the
loss limit (halt entries, keep protective exits), persists that state, and resets it only
at the next valid trading session.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import time
from pathlib import Path

from paperbot.core.risk import ConfigError

TARGET_ACTIONS = ("flatten_and_halt", "halt_new_entries")
LOSS_ACTIONS = ("halt_and_manage_exits",)
TARGET_BASES = ("net_of_liquidation", "equity")
SELECTION_MODES = ("independent_comparison", "shared_portfolio")
MARKET = {"region": ("US",), "asset_class": ("equities",), "direction": ("long_only",)}
PORTFOLIO_KEYS = {"capital_usd", "daily_profit_target_usd", "max_daily_loss_usd", "allow_leverage",
                  "daily_target_action", "daily_loss_action", "daily_target_basis",
                  "max_open_positions", "max_position_pct", "max_strategy_allocation_pct",
                  "enforce_daily_risk_budget", "costs"}
COST_KEYS = ("commission_per_share", "commission_min_usd", "commission_max_pct_of_value",
             "fees_per_share", "half_spread_bps", "slippage_bps")


# ---------------------------------------------------------------- transaction costs

@dataclasses.dataclass(frozen=True)
class TransactionCosts:
    """The one cost model of the research layer. Per order: commission
    max(min, per_share x qty) capped at max_pct of the order value, plus fees_per_share;
    spread: half_spread_bps of the notional; slippage: slippage_bps of the notional.
    `multiplier` scales all three (cost stress: 1x, 2x, 3x)."""
    commission_per_share: float = 0.005
    commission_min_usd: float = 1.0
    commission_max_pct_of_value: float = 1.0
    fees_per_share: float = 0.0
    half_spread_bps: float = 2.0
    slippage_bps: float = 2.0
    multiplier: float = 1.0

    def commission(self, qty: float, price: float) -> float:
        if qty <= 0:
            return 0.0
        c = max(self.commission_min_usd, self.commission_per_share * qty)
        c = min(c, qty * price * self.commission_max_pct_of_value / 100)
        return (c + self.fees_per_share * qty) * self.multiplier

    def spread(self, qty: float, price: float) -> float:
        return qty * price * self.half_spread_bps / 10_000 * self.multiplier

    def slippage(self, qty: float, price: float) -> float:
        return qty * price * self.slippage_bps / 10_000 * self.multiplier

    def per_order(self, qty: float, price: float) -> float:
        """Total cost of one order: commission + half-spread + slippage."""
        return self.commission(qty, price) + self.spread(qty, price) + self.slippage(qty, price)

    def buy_price(self, price: float) -> float:
        return price * (1 + (self.half_spread_bps + self.slippage_bps) / 10_000 * self.multiplier)

    def sell_price(self, price: float) -> float:
        return price * (1 - (self.half_spread_bps + self.slippage_bps) / 10_000 * self.multiplier)

    def scaled(self, multiplier: float) -> "TransactionCosts":
        return dataclasses.replace(self, multiplier=multiplier)


# ---------------------------------------------------------------- configuration

@dataclasses.dataclass(frozen=True)
class PortfolioConfig:
    capital_usd: float
    daily_profit_target_usd: float
    max_daily_loss_usd: float
    daily_target_action: str = "flatten_and_halt"
    daily_loss_action: str = "halt_and_manage_exits"
    daily_target_basis: str = "net_of_liquidation"
    max_open_positions: int = 2
    max_position_pct: float = 95.0
    max_strategy_allocation_pct: float = 95.0
    enforce_daily_risk_budget: bool = True
    costs: TransactionCosts = TransactionCosts()
    research_only: bool = True
    mode: str = "independent_comparison"
    enabled_strategies: tuple = ()
    benchmark_strategies: tuple = ()


def _number(where: str, key: str, value, positive=True, integer=False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{where}.{key} must be a number, got {value!r}")
    if integer and value != int(value):
        raise ConfigError(f"{where}.{key} must be a whole number, got {value!r}")
    if (value <= 0) if positive else (value < 0):
        raise ConfigError(f"{where}.{key} must be {'> 0' if positive else '>= 0'}, got {value!r}")
    return int(value) if integer else float(value)


def _costs(where: str, raw) -> TransactionCosts:
    if raw is None:
        return TransactionCosts()
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be an object with {', '.join(COST_KEYS)}")
    unknown = sorted(set(raw) - set(COST_KEYS))
    if unknown:
        raise ConfigError(f"{where} has unknown keys {unknown}; valid: {', '.join(COST_KEYS)}")
    values = {k: _number(where, k, raw[k], positive=False) for k in COST_KEYS if k in raw}
    if values.get("commission_max_pct_of_value", 1.0) <= 0:
        raise ConfigError(f"{where}.commission_max_pct_of_value must be > 0")
    return TransactionCosts(**values)


def load_portfolio_config(rules: dict, rules_name: str = "rules.json") -> PortfolioConfig | None:
    """The validated top-level portfolio/market/strategy_selection sections, or None when
    rules.json has no "portfolio" section (legacy single-strategy configuration)."""
    raw = rules.get("portfolio")
    if raw is None:
        for key in ("market", "strategy_selection"):
            if key in rules:
                raise ConfigError(f'{rules_name} has "{key}" but no "portfolio" section')
        return None
    where = f"{rules_name} portfolio"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be an object")
    unknown = sorted(set(raw) - PORTFOLIO_KEYS)
    if unknown:
        raise ConfigError(f"{where} has unknown keys {unknown}; valid: {', '.join(sorted(PORTFOLIO_KEYS))}")
    for key in ("capital_usd", "daily_profit_target_usd", "max_daily_loss_usd"):
        if key not in raw:
            raise ConfigError(f"{where} is missing {key!r}")
    values = {k: _number(where, k, raw[k]) for k in
              ("capital_usd", "daily_profit_target_usd", "max_daily_loss_usd")}
    if raw.get("allow_leverage", False) is not False:
        raise ConfigError(f"{where}.allow_leverage must be false: the portfolio never borrows")
    for key, allowed in (("daily_target_action", TARGET_ACTIONS), ("daily_loss_action", LOSS_ACTIONS),
                         ("daily_target_basis", TARGET_BASES)):
        if key in raw:
            if raw[key] not in allowed:
                raise ConfigError(f"{where}.{key} must be one of {', '.join(allowed)}, got {raw[key]!r}")
            values[key] = raw[key]
    if "max_open_positions" in raw:
        values["max_open_positions"] = _number(where, "max_open_positions", raw["max_open_positions"],
                                               integer=True)
    for key in ("max_position_pct", "max_strategy_allocation_pct"):
        if key in raw:
            values[key] = _number(where, key, raw[key])
            if values[key] > 100:
                raise ConfigError(f"{where}.{key} above 100 would be leverage")
    if "enforce_daily_risk_budget" in raw:
        if not isinstance(raw["enforce_daily_risk_budget"], bool):
            raise ConfigError(f"{where}.enforce_daily_risk_budget must be true or false")
        values["enforce_daily_risk_budget"] = raw["enforce_daily_risk_budget"]
    if values["max_daily_loss_usd"] >= values["capital_usd"]:
        raise ConfigError(f"{where}.max_daily_loss_usd must be below capital_usd")
    values["costs"] = _costs(f"{where}.costs", raw.get("costs"))

    research_only = rules.get("research_only", True)
    if not isinstance(research_only, bool):
        raise ConfigError(f"{rules_name} research_only must be true or false")
    values["research_only"] = research_only

    market = rules.get("market", {})
    if not isinstance(market, dict):
        raise ConfigError(f"{rules_name} market must be an object")
    for key, allowed in MARKET.items():
        if market.get(key, allowed[0]) not in allowed:
            raise ConfigError(f"{rules_name} market.{key} must be {allowed[0]!r} (Paperbot trades US "
                              f"equities long only), got {market.get(key)!r}")
    extra = sorted(set(market) - set(MARKET))
    if extra:
        raise ConfigError(f"{rules_name} market has unknown keys {extra}")

    sel = rules.get("strategy_selection", {})
    if not isinstance(sel, dict):
        raise ConfigError(f"{rules_name} strategy_selection must be an object")
    extra = sorted(set(sel) - {"mode", "enabled_strategies", "benchmark_strategies"})
    if extra:
        raise ConfigError(f"{rules_name} strategy_selection has unknown keys {extra}")
    mode = sel.get("mode", "independent_comparison")
    if mode not in SELECTION_MODES:
        raise ConfigError(f"{rules_name} strategy_selection.mode must be one of "
                          f"{', '.join(SELECTION_MODES)}, got {mode!r}")
    strategies = rules.get("strategies") or {}
    lists = {}
    for key in ("enabled_strategies", "benchmark_strategies"):
        names = sel.get(key, [])
        if not (isinstance(names, list) and all(isinstance(n, str) for n in names)):
            raise ConfigError(f"{rules_name} strategy_selection.{key} must be a list of strategy keys")
        missing = [n for n in names if n not in strategies]
        if missing:
            raise ConfigError(f"{rules_name} strategy_selection.{key}: {missing} not in strategies "
                              f"(available: {', '.join(strategies)})")
        if len(set(names)) != len(names):
            raise ConfigError(f"{rules_name} strategy_selection.{key} lists a strategy twice")
        lists[key] = tuple(names)
    for name in lists["enabled_strategies"]:
        section = strategies[name]
        if section.get("enabled", True) is False:
            raise ConfigError(f"{rules_name} strategy_selection.enabled_strategies has {name}, "
                              f"but strategies.{name}.enabled is false")
        cap = (section.get("risk") or {}).get("capital_usd")
        if isinstance(cap, (int, float)) and cap > values["capital_usd"]:
            raise ConfigError(f"strategies.{name}.risk.capital_usd {cap:g} exceeds the shared "
                              f"portfolio.capital_usd {values['capital_usd']:g}")
        if mode == "shared_portfolio" and not section.get("research_only", False):
            raise ConfigError(f"strategy_selection.mode shared_portfolio is research-only: "
                              f"strategies.{name} must set research_only true")
    resolve_research_risk(rules, rules_name)  # inheritance conflicts fail here, before any run
    return PortfolioConfig(**values, mode=mode, enabled_strategies=lists["enabled_strategies"],
                           benchmark_strategies=lists["benchmark_strategies"])


# ---------------------------------------------------------------- research inheritance

# risk-section key of a research_only strategy <- its source in the top-level portfolio
# section. Precedence (offline research only): the portfolio is authoritative. A key the
# strategy leaves out is inherited; a key it repeats must be EQUAL, otherwise ConfigError
# (a conflict is rejected, never silently overridden). Live-eligible strategies are not
# touched (their own risk sections stay the only source, as the live bot reads them).
INHERITED_RISK = {"capital_usd": "capital_usd", "daily_profit_target_usd": "daily_profit_target_usd",
                  "max_daily_loss": "max_daily_loss_usd"}
INHERITED_COSTS = ("commission_per_share", "commission_min_usd", "commission_max_pct_of_value",
                   "fees_per_share")


def resolve_research_risk(rules: dict, rules_name: str = "rules.json") -> dict:
    """A deep copy of rules in which every research_only strategy's capital, daily profit
    target, daily loss limit and cost model come from rules["portfolio"]. The strategy's
    exit_slippage_bps (its modelled exit cost) inherits half_spread_bps + slippage_bps, the
    same total the simulator applies to an exit fill, so nothing is counted twice.
    Unchanged copy when there is no portfolio section."""
    import copy
    out = copy.deepcopy(rules)
    port = rules.get("portfolio")
    if not isinstance(port, dict):
        return out
    pcosts = {**TransactionCosts().__dict__, **(port.get("costs") or {})}
    for key, section in (out.get("strategies") or {}).items():
        if not (isinstance(section, dict) and section.get("research_only") is True):
            continue
        risk = section.setdefault("risk", {})
        wanted = {k: port[src] for k, src in INHERITED_RISK.items() if src in port}
        for k, v in wanted.items():
            if k in risk and risk[k] is not None and float(risk[k]) != float(v):
                raise ConfigError(f"{rules_name} strategies.{key}.risk.{k} {risk[k]!r} conflicts with "
                                  f"portfolio.{INHERITED_RISK[k]} {v!r}: remove it from the strategy "
                                  "(inherited) or make the values equal")
            risk[k] = v
        costs = dict(risk.get("costs") or {})
        want_costs = {k: pcosts[k] for k in INHERITED_COSTS}
        want_costs["exit_slippage_bps"] = pcosts["half_spread_bps"] + pcosts["slippage_bps"]
        for k, v in want_costs.items():
            if k in costs and float(costs[k]) != float(v):
                raise ConfigError(f"{rules_name} strategies.{key}.risk.costs.{k} {costs[k]!r} conflicts "
                                  f"with the portfolio cost model ({v!r}"
                                  + (", = half_spread_bps + slippage_bps" if k == "exit_slippage_bps" else "")
                                  + "): remove it from the strategy (inherited) or make the values equal")
            costs[k] = v
        risk["costs"] = costs
    return out


# ---------------------------------------------------------------- the controller

def us_trading_day(day: dt.date) -> bool:
    """A US equity session per market/market_calendar.py (holidays excluded); a date the
    calendar does not cover falls back to Monday-Friday."""
    from paperbot.market import market_calendar
    s = market_calendar.session(day)
    return s.trading if s.kind != "unknown" else day.weekday() < 5


@dataclasses.dataclass
class Decision:
    approved: bool
    quantity: int
    code: str  # "approved" | "approved_reduced" | a rejection code (REJECTIONS)
    detail: str = ""
    order_id: str | None = None


REJECTIONS = {
    "daily_target_latched": "the daily profit target latched: no entries until the next session",
    "daily_loss_halt": "the daily loss limit halted entries until the next session",
    "research_only_violation": "a live (non-simulated) request reached the research controller",
    "max_open_positions": "the portfolio already holds max_open_positions positions (incl. pending)",
    "duplicate_symbol": "a strategy already holds or is buying the symbol",
    "insufficient_cash": "available cash after pending entries and costs buys less than one share",
    "strategy_allocation": "the strategy's deployed + pending capital is at its allocation cap",
    "daily_risk_budget": "the risk to the stop exceeds what is left of today's loss budget",
    "invalid_request": "quantity, price or stop is not valid for a long entry",
}


class PortfolioController:
    """Simulated shared-capital accounting and daily profit/loss control.

    Every method is deterministic. `simulated=True` is required: the controller refuses to
    account for anything else (research-only enforcement)."""

    def __init__(self, cfg: PortfolioConfig, state_path: Path | None = None,
                 is_trading_day=None, simulated: bool = True):
        if not simulated:
            raise ConfigError(REJECTIONS["research_only_violation"])
        self.cfg, self.state_path = cfg, state_path
        self.is_trading_day = is_trading_day or us_trading_day
        loaded = self._load() if state_path is not None else None
        self.s = loaded or {
            "session": None, "cash": cfg.capital_usd, "starting_capital": cfg.capital_usd,
            "realized_total": 0.0, "realized_today": 0.0, "costs_today": 0.0,
            "day_start_equity": cfg.capital_usd, "positions": {}, "pending": {},
            "target_latched": False, "loss_latched": False, "latch": None, "next_id": 1,
            "log": []}

    # ------------------------------------------------------------ persistence
    def _load(self) -> dict | None:
        if self.state_path is None or not self.state_path.exists():
            return None
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        for key in ("cash", "positions", "pending", "target_latched", "loss_latched", "session"):
            if key not in state:
                raise ValueError(f"{self.state_path}: portfolio state is missing {key!r}")
        return state

    def save(self):
        if self.state_path is not None:
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.s, sort_keys=True), encoding="utf-8")
            for attempt in range(20):  # Windows: a scanner may briefly lock the target file
                try:
                    tmp.replace(self.state_path)
                    return
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)

    def _note(self, when, event: str, **data):
        self.s["log"].append({"time": str(when), "event": event, **data})

    # ------------------------------------------------------------ accounting
    @staticmethod
    def _key(strategy: str, symbol: str) -> str:
        return f"{strategy}|{symbol}"

    @property
    def positions(self) -> dict:
        return self.s["positions"]

    @property
    def pending(self) -> dict:
        return self.s["pending"]

    @property
    def cash(self) -> float:
        return self.s["cash"]

    @property
    def market_value(self) -> float:
        return sum(p["qty"] * p["last"] for p in self.positions.values())

    @property
    def equity(self) -> float:
        """Cash plus open positions at their last price (losses reduce it; never reset)."""
        return self.cash + self.market_value

    @property
    def deployed(self) -> float:
        return sum(p["qty"] * p["avg_cost"] for p in self.positions.values())

    @property
    def pending_usd(self) -> float:
        return sum(o["reserved"] for o in self.pending.values())

    @property
    def available_cash(self) -> float:
        return self.cash - self.pending_usd

    @property
    def unrealized(self) -> float:
        return sum(p["qty"] * (p["last"] - p["avg_cost"]) for p in self.positions.values())

    @property
    def liquidation_cost(self) -> float:
        """ESTIMATED cost to sell every open position at its last price now."""
        c = self.cfg.costs
        return sum(c.per_order(p["qty"], p["last"]) for p in self.positions.values() if p["qty"] > 0)

    @property
    def daily_pnl_estimate(self) -> float:
        """Today's P&L the daily controller compares with its thresholds: the equity change
        since the session start, less the estimated liquidation cost (net_of_liquidation)."""
        pnl = self.equity - self.s["day_start_equity"]
        if self.cfg.daily_target_basis == "net_of_liquidation":
            pnl -= self.liquidation_cost
        return pnl

    @property
    def open_risk(self) -> float:
        """Dollars lost if every open position and pending entry stopped out at its stop."""
        pos = sum(p["qty"] * max(p["last"] - p["stop"], 0) for p in self.positions.values())
        pend = sum((o["qty"] - o["filled"]) * max(o["limit"] - o["stop"], 0) for o in self.pending.values())
        return pos + pend

    @property
    def remaining_daily_risk(self) -> float:
        """What is left of max_daily_loss_usd after today's estimated P&L (if negative) and
        the risk already committed to open positions and pending entries."""
        return self.cfg.max_daily_loss_usd + min(self.daily_pnl_estimate, 0.0) - self.open_risk

    def snapshot(self) -> dict:
        return {"session": self.s["session"], "starting_capital": round(self.s["starting_capital"], 2),
                "equity": round(self.equity, 2), "cash": round(self.cash, 2),
                "available_cash": round(self.available_cash, 2), "deployed": round(self.deployed, 2),
                "pending": round(self.pending_usd, 2), "realized_total": round(self.s["realized_total"], 2),
                "realized_today": round(self.s["realized_today"], 2),
                "unrealized": round(self.unrealized, 2),
                "estimated_liquidation_cost": round(self.liquidation_cost, 2),
                "daily_pnl_estimate": round(self.daily_pnl_estimate, 2),
                "remaining_daily_risk": round(self.remaining_daily_risk, 2),
                "target_latched": self.s["target_latched"], "loss_latched": self.s["loss_latched"]}

    # ------------------------------------------------------------ sessions
    def start_session(self, day: dt.date):
        """Begin `day`. Latches reset only at a NEW valid trading session; equity carries over
        (a loss yesterday means less capital today). A non-trading day changes nothing."""
        if not self.is_trading_day(day):
            return False
        if self.s["session"] == day.isoformat():
            return False  # a restart inside the same session keeps every latch
        self.s.update({"session": day.isoformat(), "realized_today": 0.0, "costs_today": 0.0,
                       "day_start_equity": self.equity, "target_latched": False,
                       "loss_latched": False, "latch": None})
        self._note(day, "session_start", equity=round(self.equity, 2))
        self.save()
        return True

    # ------------------------------------------------------------ entries
    def request_entry(self, strategy: str, symbol: str, qty: int, limit: float, stop: float,
                      when=None) -> Decision:
        """Reserve cash for a simulated BUY. Quantity may be reduced to what the shared
        allocation allows (partial allocation); every rejection has a code."""
        if self.s["target_latched"]:
            return Decision(False, 0, "daily_target_latched", REJECTIONS["daily_target_latched"])
        if self.s["loss_latched"]:
            return Decision(False, 0, "daily_loss_halt", REJECTIONS["daily_loss_halt"])
        if not (isinstance(qty, int) and qty > 0 and limit > 0 and 0 < stop < limit):
            return Decision(False, 0, "invalid_request", REJECTIONS["invalid_request"])
        key = self._key(strategy, symbol)
        # one position per SYMBOL across every strategy: two strategies holding the same
        # stock would double the single-name exposure the per-position cap is meant to limit
        if (any(p["symbol"] == symbol for p in self.positions.values())
                or any(o["symbol"] == symbol for o in self.pending.values())):
            return Decision(False, 0, "duplicate_symbol", REJECTIONS["duplicate_symbol"])
        if len(self.positions) + len(self.pending) >= self.cfg.max_open_positions:
            return Decision(False, 0, "max_open_positions", REJECTIONS["max_open_positions"])
        c = self.cfg.costs
        equity = max(self.equity, 0.0)
        mine = (sum(p["qty"] * p["avg_cost"] for k, p in self.positions.items() if k.startswith(strategy + "|"))
                + sum(o["reserved"] for o in self.pending.values() if o["strategy"] == strategy))
        caps = {
            "available_cash": self.available_cash,
            "max_position_pct": equity * self.cfg.max_position_pct / 100,
            "strategy_allocation": equity * self.cfg.max_strategy_allocation_pct / 100 - mine,
        }
        per_share = c.buy_price(limit) + c.commission(qty, limit) / qty
        allowed = qty
        binding = None
        for name, usd in caps.items():
            n = math.floor(max(usd, 0.0) / per_share)
            if n < allowed:
                allowed, binding = n, name
        if self.cfg.enforce_daily_risk_budget:
            budget = self.remaining_daily_risk
            n = math.floor(max(budget, 0.0) / (limit - stop)) if limit > stop else 0
            if n < allowed:
                allowed, binding = n, "daily_risk_budget"
        if allowed < 1:
            code = {"available_cash": "insufficient_cash", "max_position_pct": "insufficient_cash",
                    "strategy_allocation": "strategy_allocation",
                    "daily_risk_budget": "daily_risk_budget"}[binding]
            return Decision(False, 0, code, f"{REJECTIONS[code]} ({binding} binds)")
        order_id = f"P{self.s['next_id']}"
        self.s["next_id"] += 1
        reserved = allowed * c.buy_price(limit) + c.commission(allowed, limit)
        self.pending[order_id] = {"key": key, "strategy": strategy, "symbol": symbol, "qty": allowed,
                                  "filled": 0, "limit": limit, "stop": stop, "reserved": reserved}
        self._note(when, "entry_reserved", order=order_id, key=key, qty=allowed)
        self.save()
        code = "approved" if allowed == qty else "approved_reduced"
        return Decision(True, allowed, code, f"{binding} binds" if binding else "", order_id)

    def fill_entry(self, order_id: str, qty: int, price: float, when=None):
        """A (partial) fill of a pending entry at `price` (already including spread and
        slippage). Commission is charged on this fill; the reservation shrinks."""
        o = self.pending[order_id]
        qty = min(qty, o["qty"] - o["filled"])
        if qty <= 0:
            return
        commission = self.cfg.costs.commission(qty, price)
        self.s["cash"] -= qty * price + commission
        self.s["costs_today"] += commission
        p = self.positions.setdefault(o["key"], {"strategy": o["strategy"], "symbol": o["symbol"],
                                                 "qty": 0, "avg_cost": 0.0, "last": price,
                                                 "stop": o["stop"], "commission": 0.0})
        p["avg_cost"] = (p["avg_cost"] * p["qty"] + qty * price) / (p["qty"] + qty)
        p["qty"] += qty
        p["commission"] += commission
        p["last"] = price
        o["filled"] += qty
        remaining = o["qty"] - o["filled"]
        o["reserved"] = remaining * self.cfg.costs.buy_price(o["limit"]) + (
            self.cfg.costs.commission(remaining, o["limit"]) if remaining else 0.0)
        if remaining == 0:
            del self.pending[order_id]
        self._note(when, "entry_fill", order=order_id, qty=qty, price=round(price, 4))
        self.save()

    def cancel_entry(self, order_id: str, reason: str = "", when=None):
        if self.pending.pop(order_id, None) is not None:
            self._note(when, "entry_cancelled", order=order_id, reason=reason)
            self.save()

    def cancel_all_entries(self, reason: str, when=None) -> list[str]:
        ids = list(self.pending)
        for oid in ids:
            self.cancel_entry(oid, reason, when)
        return ids

    # ------------------------------------------------------------ exits and marks
    def mark(self, prices: dict, when=None):
        for p in self.positions.values():
            if p["symbol"] in prices and prices[p["symbol"]]:
                p["last"] = float(prices[p["symbol"]])

    def exit(self, strategy: str, symbol: str, qty: int, price: float, when=None,
             reason: str = "") -> float:
        """Sell `qty` at `price` (already including spread and slippage); returns the
        realized net P&L of those shares (proceeds - cost basis - entry and exit commissions)."""
        key = self._key(strategy, symbol)
        p = self.positions.get(key)
        if p is None or qty <= 0:
            return 0.0
        qty = min(qty, p["qty"])
        commission = self.cfg.costs.commission(qty, price)
        entry_commission = p["commission"] * qty / p["qty"]  # this lot's share of the buy fee
        p["commission"] -= entry_commission
        realized = qty * (price - p["avg_cost"]) - commission - entry_commission
        self.s["cash"] += qty * price - commission
        self.s["realized_total"] += realized
        self.s["realized_today"] += realized
        self.s["costs_today"] += commission
        p["qty"] -= qty
        if p["qty"] == 0:
            del self.positions[key]
        self._note(when, "exit", key=key, qty=qty, price=round(price, 4), realized=round(realized, 2),
                   reason=reason)
        self.save()
        return realized

    # ------------------------------------------------------------ the daily controller
    def check_daily(self, when=None) -> list[str]:
        """Compare the estimated net daily P&L with the thresholds. Returns the actions the
        caller must carry out now: "cancel_entries", "liquidate_all" (target with
        flatten_and_halt). Latches persist until the next valid trading session."""
        actions = []
        est = self.daily_pnl_estimate
        if not self.s["target_latched"] and est >= self.cfg.daily_profit_target_usd:
            self.s["target_latched"] = True
            self.s["latch"] = {"kind": "target", "time": str(when), "estimate": round(est, 2),
                               "realized_at_latch": round(self.s["realized_today"], 2)}
            actions.append("cancel_entries")
            if self.cfg.daily_target_action == "flatten_and_halt":
                actions.append("liquidate_all")
            self._note(when, "daily_target_latched", estimate=round(est, 2))
        elif (not self.s["loss_latched"] and not self.s["target_latched"]
              and est <= -self.cfg.max_daily_loss_usd):
            self.s["loss_latched"] = True
            self.s["latch"] = {"kind": "loss", "time": str(when), "estimate": round(est, 2)}
            actions.append("cancel_entries")  # protective exits keep working
            self._note(when, "daily_loss_halt", estimate=round(est, 2))
        if actions:
            self.save()
        return actions

    def liquidate_all(self, prices: dict, when=None, reason: str = "daily target") -> float:
        """Simulated liquidation of every open position at `prices` (a raw price, e.g.
        the next bar's open; spread and slippage are applied here). Returns realized net."""
        total = 0.0
        for key, p in list(self.positions.items()):
            raw = prices.get(p["symbol"], p["last"])
            total += self.exit(p["strategy"], p["symbol"], p["qty"], self.cfg.costs.sell_price(raw),
                               when, reason)
        if self.s["latch"] is not None:
            self.s["latch"]["realized_after_liquidation"] = round(self.s["realized_today"], 2)
            self.save()
        return total
