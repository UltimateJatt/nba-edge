# Robustness backtest brief (research only, no app changes)

Goal: test ideas from a projection-style checklist (minutes first, volume vs shooting luck, pace, foul risk,
variance penalties for combo markets) to see if any of them predicts prop OVER/UNDER hits **beyond the market's own
chance**. The app's chance comes from other books' no-vig prices (FanDuel excluded). An idea is only useful if it
explains hits that price misses.

## Hard rules
- Read-only research. Do NOT touch Supabase, DATABASE_URL, any API, or any file under `nba_research/`, `web/`,
  `tests/`, `supabase/`, `.github/`. Do not run git commands.
- Inputs only: `data/approach/matches.pkl`, `data/approach/alts.pkl`, files in `data/robust/`, and the existing
  scripts `data/approach/factors.py` and `data/approach/trend.py` (reuse their feature code where it helps).
- No look-ahead: features may use only box scores of games played on dates before the game being predicted.
- Code: `data/robust/robust.py`. Outputs: `data/reports/robust.md` (under 250 lines) and `data/reports/robust.csv`.
  Run it end to end with `.venv/Scripts/python data/robust/robust.py` and confirm it finishes. Fixed random seed.

## Data
- `matches.pkl`: 159,701 FanDuel main over/under lines, 2025-10-21 to 2026-12-15. `consensus` = other books' no-vig
  OVER chance at the cut (~2 h before tip). `actual`, `line`, `market`, `season`, `day`, `game_id`, `team_id`,
  `player_id`, `home_team_id`, `spread` (home line, may be NaN), `expected_minutes`, `mean` and `sd` (our stage-2
  minutes-first projection of the stat), `over_odds`, `under_odds`. Drop `threes`. Keep rows with consensus and
  actual not null and actual != line; one row per (game_id, player_id, market).
- `alts.pkl`: 45,000 alternate overs on 12 nights (small; report separately, clearly marked). App chance =
  sigmoid(0.948*logit(imp.clip(.02,.98)) - 0.237) where imp is the mean implied over chance across non-FanDuel books,
  keep books>=3. Check its columns first.
- `data/robust/box.pkl`: every box score 2025-10-21 to 2026-12-30: game_id, player_id, team_id, minutes, game_date,
  season, home/visitor team, `stats` dict with pts, reb, ast, oreb, dreb, fga, fgm, fta, ftm, fg3a, fg3m, pf,
  turnover, plus_minus, min. Played = minutes > 0.
- `data/robust/props_fresh.pkl`: **fresh holdout never used by any test**. All books' prop prices live 60 minutes
  before tip, games 2026-12-16 to 2026-12-29 (~100 games): game_id, player_id, vendor, market, market_type
  (over_under / alternate / milestone), line, over_odds, under_odds, tip. Build rows the same way the app does:
  main lines (over_under) need a two-sided price from >=3 non-FanDuel books at FanDuel's line; consensus = mean
  no-vig over chance. Alternates: one-sided over, app chance formula above, FanDuel price must exist. Outcomes from
  box.pkl. `game_lines_fresh.pkl` has spreads/totals 60 min before tip (median across vendors).
- `data/robust/games.pkl`, `lineups.pkl` (starters, sparse), `players.pkl` (current players only, position may be
  missing). Usage %, potential assists and rebound chances are NOT available in enough history; say so in the report.

## Periods
Discovery = 2025-26 (games before 2026-07-01): choose all bucket edges and fit all terms here only.
Confirmation = 2026-27 to 2026-12-15 (already used once by an earlier factor test; treat as semi-fresh).
Fresh = props_fresh (Dec 16-29). Report all three. Fresh is small; give CIs.

## Evaluation sets
1. All main overs (consensus between .35 and .80).
2. App-like band: consensus >= .58 for the side being judged and FanDuel price between -300 and -133.
   Do this for OVERS and separately for UNDERS (use 1-consensus as the under chance; outcome actual < line).
   Unders have never been tested.
3. Alternates (alts.pkl and fresh alternates): app chance >= .60 and FanDuel price -300 to -133.

## Ideas to test (each bucketed into 3-5 groups chosen on discovery; also keep the continuous value)
1. **Market / variance calibration**: gap = hit rate - mean predicted, by market, in each set and period. Also
   market x price band (-150..-199 / -200..-249 / -250..-300). Our live record shows rebounds and points+rebounds
   hitting ~10 pts under prediction; check whether that holds in history.
2. **Volume vs shooting luck** (markets containing points): last-5 points avg minus season-to-date avg. Split the
   change into volume (FGA + 0.44*FTA per game, last 5 vs season) and efficiency (true shooting last 5 vs season).
   Groups: spike backed by volume / spike from shooting only / steady / slump from shooting only / slump in volume.
3. **Minutes stability**: std dev of minutes over last 10 played games; and the share of the last 10 with minutes
   under 75% of the player's season average.
4. **Stat volatility**: coefficient of variation of the market's stat over the last 15 played games; and the
   "cushion": (last-15 median - line) / last-15 std dev.
5. **Foul risk**: personal fouls per 36 minutes over last 15 games; games with 5+ fouls in last 15.
6. **Rebound mix** (markets containing rebounds): share of rebounds that are offensive over last 15 games.
7. **Pace**: team possessions per game estimated from box scores (FGA + 0.44*FTA - OREB + TOV summed per team
   game), season-to-date before the game, for the player's team plus opponent. Terciles.
8. **Projection disagreement** (minutes-first): z = (mean - line) / sd from matches.pkl (stage-2 projection).
   Within the app-like band, does hit rate fall when our projection disagrees with the market side? Also
   expected_minutes vs last-10 minutes average.
9. **Blowout x market**: abs(spread) >= 9 crossed with favorite/underdog and starter (top-5 minutes on the team)
   for overs and unders separately. (Earlier test found blowout not confirmed for overs overall; check by side and
   market only.)

## Method (same as the earlier factor test, stricter verdict)
- Per bucket and period: n, mean predicted, hit rate, gap, 90% CI by bootstrapping nights (2000 draws).
- Per idea: logistic regression on discovery, hit ~ logit(predicted) + idea dummies (also the continuous version).
  Holdout log-loss change vs logit(predicted)-only, fitted on discovery, on confirmation and on fresh, with
  night-bootstrap CI.
- **Pick-level simulation** (what matters for the app): per game, take the top 3 OVERS in the app-like band by
  predicted chance (one per player). Compare hit rate and flat-$1 return at FanDuel prices for (a) current rule,
  (b) each idea applied as an adjustment to predicted chance fitted on discovery. Also "best one per game". Report
  per period with CIs.
- **Verdict "Held up"** only if: the effect has the same sign in discovery and confirmation, the confirmation CI
  excludes zero, and fresh is the same sign (fresh CI may include zero; say so). Otherwise "Not confirmed". About 9
  ideas and ~40 buckets are tested; mention that a lone borderline result is likely luck.

## Report (robust.md)
Summary table first (idea, best/worst bucket, gap in each period with CI, log-loss change, pick-sim change,
verdict), then per-idea tables, then a short plain-English conclusion with which ideas would be worth adding to the
app and the exact adjustment size. List data you could not get. Print the summary table to stdout at the end.
