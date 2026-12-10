"""Paperbot v2 research layer (simulation only; never sends orders).

  cache_provider   offline, read-only replay of the IBKR historical-data cache
  analytics        research metrics of a finished backtest run
  portfolio_sim    several strategies' trades through one shared PortfolioController
  skill_adapters   deterministic ports of selected day-trader-skill methods (MIT)
  harness          the experiment matrix and the report data (python -m paperbot.research.harness)
"""
