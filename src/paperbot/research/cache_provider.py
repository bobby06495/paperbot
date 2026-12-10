"""Offline, read-only replay of the IBKR historical-data cache.

CacheOnlyProvider serves exactly what IBKR returned earlier and the backtester cached
under backtesting/data_cache/ibkr/. It never connects to IBKR (or any network), never
writes to the cache, and never substitutes another provider: a symbol-day that is not
cached comes back empty and is recorded in `misses`, so a research run reports missing
data instead of silently mixing in Yahoo bars.

MarketData sees `uncached = True` and bypasses the cache writer.
"""
import csv
import datetime as dt
import json
from pathlib import Path

from paperbot import paths
from paperbot.backtesting.data import UTC, Bar, DataProvider


def _safe(symbol: str) -> str:
    return symbol.upper().replace(" ", "_").replace("/", "_")


class CacheOnlyProvider(DataProvider):
    name = "ibkr-cache"
    uncached = True  # MarketData must not wrap it in the (writing) DataCache
    description = ("IBKR historical TRADES bars replayed offline from backtesting/data_cache/ibkr "
                   "(no connection; uncached symbol-days are missing, never filled)")

    def __init__(self, root: Path | None = None):
        self.root = Path(root or paths.BACKTEST_CACHE_DIR) / "ibkr"
        self.misses = {"daily": [], "intraday": {}}
        self._index: dict[tuple[str, str], dict] = {}

    def daily(self, symbol, start, end):
        path = self.root / "1d" / f"{_safe(symbol)}.csv"
        if not path.exists():
            self.misses["daily"].append(symbol)
            return []
        with open(path, newline="", encoding="utf-8") as f:
            bars = [Bar(dt.date.fromisoformat(r["date"]), float(r["open"]), float(r["high"]),
                        float(r["low"]), float(r["close"]), float(r["volume"]))
                    for r in csv.DictReader(f)]
        return [b for b in bars if start <= b.date <= end]

    def _day_index(self, symbol: str, bar: str) -> dict:
        key = (symbol, bar)
        if key not in self._index:
            try:
                self._index[key] = json.loads(
                    (self.root / bar / _safe(symbol) / "_index.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._index[key] = {}
        return self._index[key]

    def intraday(self, symbol, days, bar="5m"):
        index, out = self._day_index(symbol, bar), {}
        folder = self.root / bar / _safe(symbol)
        for day in days:
            meta = index.get(day.isoformat())
            if not meta:
                self.misses["intraday"].setdefault(symbol, []).append(day.isoformat())
                out[day] = []
                continue
            if not meta.get("rows"):
                out[day] = []  # IBKR itself returned no bars (cached as empty)
                continue
            with open(folder / f"{day.isoformat()}.csv", newline="", encoding="utf-8") as f:
                out[day] = [Bar(dt.datetime.fromtimestamp(int(r["ts"]), UTC), float(r["open"]),
                                float(r["high"]), float(r["low"]), float(r["close"]),
                                float(r["volume"])) for r in csv.DictReader(f)]
        return out

    def cached_days(self, symbol: str, bar: str = "5m") -> set[str]:
        return {d for d, m in self._day_index(symbol, bar).items() if m.get("rows")}

    def limitations(self):
        n = sum(len(v) for v in self.misses["intraday"].values())
        notes = ["Offline replay of the IBKR cache: symbol-days that were never downloaded are "
                 "missing (counted as data failures), never filled from another provider."]
        if n:
            notes.append(f"{n} requested intraday symbol-day(s) were not in the cache "
                         f"({len(self.misses['intraday'])} symbols).")
        if self.misses["daily"]:
            notes.append(f"{len(self.misses['daily'])} symbol(s) have no cached daily bars.")
        return notes
