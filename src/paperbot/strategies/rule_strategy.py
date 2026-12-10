"""The one generic strategy: runs any rules.json strategy profile.

configure(profile) is called by the runner after the start-up selector chose a
strategy and before it connects; load_profile() falls back to the saved choice
(scheduled runs) on first use. decide() is called every pass and returns
requests (core/risk.py) that the runner sends through the risk guard.

Each pass, in priority order (only for the strategy's own orders and state):
  1. Reconcile: every position this strategy owns has a protective SELL STP at
     IBKR sized to the shares not already covered by a working exit; a missing
     stop is re-created (ALERT), a stop whose position is gone is cancelled.
     Runs at any hour.
  2. Regular hours, before force close: manage blocks (breakeven, swing-low
     trail, partial profit with retries).
  3. From time_filter.force_close_et (force_close exit): flatten with a
     marketable SELL in the stop's OCA group, re-priced until flat. Before
     that, signal exits (close_above_sma, time_stop, ...) close single
     positions the same way. A multi_day strategy has no force close and
     holds overnight on its GTC stops.
  "Regular hours" come from the US market calendar (market/market_calendar.py):
  weekends, holidays and days the calendar does not cover are protect-only
  (step 1 only), and on an early close the session ends at 13:00 ET with the
  strategy's late times moved earlier (profile.for_session).
  4. In the entry window (inclusive, to the minute): scan the universe once per
     bar of the strategy's timeframe within a time budget, run the entry blocks
     (cheapest first, first failure stops) and size passing signals with
     core/sizing.py. Entries are GTD and expire one minute after the window;
     the sweep cancels any still working.

Every evaluation is appended to the strategy's safety_log.jsonl. Limit prices
come from live quotes (core/market_data.py); signals from completed bars. A
block that crashes (a bug or unexpected data) fails that symbol cleanly instead
of aborting the pass. The entry-scan position belongs to one strategy key and
restarts when the running strategy changes.
"""
import dataclasses
import datetime as dt
import json
import logging
import re
import time
from pathlib import Path

from ib_async import IB

from paperbot import paths
from paperbot.blocks.context import RESULT_DEFAULTS, DataFail, EvalContext, Fail
from paperbot.core import market_data as md
from paperbot.core import orders, selector
from paperbot.core import profile as profiles
from paperbot.core.account import buying_power_usd, net_liquidation_usd
from paperbot.core.common import ET, RTH_CLOSE, RTH_OPEN, log, warn_once
from paperbot.core.orders import Working
from paperbot.core.risk import OrderIntent, capital_view, deployed_usd
from paperbot.core.sizing import size_entry
from paperbot.market import market_calendar
from paperbot.market import universe as index_universe
from paperbot.runtime import runstate
from paperbot.runtime.runstate import StateCorrupt, read_json_state, write_json_atomic

RULES_FILE = paths.RULES_FILE
CONFIG_FILE = paths.CONFIG_FILE
WATCHLIST_FILE = paths.WATCHLIST_FILE  # today's gappers from morning_prefilter.py
STATE: Path | None = None  # None = the profile's state file (tests point it elsewhere)
SAFETY_LOG: Path | None = None  # None = the profile's safety log
ACTIVE: str | None = None  # strategy key to load when not configured; None = saved choice
session_for = market_calendar.session_at  # the backtester replaces it (weekday sessions)
SCAN_BUDGET_SECONDS = 10  # max entry-scan time per pass; the scan resumes next pass

_profile: profiles.StrategyProfile | None = None
_scan_key: str | None = None  # strategy the scan position below belongs to
_scan_bar: dt.datetime | None = None
_scan_pos = 0
_scan_list: list[str] = []


# ---------------------------------------------------------------- profile / state

def configure(profile: profiles.StrategyProfile):
    """Run `profile` from now on (called by the runner before it connects)."""
    global _profile, _scan_key, _scan_bar, _scan_pos, _scan_list
    _profile = profile
    _scan_key, _scan_bar, _scan_pos, _scan_list = None, None, 0, []
    log.info("strategy %s (%s) loaded from %s", profile.label, profile.key, RULES_FILE.name)


def load_profile() -> profiles.StrategyProfile:
    """The configured profile; on first use without configure(), the saved choice."""
    if _profile is None:
        config = json.loads(CONFIG_FILE.read_text())
        key = ACTIVE or selector.unattended_key(RULES_FILE)
        try:
            configure(profiles.ensure_live_allowed(profiles.load(key, RULES_FILE, config)))
        except profiles.ConfigError as e:
            log.error("ALERT refusing to start: %s", e)
            raise SystemExit(f"Refusing to start: {e}") from None
    return _profile


def state_path() -> Path:
    return STATE or load_profile().state_file


def safety_log_path() -> Path:
    return SAFETY_LOG or load_profile().safety_log


def load_state() -> dict:
    """Per-position exit state. Fails closed (StateCorrupt) if the file is corrupt."""
    path = state_path()
    state = read_json_state(path) or {}
    state.setdefault("positions", {})  # SYMBOL -> {initial_stop, stop, breakeven, partial_done}
    state.setdefault("entered", {})  # SYMBOL -> date of last entry
    state.setdefault("entry_counts", {})  # SYMBOL -> [date, entries that day]
    if not isinstance(state["positions"], dict) or not isinstance(state["entered"], dict):
        raise StateCorrupt(path, "positions/entered must be objects")
    return state


def _save_state(state: dict):
    write_json_atomic(state_path(), state)


def entries_today(state: dict, symbol: str, today: str) -> int:
    """Entries sent for `symbol` on ET date `today` (an older state has only "entered")."""
    counts = state.get("entry_counts", {}).get(symbol)
    if isinstance(counts, list) and len(counts) == 2 and counts[0] == today:
        return int(counts[1])
    return 1 if state["entered"].get(symbol) == today else 0


def refs() -> tuple[str, str, str]:
    """orderRef tags (entry, stop, exit) of the running strategy."""
    return load_profile().refs


# ---------------------------------------------------------------- universe

def read_symbols(path: Path) -> list[str]:
    """Tickers from a universe/watchlist file: one per line, # starts a comment."""
    lines = (line.split("#")[0].strip().upper() for line in path.read_text().splitlines())
    return [s for s in lines if s]


def watchlist_date(path: Path | None = None) -> dt.date | None:
    """Date in the watchlist header ("# Auto-generated ... at YYYY-MM-DD HH:MM ET")."""
    path = path or WATCHLIST_FILE
    try:
        first = path.read_text().splitlines()[0]
    except (FileNotFoundError, IndexError):
        return None
    match = re.search(r" at (\d{4}-\d{2}-\d{2}) ", first)
    return dt.date.fromisoformat(match.group(1)) if match else None


def watchlist_index(path: Path | None = None) -> str:
    """Index in the watchlist header ("# Index: Nasdaq-100"); lists written before the
    index was recorded were always S&P 500."""
    path = path or WATCHLIST_FILE
    try:
        header = path.read_text().splitlines()[:8]
    except FileNotFoundError:
        return "S&P 500"
    for line in header:
        match = re.match(r"# Index: (.+?)\s*$", line)
        if match:
            return match.group(1)
    return "S&P 500"


def _universe(profile: profiles.StrategyProfile, today: dt.date) -> list[str]:
    """The symbols to scan today: today's watchlist when it was built for this strategy's
    index, else the fallback list."""
    universe = profile.universe
    if "symbols" in universe:
        return list(universe["symbols"])
    if "file" in universe:
        return read_symbols(paths.CONFIG_DIR / universe["file"])
    fallback = paths.CONFIG_DIR / universe.get("fallback_file", "universe.txt")
    index = index_universe.label(index_universe.indexes_of(universe))
    if watchlist_date() == today:
        built_for = watchlist_index()
        if index_universe.parse_label(built_for) == index_universe.parse_label(index):
            warn_once(f"watchlist:{today}", logging.INFO, "scanning %s (generated today, %s)",
                      WATCHLIST_FILE.name, index)
            return read_symbols(WATCHLIST_FILE)
        warn_once(f"watchlist-index:{today}:{built_for}", logging.WARNING,
                  "%s was generated for %s but this strategy screens %s; scanning %s until "
                  "the next prefilter run", WATCHLIST_FILE.name, built_for, index, fallback.name)
    else:
        warn_once(f"no-watchlist:{today}", logging.WARNING,
                  "%s not generated today (run morning_prefilter.py after 9:30 ET); "
                  "scanning %s instead", WATCHLIST_FILE.name, fallback.name)
    if not fallback.exists():
        warn_once("universe", logging.WARNING,
                  "%s missing: add the %s symbols (one per line) to scan for entries",
                  fallback.name, index)
        return []
    return read_symbols(fallback)


# ---------------------------------------------------------------- decide

def _now() -> dt.datetime:
    return dt.datetime.now(ET)


def decide(ib: IB, account: str, target_hit: bool = False) -> list:
    """This pass's requests. target_hit (the risk guard reached today's
    daily_profit_target_usd): an intraday strategy flattens now through the force
    close; a multi_day strategy keeps its stops and exit rules. Neither enters."""
    profile = load_profile()
    if ACTIVE and profile.key != ACTIVE:
        log.error("ALERT strategy mismatch: running %s but %s is selected; pass skipped",
                  profile.key, ACTIVE)
        raise RuntimeError(f"strategy mismatch: {profile.key} != {ACTIVE}")
    now = _now()
    held = {p.contract.symbol.upper(): p for p in ib.positions(account)
            if p.contract.secType == "STK" and p.position > 0}
    working = orders.working_orders(ib, profile.refs)
    state = load_state()
    orders.adopt_and_forget(state, held, working)

    day = session_for(now)
    _note_session(day)
    profile = profiles.for_session(profile, day)  # early close: late times moved earlier
    tf = profile.time_filter
    close_at = tf.force_close_time()
    session = day.is_open(now)
    # daily profit target: "flatten" closes intraday positions now; "halt_new_entries"
    # only stops entries and leaves each position to its own stop / target / EOD close
    target_close = (session and target_hit and profile.holding == "intraday"
                    and profile.limits.daily_target_action == "flatten")
    force_close = target_close or (session and close_at is not None and now.time() >= close_at)
    # an intraday position still held from an earlier day (missed force close) is
    # flattened from CARRY_OVER_AFTER past the open; it gets no stop raise, partial or
    # exit signal, and the rest of the book carries on normally
    carry = {} if force_close or not session else _carried_over(profile, state, held, now, day)
    today = {s: p for s, p in held.items() if s not in carry}
    bars: dict[str, list] = {}
    if session and not force_close and profile.manage:
        bars = {s: md.rth_bars(ib, s, now, profile.timeframe)
                for s in today if s in state["positions"]}
        orders.raise_stops(profile, state, today, working, bars)

    requests = orders.cancel_orphan_stops(held, working)
    if session and now >= tf.entry_cutoff(now):
        requests += orders.sweep_entries(working)
    if force_close:
        why = "daily target" if target_close and not (close_at and now.time() >= close_at) \
            else "force close"
        closing = orders.force_close(ib, profile, state, held, working, now, why)
        # symbols being force-closed get no new stop next to their closing SELL
        closed = {r.symbol for r in closing if isinstance(r, OrderIntent)}
        requests += orders.reconcile_stops(state, {s: p for s, p in held.items()
                                                   if s not in closed}, working)
        requests += closing
    else:
        exits = orders.signal_exits(ib, profile, state, today, working, now) if session else []
        if carry:
            exits += orders.force_close(ib, profile, state, carry, working, now, "carry-over")
        # symbols being closed by an exit signal or carry-over close get no new stop
        # next to their SELL
        closed = {r.symbol for r in exits if isinstance(r, OrderIntent)}
        requests += orders.reconcile_stops(state, {s: p for s, p in held.items()
                                                   if s not in closed}, working)
        requests += exits
    if session and not force_close:
        requests += orders.partial_profits(ib, profile, state, today, working, bars)
        if tf.in_entry_window(now) and not target_hit:
            requests += _find_entries(ib, account, profile, state, held, working, now)
    elif not session and profile.holding == "intraday":
        for symbol in held:
            if symbol in state["positions"] and now.time() >= (day.close or RTH_CLOSE):
                warn_once(f"overnight:{symbol}:{now.date()}", logging.ERROR,
                          "ALERT %s still open after the close; protective stop kept at IBKR",
                          symbol)
                w = working.get(symbol, Working())
                if w.exits or w.entries:
                    warn_once(f"live-after-close:{symbol}:{now.date()}", logging.ERROR,
                              "ALERT %s: a DAY entry/exit is still live after the close; the "
                              "stop is restored only once IBKR confirms it dead", symbol)
    _save_state(state)
    md.release_quotes(ib, set(held) | set(working))
    return orders.dedupe_cancels(requests)


CARRY_OVER_AFTER = dt.timedelta(minutes=5)  # 09:35 ET: after the opening auction


def _carried_over(profile, state: dict, held: dict, now: dt.datetime,
                  day: market_calendar.Session) -> dict:
    """Positions an intraday strategy owns that were opened before today (the force
    close missed them, e.g. the PC was down), once CARRY_OVER_AFTER past the open.
    Positions without a known open date are left to the normal flow."""
    if profile.holding != "intraday" or day.open is None:
        return {}
    start = dt.datetime.combine(day.day, day.open, ET) + CARRY_OVER_AFTER
    if now.astimezone(ET) < start:
        return {}
    carry = {}
    for symbol, pos in held.items():
        st = state["positions"].get(symbol)
        opened = orders._opened(state, symbol, st) if st is not None else None
        if opened is not None and opened < day.day:
            carry[symbol] = pos
    if carry:
        warn_once(f"carry-over:{day.day}", logging.ERROR,
                  "ALERT %s held from an earlier day by an intraday strategy; closing it now",
                  ", ".join(sorted(carry)))
    return carry


def _note_session(day: market_calendar.Session):
    """Log once per day why the session is closed or shortened."""
    key = f"session:{day.day}"
    if day.kind == "unknown":
        warn_once(key, logging.ERROR, "ALERT market calendar: %s; no entries, exits or force "
                  "closes today (protective stops are still reconciled)", day.describe())
    elif day.kind == "holiday":
        warn_once(key, logging.INFO, "market closed today: %s; protect-only", day.describe())
    elif day.kind == "early_close":
        warn_once(key, logging.WARNING, "early close today: %s; late strategy times move "
                  "earlier to keep their distance to the close", day.describe())


def _bar_start(now: dt.datetime, bar: dt.timedelta) -> dt.datetime:
    minutes = max(1, int(bar.total_seconds() // 60))
    floor = (now.hour * 60 + now.minute) // minutes * minutes
    return now.replace(hour=floor // 60, minute=floor % 60, second=0, microsecond=0)


def _find_entries(ib, account, profile, state, held, working, now) -> list:
    """Scan the universe once per bar, at most SCAN_BUDGET_SECONDS per pass."""
    global _scan_key, _scan_bar, _scan_pos, _scan_list
    bar_start = _bar_start(now, profile.scan_every)
    universe = _universe(profile, now.date())
    if bar_start != _scan_bar or universe != _scan_list or profile.key != _scan_key:
        # new bar, the list changed (e.g. the morning watchlist just arrived),
        # or another strategy is running now: start the scan over
        _scan_key, _scan_bar, _scan_pos, _scan_list = profile.key, bar_start, 0, universe
    if _scan_pos >= len(universe):
        return []

    max_positions = profile.limits.max_concurrent_positions or len(universe)
    busy = set(held) | {s for s, w in working.items() if w.entries}
    net_liq = net_liquidation_usd(ib, account)
    if len(busy) >= max_positions or not net_liq:
        return []
    buying_power = buying_power_usd(ib, account)
    net_liq, buying_power = _capital(profile, held.values(), working, net_liq, buying_power)
    if not buying_power or buying_power <= 0:
        if buying_power is not None and profile.limits.capital_usd is not None:
            log.info("capital_usd %.0f fully deployed; entry scan skipped",
                     profile.limits.capital_usd)
        else:
            warn_once(f"buying-power:{now.date()}", logging.WARNING,
                      "buying power unavailable (or zero); entry scan skipped")
        return []
    good_till = profile.time_filter.entry_cutoff(now)
    # capital already in long positions and working BUYs (position_sizing exposure cap)
    deployed = (deployed_usd(held.values(), [t for w in working.values() for t in w.entries])
                if profile.limits.position_sizing is not None else 0.0)

    intents, deadline = [], time.monotonic() + SCAN_BUDGET_SECONDS
    while _scan_pos < len(universe):
        if time.monotonic() >= deadline:
            log.info("entry scan paused at %d/%d (time budget); resuming next loop",
                     _scan_pos, len(universe))
            break
        if runstate.stop_requested() or len(busy) + len(intents) >= max_positions:
            break
        if _now() >= good_till:
            log.info("entry scan stopped at %d/%d: entry window closed", _scan_pos, len(universe))
            break
        symbol = universe[_scan_pos]
        _scan_pos += 1
        if (symbol in busy or entries_today(state, symbol, now.date().isoformat())
                >= profile.max_entries_per_symbol_per_day):
            continue
        signal = evaluate(ib, symbol, profile, now)
        if not signal["pass"]:
            continue
        quote = md.quote(ib, symbol)
        if quote is None:
            log.warning("signal %s skipped: no live quote to price the entry", symbol)
            continue
        intent = _size_entry(symbol, signal, profile, net_liq, buying_power, quote[1], good_till,
                             deployed)
        if intent:
            log.info("signal %s: %s", symbol, intent.reason)
            intents.append(intent)
            buying_power -= intent.quantity * intent.limit_price  # for the next signal
            deployed += intent.quantity * intent.limit_price
    return intents


# ---------------------------------------------------------------- evaluate

def _log_safety(result: dict):
    """Append one evaluation result to the strategy's safety_log.jsonl."""
    path = safety_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(result, default=str) + "\n")


# Research funnel attribution of the latest evaluate() failure (block type, its role and
# whether it was missing data). Kept outside the result so the result (and the safety log)
# is unchanged; read by the backtest simulator right after evaluate(). Never decides anything.
LAST_FAILURE: dict = {}


def evaluate(ib: IB, symbol: str, profile: profiles.StrategyProfile, now: dt.datetime) -> dict:
    """Run the profile's entry blocks for one symbol, in order.

    Returns {"symbol", "time", "pass", "reasons", "price", "stop", "gap", "rvol"}.
    Checks stop at the first failure; `reasons` lists every check passed plus the
    failing one ("FAIL ..."). On a pass the stop block sets "stop". Each result is
    also appended to the safety log.
    """
    LAST_FAILURE.clear()
    result = {"symbol": symbol, "time": now.isoformat(timespec="seconds"),
              **RESULT_DEFAULTS, "reasons": []}
    reasons = result["reasons"]

    def done(failure: str | None = None) -> dict:
        if failure:
            reasons.append(f"FAIL {failure}")
        result["pass"] = bool(failure is None)
        _log_safety(result)
        return result

    contract = md.contract(ib, symbol)
    if contract is None:
        return done("contract not found at IBKR")
    ctx = EvalContext(ib, contract, symbol, now, profile, result)
    block = None
    try:
        for block in profile.entry:
            reason = block.check(ctx)
            if reason:
                reasons.append(reason)
        block = profile.stop
        result["stop"] = profile.stop.compute(ctx)
    except Fail as failure:
        # research funnel attribution (never changes the decision): which block failed,
        # its role (safety / setup / trigger, "stop" for the stop block) and whether
        # the failure was missing data rather than a rejection
        LAST_FAILURE.update(symbol=symbol, block=getattr(block, "type", None),
                            role="stop" if block is profile.stop else getattr(block, "role", None),
                            data=isinstance(failure, DataFail))
        return done(str(failure))
    except Exception as e:  # noqa: BLE001 - a broken block fails the symbol, not the pass
        name = getattr(block, "type", "block")
        log.warning("%s: %s block error %r; symbol skipped", symbol, name, e)
        return done(f"{name}: error {e!r}")
    return done()


def check_symbol(ib: IB, account: str, symbol: str) -> dict:
    """Single-symbol dry check (--check-only). Never returns orders.

    Order: position dedupe, entry window, then every entry block via evaluate().
    A passing result also shows the quantity the bot would buy.
    """
    now = _now()
    day = session_for(now)
    profile = profiles.for_session(load_profile(), day)
    symbol = symbol.upper()
    tf = profile.time_filter
    window = tf.window()

    def early(why: str) -> dict:
        result = {"symbol": symbol, "time": now.isoformat(timespec="seconds"), "pass": False,
                  "reasons": [f"FAIL {why}"], "price": 0.0}
        _log_safety(result)
        return result

    held = {p.contract.symbol.upper(): p.position for p in ib.positions(account)
            if p.contract.secType == "STK" and p.position > 0}
    if symbol in held:
        return early(f"already in position ({held[symbol]:g} shares)")
    if orders.working_orders(ib, profile.refs).get(symbol, Working()).entries:
        return early("entry order already working")
    done = entries_today(load_state(), symbol, now.date().isoformat())
    if done >= profile.max_entries_per_symbol_per_day:
        return early("already entered today" if profile.max_entries_per_symbol_per_day == 1
                     else f"already entered {done} times today "
                          f"(max {profile.max_entries_per_symbol_per_day})")
    if not day.is_open(now):
        return early(f"market closed: {day.describe()} (now {now:%a %H:%M} ET)")
    if not tf.in_entry_window(now):
        return early(f"outside entry window {window} (now {now:%a %H:%M} ET)")

    result = evaluate(ib, symbol, profile, now)
    result["reasons"][:0] = ["no existing position", f"time gate ok ({window})"]
    longs = [p for p in ib.positions(account) if p.contract.secType == "STK" and p.position > 0]
    net_liq, buying_power = _capital(profile, longs, orders.working_orders(ib, profile.refs),
                                     net_liquidation_usd(ib, account),
                                     buying_power_usd(ib, account))
    if result["pass"] and net_liq and buying_power:
        quote = md.quote(ib, symbol)
        intent = (_size_entry(symbol, result, profile, net_liq, buying_power, quote[1])
                  if quote else None)
        result["quantity"] = intent.quantity if intent else 0
    return result


def _capital(profile: profiles.StrategyProfile, positions, working: dict,
             net_liq: float | None, buying_power: float | None):
    """(net liquidation, buying power) for sizing, under the risk section's capital_usd:
    every long stock position in the account and the strategy's working BUYs count as
    deployed. Unchanged without capital_usd."""
    if profile.limits.capital_usd is None:
        return net_liq, buying_power
    buys = [t for w in working.values() for t in w.entries]
    deployed = deployed_usd(positions, buys)
    return capital_view(profile.limits, net_liq, buying_power, deployed)


def _entry_reason(profile: profiles.StrategyProfile, signal: dict) -> str:
    fields = {k: signal.get(k) for k in ("price", "stop", "gap", "rvol")}
    try:
        return profile.entry_reason.format(label=profile.label, **fields)
    except (KeyError, ValueError, TypeError):
        return f"{profile.label}: stop {signal['stop']:.2f}"


def _size_entry(symbol: str, signal: dict, profile: profiles.StrategyProfile, net_liq: float,
                buying_power: float, ask: float,
                good_till: dt.datetime | None = None, deployed: float = 0.0) -> OrderIntent | None:
    """core/sizing.size_entry with this strategy's limits and order note."""
    return size_entry(symbol, signal, profile.limits, net_liq, buying_power, ask,
                      _entry_reason(profile, signal), good_till, deployed)


def with_limits(profile: profiles.StrategyProfile, **changes) -> profiles.StrategyProfile:
    """A copy of `profile` with some limits changed (what-if sizing, tests)."""
    return dataclasses.replace(profile, limits=dataclasses.replace(profile.limits, **changes))


def on_sent(intent: OrderIntent):
    """Called by the runner after an order is really sent (not in dry run)."""
    state = load_state()
    symbol = intent.symbol.upper()
    if intent.action == "BUY":
        state["positions"][symbol] = {"initial_stop": intent.stop_price,
                                      "stop": intent.stop_price,
                                      "breakeven": False, "partial_done": False,
                                      "opened_at": dt.datetime.now(ET).isoformat(timespec="seconds")}
        today = dt.datetime.now(ET).date().isoformat()
        state["entry_counts"][symbol] = [today, entries_today(state, symbol, today) + 1]
        state["entered"][symbol] = today
    elif intent.reason == "partial profit" and symbol in state["positions"]:
        st = state["positions"][symbol]
        basis = st.pop("partial_basis", None)
        if basis is None:
            st["partial_done"] = True  # no share count to settle against: one-shot
        else:
            st["partial_pending"] = basis
            st["partial_attempts"] = st.get("partial_attempts", 0) + 1
    _save_state(state)
