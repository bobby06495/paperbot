# Paperbot strategy library (offline research only)

A configuration-only library of strategies for Paperbot's existing rule-based engine. There is no
new code path: every file uses blocks that already exist in `src/paperbot/blocks/`.

```text
backtesting/strategy_library/
├── catalogue.json                    all 30 strategies: category, hypothesis, data, references, status, results
├── README.md
├── run_library.py                    validate + backtest helper (existing APIs only)
├── existing/                         category E: exact copies of the six rules.json strategies
├── compatible/                       category A: drop-in strategy sections, research_only
└── unsupported/compatibility_report.json   categories B / C: the exact missing capability
```

**Categories:**

| Category | Meaning | Count |
|---|---|---|
| A | Fully supported through JSON | 7 |
| B | Needs missing rule-block or math functionality | 16 |
| C | Needs historical data that is not cached | 1 |
| D | Needs architectural change | 0 |
| E | Existing, already evaluated | 6 |

## File format

Each file is one entry for `config/rules.json` → `"strategies"`:

```json
{"lib_vwap_mean_reversion": { "label": "...", "research_only": true, "hypothesis": "...",
                              "timeframe": "5m", "universe": {...}, "entry": [...], "stop": {...},
                              "manage": [...], "exit": [...], "risk": {...} }}
```

**Rules every library file follows:**

- **Research only.** Every library strategy sets `research_only: true`, so the live bot (selector,
  engine, scheduled pass) refuses to start it.
- **Risk values match the portfolio.** The `risk` values equal the top-level `portfolio` section:
  USD 5,000, USD 100 / USD 50 daily thresholds, and costs at 2 + 2 bps (`exit_slippage_bps` 4).
  `core/portfolio.resolve_research_risk` therefore accepts them, and refuses to start if they
  diverge.
- **Same safety checks first.** The four safety checks of the research strategies (price ≥ 5,
  prior close ≥ 5, 20-day dollar volume ≥ 20M, spread ≤ 15 bps) come first in every intraday file.
- **One baseline per hypothesis.** Each file is a single configuration, not optimised.

## Running a strategy (offline, cache only)

**Option 1, the helper (recommended; `config/rules.json` is never edited):**

```bash
# from the repository root
PYTHONPATH=src py -3 backtesting/strategy_library/run_library.py validate                       # all compatible/*.json
PYTHONPATH=src py -3 backtesting/strategy_library/run_library.py validate backtesting/strategy_library/compatible/08_vwap_mean_reversion.json
PYTHONPATH=src py -3 backtesting/strategy_library/run_library.py backtest --jobs 4              # smoke (5 sessions) + 2026-06-10..12-09
```

**What `run_library.py` does:**

1. Inserts the section into an in-memory copy of `rules.json`.
2. Resolves inheritance.
3. Validates the section with the real loader (`core/profile.load`).
4. Runs `backtesting.runner.run_one` with the read-only `research.cache_provider.CacheOnlyProvider`.
   There is no broker connection, and missing data is reported, never filled.

Results go to `backtesting/results/strategy_library/` (`runs/` and `results.json`).

**Option 2, by hand:**

1. Copy the file's object into `config/rules.json` → `"strategies"`.
2. Run the existing CLI with an offline provider:

   ```bash
   paperbot-backtest run --strategy lib_vwap_mean_reversion --start 2026-06-10 --end 2026-12-09 --capital 5000 --no-stress
   ```

   The CLI's `ibkr` provider uses the same cache, and asks IB Gateway only for missing bars.

3. Remove the entry afterwards. A strategy added to `rules.json` must also be added to
   `tests/test_risk_policy.py` `APPROVED_LIMITS` before the test suite passes again.

## Baseline used for every result here

- **Period:** 2026-06-10 → 2026-12-09, 127 sessions.
- **Data:** the IBKR historical cache, filled from IB Gateway on 2026-12-10.
- **Universe:** 1,503 symbols for watchlist strategies.
- **Account:** USD 5,000 with equity carried forward; USD 100 profit / USD 50 loss daily thresholds,
  which are latch triggers, not guaranteed outcomes.
- **Costs:** IBKR Fixed commission, 2 bps half-spread and 2 bps slippage.
- **No leverage.**

The full results table is in `docs/STRATEGY_LIBRARY_REPORT.md`.
