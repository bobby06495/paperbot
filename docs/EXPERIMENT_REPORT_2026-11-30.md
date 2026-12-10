# Paperbot experiment report, 30 November 2026

## Summary

- **Keep the current rules.** No tested change has enough evidence behind it.
- **Quality score 80** beat the baseline on the later period, including with worse fills, so it passes the numerical test. But it made only 2 trades there (4 in the selection period), and most of that period had already been used in earlier research. That is too little evidence to adopt it.
- **Relative volume 2.5x** looked good in the selection period but did worse than the baseline later (normal fills). Rejected.
- **The four-index test did not finish.** There is no result, so we do not know whether more stocks help.
- **The USD 100 close-out steps pass offline tests, but the trigger is wrong.** It uses total daily P&L, not realised profit after fees. The fix is approved but **not started**.
- **No paper orders were placed.** All IBKR paper order checks are still open.

The only rule setting changed in this session was `daily_target_action` (to `flatten`), at the owner's request, before these experiments. The experiments did not change `config/rules.json`.

## Comparison table

All completed runs use the same 100 stocks, USD 5,000 starting balance, shortlist size (20) and commission model. Net is after commission. Slippage is already in fill prices, so it is counted once (checked on all 35 original baseline trades: net = gross - commission). Worst day is the change in account value, including open positions. Totals are summed from rounded trade rows, so they can differ from the tool's headline by a cent or two.

| Period | Setting | Trades | Net USD | Avg per trade | Worst day | Max drawdown | Run |
|---|---|---:|---:|---:|---:|---:|---|
| Full, 128 sessions | Original baseline | 35 | -29.48 | -0.84 | -43.70 | 2.82% | `20261127T054741Z-37d95a` |
| Full | Baseline repeated | 35 | -29.48 | -0.84 | -43.70 | 2.82% | `20261127T071547Z-80afcd` |
| Full | Target only halts entries | 35 | -29.48 | -0.84 | -43.70 | 2.82% | `20261127T061522Z-077c40` |
| Full | Four indices | - | **Not completed** | - | - | - | - |
| Selection, 85 sessions | Baseline | 26 | 6.90 | 0.27 | -26.45 | 2.82% | `20261130T081041Z-bc952e` |
| Selection | Quality 40 | 26 | 6.90 | 0.27 | -26.45 | 2.82% | `20261130T081549Z-b69718` |
| Selection | Quality 60 | 21 | 29.70 | 1.41 | -26.45 | 1.78% | `20261130T081743Z-c29fc2` |
| Selection | **Quality 80 (chosen)** | 4 | 120.49 | 30.12 | 0.00 | 0.31% | `20261130T081937Z-91e9e2` |
| Selection | RVOL 1.2 | 32 | -37.90 | -1.18 | -26.45 | 3.70% | `20261130T082141Z-2eac98` |
| Selection | RVOL 2.0 | 21 | 29.70 | 1.41 | -26.45 | 1.78% | `20261130T082325Z-55dca3` |
| Selection | **RVOL 2.5 (chosen)** | 12 | 89.05 | 7.42 | -27.24 | 2.10% | `20261130T082521Z-079833` |
| Later, 43 sessions | Baseline | 9 | -36.38 | -4.04 | -43.70 | 1.22% | `20261130T082816Z-7189d4` |
| Later | Quality 80 | 2 | 19.52 | 9.76 | -15.72 | 0.34% | `20261130T083025Z-801f67` |
| Later | RVOL 2.5 | 4 | -44.50 | -11.12 | -23.33 | 1.17% | `20261130T083125Z-617ee1` |
| Later, worse fills | Baseline | 9 | -59.50 | -6.61 | -51.21 | 1.36% | `20261130T083342Z-6b03f9` |
| Later, worse fills | Quality 80 | 2 | 13.79 | 6.90 | -18.30 | 0.40% | `20261130T083410Z-1957d4` |
| Later, worse fills | RVOL 2.5 | 4 | -50.21 | -12.55 | -25.03 | 1.26% | `20261130T083440Z-0ead87` |

**How settings were chosen:** the highest net result for each rule in the selection period (27 May to 25 September). Only those two settings and the baseline were run on the later period (28 September to 25 November) after that choice. The worse-fills check came after the later results were known and did not change the choice.

**Limits of this evidence**

- **The later period was not untouched.** The 19 November research used 14 August to 13 November, and the full-period baseline had already been seen. A clean test needs sessions after 25 November.
- **There were very few trades:** 9 for the baseline, 2 for quality 80 and 4 for RVOL 2.5.
- **The built-in stress test was not usable here.** It runs only for the baseline and raises spread and slippage, not commission. Its 12 bps spread exceeds the strategy's 10 bps limit, so it made 0 trades on the later period. The replacement uses 6 bps slippage (3x) and a 4 bps half-spread (2x), with commission unchanged.
- **USD 100 was never reached.** The best realised day in the full baseline was USD 68.92, so the flatten and halt-only runs could not show a difference.

## Data checks

- **Baseline:** reproduced 35 trades and the USD -29.49 headline result.
- **Coverage:** all 100 stocks had data. The run recorded no missing intraday stock-days among those it requested and no incomplete sessions. Intraday bars are loaded only for shortlisted stocks and their volume look-back days. The baseline traded on 28 of 128 sessions; the other 100 stay in the session count.
- **Duplicates:** in saved 5-minute files for these stocks and dates, 317,164 timestamps appeared more than once, across 2,317 stock-day files. Every copy matched on price and volume; **0 conflicted**. The loader removes copies. It counted 358,529 in the repeat of the baseline, which also loads earlier look-back days. Duplicates alone are enough to set the data warning. No duplicate dates with conflicting values were found in the daily files; exact daily copies were not counted.
- **Dataset IDs:** some matched runs have different IDs because one is labelled 26 November (market closed) and the other 25 November. For the two pairs checked (full-period flatten/halt-only and later-period baseline/quality 80), the recorded price-series hashes are identical. The comparison tool still marks the later-period comparison `same_dataset: false`.

## Four-index test: not completed

The list has 1,607 entries and 1,517 different stocks, including all 100 baseline stocks. No four-index run reached a result.

1. **First two attempts:** both stopped at 300 daily downloads. `CON` is number 320 and is also a reserved Windows device name, which the cache uses as a filename. This is the likely cause, but the program was not inspected while stuck there. A run without `CON` got past that point.
2. **Third attempt, without CON:** IBKR price requests began to time out. Throttling is possible but not confirmed.
3. **Fourth attempt, ending 13 November:** it reached at least 70 of 870 stocks for 5-minute data. Gateway then reported error 1100 (lost connection to IBKR). The log does not show when the connection dropped; the "about 15:40" given during the session was not supported by evidence.

Other gaps:

- **Membership:** the lists are from 20 November 2026, with no dated history, so results would have survivorship bias.
- **USD 3,000 daily purchase cap:** not supported in live trading or backtests, and not applied to any run. The owner chose to report this gap. The USD 5,000 capital cap is supported.
- **Unrecognised stocks:** IBKR did not recognise ACA or BLFS during these attempts. The full missing-stock list is unknown because the run did not finish.
- **Russell 2000:** excluded, as requested.

**Cache bug:** when a request times out, the cache can mark missing prices as fully downloaded. Records created or changed in this session were repaired: 15 daily end dates were reset, 21 empty 5-minute entries (one stock) were removed, and the empty HZN daily marker was removed. Older records were not audited. Neither the reserved-name problem nor this bug has been fixed in the code. Fix both before trying the four-index test again.

## USD 100 close-out

`tests/test_target_closeout.py` has 16 offline tests, all passing. They test separate steps with a fake broker, not one continuous run from trigger to flat. The trigger tests supply the P&L figure directly, so they do not prove it is realised profit.

| Check | Result |
|---|---|
| Trigger cancels working buys and exits, but keeps the stop | Pass |
| Latch blocks entries, stays on after a restart and resets next session | Pass |
| Close requests all held shares, in the stop's OCA group | Pass |
| After a partial fill, only the remaining shares are requested | Pass |
| A rejected exit is requested again and the stop is kept | Pass |
| The close decision resumes from saved state with the latch on | Pass |
| The day ends only when saved positions are empty and no strategy orders are working | Pass |
| Session end checks the broker's position list directly | **Not met:** `day_done` checks saved positions and broker orders, not broker positions |
| Trigger uses realised net profit after fees | **Fails the requirement:** found by reading the code |
| Trigger counts only Paperbot trades | **Fails the requirement:** live trading uses account-wide P&L |

The live bot uses IBKR's daily P&L, and the backtest uses the change in account value. Both include open positions. For example, USD 80 realised plus USD 30 unrealised can trigger a close-out.

Two deliberate faults (cancelling the stop, and selling too many shares) were both caught by the tests. The full suite result is **746 passed**, with 7 warnings.

**Approved fix, not started:** a realised-profit ledger, the corrected live and backtest trigger, the rule to pause buying when missing data could affect the decision, and its acceptance tests. The owner asked to finish the backtest, produce this report and end the session.

## Checks still open

- The four-index comparison, and any comparison using a USD 3,000 daily purchase cap.
- A rule test on genuinely unused sessions.
- The realised-profit fix and its tests: late and duplicate fees, manual trades, exactly USD 100 confirmed net, a buy filling during cancellation, and a restart mid-close.
- IBKR paper checks: order acceptance, stop resizing after a partial fill (OCA type 2), rejected orders, disconnect recovery and confirmed flat. Paper fault tests were approved but not run. A read-only check on 27 November found one paper account, with no positions or open orders.

## Files and reproduction

Experiment files, in `backtesting/experiments/`:

- `EXP-trend_join_optimized-target-halt-only.json`
- `EXP-trend_join_optimized-onerule-Q40.json`
- `EXP-trend_join_optimized-onerule-Q60.json`
- `EXP-trend_join_optimized-onerule-Q80.json`
- `EXP-trend_join_optimized-onerule-RVOL1p2.json`
- `EXP-trend_join_optimized-onerule-RVOL2p0.json`
- `EXP-trend_join_optimized-onerule-RVOL2p5.json`

Other inputs:

- `backtesting/config/backtest_adverse_fills.json`
- `backtesting/config/universe_4index_20261120.txt`

| Item | Value |
|---|---|
| Git commit | `33fb806c2b242c5cee3dda06e13506d7bcf53860`, **plus uncommitted changes**; the commit alone will not reproduce these runs |
| `rules.json` SHA-256 | `791866c6702c4b702eb59a46e22d9ba740b52767352a2198eec261c39fbb6ffe` (checked after the final runs) |
| Full dataset | `ibkr-5m-20260527-20261126-dd3b0f9f11` (halt-only run: `ibkr-5m-20260527-20261125-6209bdb979`) |
| Selection dataset | ID ends in `ead01bbf28` |
| Later dataset | `ibkr-5m-20260928-20261126-4d3266e474` (baseline); IDs ending in `6bae01758e` (chosen settings, and all worse-fills runs) |
| Commission | USD 0.005 per share, USD 1 minimum, capped at 1% of trade value |
| Normal fills | 2 bps half-spread and 2 bps slippage |
| Worse fills | 4 bps half-spread and 6 bps slippage |

Each run folder in `backtesting/results/trend_join_optimized/` holds its settings, stock list, data hashes, trades and `report.html`.

To repeat the runs, use a Python environment with the project's requirements installed, the same working files and saved data, and IB Gateway in paper mode. The backtest connection is read-only. These commands use the default 100-stock list; check it against the stock list in the original run's `run_metadata.json`. The session's runs passed that list explicitly. Run from the project folder in PowerShell:

```powershell
$env:PYTHONPATH = "src"

# Baseline
python -m paperbot.backtesting.cli run --strategy trend_join_optimized --start 2026-05-27 --end 2026-11-26 --capital 5000

# Selection period: repeat with all six one-rule experiment IDs
python -m paperbot.backtesting.cli experiment EXP-trend_join_optimized-onerule-Q80 --start 2026-05-27 --end 2026-09-25 --capital 5000

# Later period: the two chosen settings
python -m paperbot.backtesting.cli experiment EXP-trend_join_optimized-onerule-Q80 EXP-trend_join_optimized-onerule-RVOL2p5 --start 2026-09-28 --end 2026-11-26 --capital 5000

# Later period, worse fills
python -m paperbot.backtesting.cli --config backtesting/config/backtest_adverse_fills.json experiment EXP-trend_join_optimized-onerule-Q80 EXP-trend_join_optimized-onerule-RVOL2p5 --start 2026-09-28 --end 2026-11-25 --capital 5000 --no-stress

# Tests
python -m pytest -q
```
