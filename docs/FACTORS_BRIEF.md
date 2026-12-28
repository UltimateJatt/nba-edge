# Factor backtest brief (research only, no app changes)

Goal: find which pregame factors predict whether a player prop OVER hits **beyond the market's own chance**.
The app's pick chance comes from other books' prices; a factor is only useful if it explains hits the market missed.

## Hard rules
- Read-only. Use only the local DB `postgresql://postgres:test@127.0.0.1:55433/nba_hist` and the pickles in
  `data/approach/`. Do NOT touch Supabase, DATABASE_URL, any API, or any file under `nba_research/`, `web/`, `tests/`.
- No look-ahead: every feature must use only information available before the price cut (`matches.cut`, ~2h before tip):
  box scores of earlier games only, injury report entries with `report_at <= cut`, opening game odds.
- Write code to `data/approach/factors.py`, outputs to `data/reports/factors.md` and `data/reports/factors.csv`.
  Run it end to end yourself and confirm it finishes. Use the existing `.venv/Scripts/python`.

## Data
- Primary: `data/approach/matches.pkl` (159,701 FanDuel main over/under lines, opening prices, 265 nights,
  2025-10-21 to 2026-12-15). Keep markets points, rebounds, assists, points_rebounds_assists, points_rebounds,
  points_assists, rebounds_assists (drop threes). Rows with consensus and actual not null, actual != line, one row per
  (game_id, player_id, market). Outcome hit = actual > line. Predicted = `consensus` (other books' no-vig over chance).
- Secondary: `data/approach/alts.pkl` (45,000 alternate lines, 12 nights). App chance =
  sigmoid(0.948*logit(imp.clip(.02,.98)) - 0.237), keep n>=3, not void, actual != line. "App-pickable" =
  chance >= .6 and 1.3333 <= price <= 1.6667. Report factor results on this set too, clearly marked as small.
- DB tables: nba.box_stats (stats json pts/reb/ast, minutes, dnp), nba.games, nba.lineups (starter), nba.report_entries +
  nba.injury_reports (official report; report_at), nba.opening_game_odds (spread/total, several vendors; use the median
  across vendors per game).
- `data/approach/trend.py` already computes last-5/last-10 hit counts; reuse its approach.

## Factors (each bucketed into 3-5 sensible groups; also keep the continuous value)
1. Key teammates out: number of teammates listed Out/Doubtful on the latest report before cut whose prior season-to-date
   minutes avg >= 28 (0 / 1 / 2+). Also the sum of their prior points avg ("missing points").
2. Return from absence: games since the player came back after missing 3+ straight team games (1-2 / 3-5 / not returning).
3. Minutes trend: last-5 played minutes avg minus season-to-date avg (<= -4 / -4..-1.5 / within 1.5 / 1.5..4 / >= 4).
4. FanDuel vs others: FanDuel no-vig over chance minus consensus (FanDuel more generous on the over / similar / stingier).
5. Blowout: abs(spread) bands (<5 / 5-9 / 9+) crossed with player's team favorite vs underdog and star vs not.
6. Rest: player's team days since its previous game (back-to-back / 1 day / 2+ days).
7. Game total: median opening total bands (terciles from discovery period).
8. Line vs recent average: (last-10 avg - line) / line, banded.
9. Market and price: by market; by FanDuel over price band.
10. Last-10 hit count vs this line (0-2 / 3-4 / 5-6 / 7-8 / 9-10) and last-5 (0-1 / 2-3 / 4-5).
11. Home/away; opponent's season-to-date allowed stat vs league (terciles); season phase (first 20 team games vs later).

## Method
- Split by date. Discovery = 2025-26 season (games before 2026-07-01). Confirmation = 2026-27 season (games from
  2026-10-01). Choose bucket edges and any fitted terms on discovery only.
- For each bucket, in both periods: n, mean predicted, actual hit rate, gap = actual - predicted, 90% CI by bootstrapping
  nights (resample days, 2000 draws, fixed seed). Also gap relative to the period's overall gap (overs run ~1 pt below
  consensus overall), with CI.
- Per factor: fit a logistic regression on discovery: hit ~ logit(consensus) offset-style (include logit(consensus) as a
  feature) + factor dummies. Report holdout log-loss change vs logit(consensus)-only (also fitted on discovery), with a
  night-bootstrap CI. Then one combined model with all factors; same holdout log-loss report.
- Verdict per factor: "Held up" only if a bucket's relative gap has the same sign in both periods and the confirmation
  CI excludes zero, or the factor's holdout log-loss gain CI is above zero. Otherwise "Not confirmed". Note that ~11
  factors and ~40 buckets were tested, so a lone borderline result is likely luck; say so in the report.
- factors.md: one summary table (factor, best/worst bucket, discovery gap, confirmation gap + CI, log-loss gain + CI,
  verdict), then per-factor tables, then the small alternate-line check, then a short plain-English conclusion.
  Keep it under 250 lines. Print the summary table to stdout at the end.
