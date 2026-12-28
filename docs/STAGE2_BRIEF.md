# Stage 2 brief: projections and honest testing

Goal: for any player prop, estimate the chance of over, under and push about 60 minutes before tip, and find out, without fooling ourselves, whether those chances are accurate and whether they beat the sportsbook's price. A clear "no edge here" is a successful result. Do not tune until something looks profitable.

Read docs/PLAN.md, docs/STATUS.md and the package first. Ground rules as in STAGE1_BRIEF.md (no git, no secrets, no paid APIs, no network, do not edit existing migrations, ASCII console output, LF endings, small readable modules). New code goes in `nba_research/model/`. Allowed libraries (installed): numpy, pandas, scikit-learn, pyarrow. No picks, parlays or UI.

## Data
Snapshot in `data/snapshot/*.parquet` (git-ignored), one file per table, same columns as the migrations, JSON columns as strings: games, game_state (latest row per game), players, box_stats, advanced_stats, lineups, injury_reports, report_teams, report_entries, opening_props, opening_game_odds. Write `model/data.py` with one loader that reads this snapshot and one that reads the same shape from Postgres, so live use and testing share all later code.

Facts measured on this data: seasons are start years (2023 = 2023-24), regular and postseason; box_stats includes players with minutes 0 (did not play); lineups start in 2025; opening prices start in 2025 and are the FIRST posted price, not the price near tip; injury reports are from about 13:30, 17:30 and 18:30 ET in older files and 13:00, 17:00, 18:00 in newer files. Actually playing by last status before 18:30: Out 0.1%, Doubtful 0.5%, Questionable 53%, Probable 92%, Available 83%.

## As-of rule (most important)
For a game tipping at T, the forecast time is T - 60 minutes. Only use: games final before that day, and the latest injury report with report_at <= forecast time. If the latest report is over 6 hours older than the forecast time, or predates the game day, mark the game `weak_injury_info` and report those results separately. Never use: who actually played, actual starters, final minutes or scores of that game, season averages from the provider, later reports, or full-season aggregates. Opening lines may be used for a market comparison and as inputs to a separately named market-aware model, only when opened_at <= forecast time.
Write a leakage test: corrupt every row dated on or after the game day (and every later report) and assert that features and predictions for that game do not change.

## Model
Keep it simple and layered. Each layer must beat the one before it on the development season or be left out, and the report must show that comparison.
1. Baselines: season-to-date average; last-10 average; a 50/50 blend of both.
2. Minutes, given that the player plays: recency-weighted minutes with shrinkage, recent starts (where known; otherwise infer from minutes), days of rest, back-to-back, missing teammates weighted by their usual minutes and by same-position overlap, return from absence. Team expected minutes reconcile to 240.
3. Per-minute rates for PTS, REB, AST, 3PM: shrunk toward position and career-to-date, recency weighted, adjusted for opponent allowance and pace, and for usage vacated by missing teammates. Report how much teammate and matchup adjustments really help.
4. A gradient boosted or ridge correction on top, if it helps.
5. Distributions, not just averages: calibrated probabilities for any line from 0.5 up, including push for whole numbers, accounting for minutes uncertainty and discreteness. PRA, P+R, P+A and R+A are modelled from their own history so the correlation is built in. Over + under + push = 1; chances never increase as the line rises; combined stats must not be inconsistent with their parts.
6. Recalibration fitted only on earlier data.
7. `market_aware`: combines the model with the no-vig market chance, with the weight learned on earlier data. If the best weight on our model is about zero, say so plainly.
Questionable players: forecast given that they play; picks exclude them anyway. Players with fewer than 10 games of history or projected under 15 minutes are excluded from pick tests but counted.

## Seasons
- 2023-24: warm-up and first fitting.
- 2024-25: development. All choices are made here.
- 2025-26: validation, walk-forward with refits at least monthly. First season with prices. Thresholds may be chosen on its first half only.
- 2026-27 to 2026-12-15: final check. Run once with everything frozen, behind an explicit `--final` flag that records the time and a hash of the code and settings to `data/final_runs.jsonl`. DO NOT run it yourself: the reviewer will.

## What to measure
Every result needs sample size and a 90% interval from bootstrapping whole game days, because props on one night move together.
- Error: minutes and each stat versus every baseline, including the bias.
- Probabilities: log loss, Brier and calibration tables in 5-point bands, separately for the 60%+ region, by market and by side. Evaluate at a fixed grid of lines around each projection as well as at real posted lines, since alternate lines matter.
- Against the market (opening FanDuel lines and best-of-books; over_under rows only): does the model add information to the no-vig price? Compare log loss for market only, model only and market_aware on the same props. Remove vig proportionally and state the method.
- Pick simulation at real opening prices, flat one unit, at most 3 per game: gates of 60% chance and non-negative expected value using the recalibrated chance; results by market, side, price band and blowout risk (opening spread 9+). Report hit rate, return, number of picks and longest losing run. Also show the same for random picks at the same prices, so vig is visible. A void (did not play) is refunded.
- Rule checks, each tested alone with sample size: overs on favourites' top scorers at spread 9+; assist unders for high-usage scorers; threes overs; rebound overs for bigs; hot streaks (hit 5+ of last 5) after controlling for the projection.
- Same-game dependence: correlation of hits between two legs by relationship (same player, teammates, opponents) and side, for use in stage 3.

## Output
`python -m nba_research.cli model-test` (development and validation only) writes `data/reports/stage2.md` and a JSON twin: plain language first, tables after. State what did not work. `model-project --date` produces projections for a date from the same code path. Save fitted models with version, training cutoff and settings. A full test run should take under 20 minutes on a laptop and print progress.

## Tests
Leakage test, probability axioms, push handling, vig removal against hand-worked numbers, settlement including voids, day-level bootstrap, determinism with a fixed seed, snapshot loader against a tiny synthetic dataset. The existing suite must still pass.
