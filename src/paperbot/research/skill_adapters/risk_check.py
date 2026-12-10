"""Adapted from day-trader-skill trader-risk check.py (MIT, see NOTICE.md).

An INDEPENDENT second opinion on simulated entries: the rules are applied in order, each
entry "as if every earlier PASS had filled", so entries that are fine one by one but break
a limit together are caught. Only the entry rules that apply to Paperbot's long-only,
limit-order, no-margin setup are kept (format/options/crypto/short rules are moot here).

Rules (all thresholds are inputs, nothing hard-coded):
  size          notional above max_order_usd
  cash          notional (+ commission) above the cash left (no margin)
  position      notional above max_position_pct of the account
  stop          missing stop, or stop at/above the entry
  loss          qty x (entry - stop) above max_loss_per_trade_usd
  reward:risk   (target - entry) / (entry - stop) below min_reward_risk (when a target is given)
  daily loss    the sum of the max losses at the stops of today's earlier entries plus this
                one above max_daily_loss_usd (the original counts every entry in full)
  trades        max_trades_per_day entries already today
  window        entry time before no_entries_before or after no_entries_after (ET "HH:MM")
"""
import datetime as dt


def check(entries: list[dict], rules: dict, cash: float, account: float) -> list[dict]:
    """entries: [{"time": datetime ET, "symbol", "qty", "entry", "stop", "target"?,
    "commission"?}], in time order (one session). Returns one verdict per entry:
    {"symbol", "time", "verdict": "PASS"|"BLOCK", "reasons": [...]}."""
    out, used_loss, n, cash_left = [], 0.0, 0, cash
    before = dt.time.fromisoformat(rules.get("no_entries_before", "09:45"))
    after = dt.time.fromisoformat(rules.get("no_entries_after", "15:30"))
    open_lots: list[tuple] = []  # (exit time, notional) of PASSed entries that hold cash
    for e in entries:
        # an earlier PASSed entry that has already exited gives its cash back (the original
        # tool checks a batch of new orders; over a simulated day the cash is released)
        for lot in [x for x in open_lots if x[0] is not None and x[0] <= e["time"]]:
            cash_left += lot[1]
            open_lots.remove(lot)
        reasons = []
        qty, entry, stop = e["qty"], e["entry"], e.get("stop")
        notional = qty * entry + e.get("commission", 0.0)
        if rules.get("max_order_usd") is not None and qty * entry > rules["max_order_usd"] + 1e-9:
            reasons.append("size")
        if notional > cash_left + 1e-9:
            reasons.append("cash")
        if rules.get("max_position_pct") is not None and qty * entry > account * rules["max_position_pct"] / 100 + 1e-9:
            reasons.append("position")
        loss = None
        if stop is None or stop >= entry:
            reasons.append("stop")
        else:
            loss = qty * (entry - stop)
            if rules.get("max_loss_per_trade_usd") is not None and loss > rules["max_loss_per_trade_usd"] + 1e-9:
                reasons.append("loss")
            target = e.get("target")
            if target is not None and rules.get("min_reward_risk") is not None:
                if (target - entry) / (entry - stop) < rules["min_reward_risk"] - 1e-9:
                    reasons.append("reward:risk")
            if rules.get("max_daily_loss_usd") is not None and used_loss + loss > rules["max_daily_loss_usd"] + 1e-9:
                reasons.append("daily loss")
        if rules.get("max_trades_per_day") is not None and n >= rules["max_trades_per_day"]:
            reasons.append("trades")
        t = e["time"].time()
        if t < before or t > after:
            reasons.append("window")
        verdict = "BLOCK" if reasons else "PASS"
        if verdict == "PASS":
            n += 1
            used_loss += loss or 0.0
            cash_left -= notional
            open_lots.append((e.get("exit_time"), notional))
        out.append({"symbol": e["symbol"], "time": e["time"].isoformat(), "verdict": verdict,
                    "reasons": reasons})
    return out
