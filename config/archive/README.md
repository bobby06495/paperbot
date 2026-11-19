# Archived rule files (not loaded)

`config/rules.json` is the only rules file paperbot reads (`paths.RULES_FILE`), for
the live bot, the scheduled cycle and the backtester. Its risk sections are the
authoritative limits: `capital_usd` 5,000, `daily_profit_target_usd` 100 and
`max_daily_loss` 50.

These files are kept for reference only. Nothing loads them:

| File | What it was |
|---|---|
| `rules_5000_usd.json` | An earlier, more conservative $5,000 draft: `max_daily_loss` 75, `max_order_value` 500, no `capital_usd` or `daily_profit_target_usd`, S&P 500 only for `trend_join_long`. |
| `rules_old.json` | The rules file from before the $5,000 account was set up. |

To try one of these settings, copy the values you want into `config/rules.json`,
or backtest them as an experiment (`backtesting/experiments/`). Don't point the bot
at these files.
