# day-trader-skill: selective integration

Date: 2026-12-10. Source inspected: `github.com/Jakeschincariol/day-trader-skill`, commit
`3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd` (2026-10-20). It was cloned to a scratch folder,
read, and never executed against the network.

## 1. What the repository is

The repository is 11 Claude skills. Each one is a `SKILL.md` prompt plus a standard-library
Python tool (8,601 lines of tool code, 4,538 lines of tests). The licence is **MIT**
(© 2026 Jake Schincariol) and there are no third-party dependencies.

The data sources are all external:

- Yahoo Finance chart/spark endpoints, which are unofficial;
- Stooq (alerts fallback);
- Nasdaq Trader symbol directories;
- SEC EDGAR;
- the House Clerk disclosure site;
- for `trader-broker`, the Alpaca MCP order tools (ticket rendering and an approval flow).

**Implications for Paperbot:**

- The tools fetch Yahoo data at run time. Used as they are, they would silently put Yahoo prices
  into IBKR-based research, which the requirements forbid. Only the **methods** were reused, and
  they run on Paperbot's IBKR cache.
- The tools are CLI programs that read and write files under `trader/`. Paperbot needs pure
  functions it can call per trade, deterministically.
- Several skills are LLM workflow prompts (news triage, analyst summaries). Calling an LLM in a
  backtest loop would be slow, costly and non-reproducible. Those were rejected.

## 2. Decisions

| Skill | Decision | Why | Where |
|---|---|---|---|
| `trader-timemachine` | **Adapted** | The slot-preserving bootstrap replay ("pool" of past sessions' bar ratios per 5-minute slot, ±2-slot jitter, stop checked before target) is a deterministic, seedable way to estimate P(target before stop) from a stock's own history. It is useful as an independent probability estimate to **calibrate** against simulated outcomes. Changes: IBKR cached bars of the sessions **before** the trade date replace the Yahoo 60-day fetch, and no fan chart is produced. | `research/skill_adapters/timemachine.py` |
| `trader-risk` | **Adapted** | Its rule set is an independent second opinion on simulated entries: size, cash, position %, stop side, max loss per trade, reward:risk, **combined daily loss at the stops of all of today's entries**, trades per day and the entry window, checked "as if every earlier PASS filled". Paperbot's `RiskGuard` does not have the combined-stops rule, so the adapter can surface entries Paperbot allowed that a stricter pre-trade policy would block. Format, option, crypto and short-sale rules are moot for long-only limit orders and were dropped. | `research/skill_adapters/risk_check.py` |
| `trader-budget` | **Adapted** (validation only) | `size_trade`'s share formula, `floor(min(max_loss/risk, position cap, max order, cash))`, is an independent reimplementation of the same idea as Paperbot's risk-adjusted sizing. It is used to check that Paperbot never sizes above it (unit test plus a check over every simulated trade). It never sizes an order. | `research/skill_adapters/budget.py` |
| `trader-scanner` | **Adapted** (tagging only) | The daily close-only setups (`breakout_20d`, `bull_flag`, `reclaim_ma20`, `oversold`, `oversold_bounce`) are a cheap, deterministic alternative screening method. They tag each simulated trade by its prior-close setup, to test whether tagged symbol-days behave differently. They are not used as an entry rule, because adding untested filters is what the ablation discipline forbids. Its ORB stage and Nasdaq universe builder were not adopted: Paperbot's index universe and IBKR bars already cover them. | `research/skill_adapters/scanner_setups.py` |
| `trader-entry` | **Rejected** | The opening-range-breakout trigger ("first completed bar to close above the 15-minute range high") is functionally the same family as Paperbot's existing `new_high_of_day` and `above_premarket_high` triggers. The pullback-vs-breakout comparison is run with Paperbot's own blocks (`A-momentum_pullback-breakout-entry`). Its timing rules (completed bars only, grid-aligned) match Paperbot's existing look-ahead rules, which is a useful confirmation but adds no code. | – |
| `trader-exit` | **Rejected** | The stop and target rules (OR-mid, OR-low, pct, ATR×k, an R-multiple target) already exist as Paperbot blocks (`pct_below_entry`, `atr_intraday`, `take_profit_r`). Its "risk < 0.05% of price" refusal is a reasonable sanity rule; Paperbot's `max_commission_pct_of_risk` and `min_net_reward_risk` already reject such trades more strictly. | – |
| `trader-alerts` | **Rejected** | It is a price-alert poller over Yahoo/Stooq quotes. The backtest has no live prices to alert on, and Paperbot already has telemetry, notify and dashboard components for live diagnostics. | – |
| `trader-news` | **Rejected for now** | Catalyst research would need **historical** news timestamps aligned to IBKR bars. The tool only reads current RSS feeds and SEC Atom feeds (live, recent), so it cannot be backtested without look-ahead or survivorship issues, and it needs an SEC user agent (personal data). It is optional future work with a proper historical news dataset. | – |
| `trader-broker` | **Rejected (forbidden)** | It renders order tickets and drives Alpaca order placement. The requirements explicitly exclude broker and order-placement integration. | – |
| `trader-analyst`, `trader-pelosi` | **Rejected** | Fundamentals (SEC XBRL) and congressional trade disclosures are slow-moving signals outside an intraday US-equity momentum study, and they rely on network fetches. | – |

## 3. Adapter boundary

Every adapter is a pure function in `paperbot.research.skill_adapters`:

- **Input:** Paperbot data only (IBKR bars from `CacheOnlyProvider`, simulated trade rows,
  rules.json limits).
- **Output:** diagnostics (probabilities, verdicts, tags, share counts).
- **No network, no file writes, no order objects.**
- **Deterministic.** The time machine uses a fixed seed (19, as in the original); tested.
- **Licence:** `research/skill_adapters/NOTICE.md` carries the MIT notice and lists what was changed.

## 4. Data and timestamp checks

- **Prior sessions only.** The time-machine pool uses only **full** cached sessions (78 regular-hours
  bars) dated **before** the trade date, at most the 20 most recent. A trade with fewer than 10
  full prior sessions in the cache is skipped and counted.
- **Prior closes only.** Scanner tags use daily closes up to the day **before** entry, mirroring the
  original's "drop today's bar until the close".
- **Signal time.** The risk check uses each trade's signal time (the decision time), not its fill time.
- **Same calendar convention.** All times are ET; the adapters use Paperbot's ET-aware bars.

## 5. Results

See section 7 of `MULTI_STRATEGY_BACKTEST_REPORT.md`, "Skill adapter results". Every probability
there is an uncertain research estimate from a small, recent sample of the stock's own bars. It is
not a forecast and not a guarantee.
