"""Adapters around selected day-trader-skill methods (see NOTICE.md and
docs/DAY_TRADER_SKILL_INTEGRATION.md). Each adapter is a deterministic, offline, pure
function over Paperbot data (IBKR bars from the cache, simulated orders). None of them
places, prepares or approves an order; their outputs are research diagnostics only.

  timemachine     bootstrap replay of the rest of the session -> P(target before stop)
  risk_check      independent pre-trade rule check of simulated entries
  scanner_setups  daily close-only setup tags (breakout_20d, bull_flag, ...)
  budget          independent share-count formula (cross-check of Paperbot sizing)
"""
from paperbot.research.skill_adapters import budget, risk_check, scanner_setups, timemachine

__all__ = ["budget", "risk_check", "scanner_setups", "timemachine"]
