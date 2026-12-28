# Stage 2 decisions and limits

Run from the repository root with the virtual environment's Python. Use
`-m nba_research.cli model-test` or `-m nba_research.cli model-project --date YYYY-MM-DD`.
Both default to the snapshot. Add `--postgres` for the same tables via the configured connection.
Outputs live in data/reports. A projection writes one row per player, market and grid line
plus separate CSVs for available openings. Use model.distribution.probabilities for a
single marginal and model.fit.score for the full subset-constrained calculation.
The pkl is a local Python bundle containing the month-start calibrators, benchmark
ridge, market weights, cutoff, settings and source fingerprint. Rebuild rolling
player state from history. The final switch writes a separate stage2-final report
and appends a UTC audit entry before loading. The log permits review of repeat
invocations. It does not enforce a lock.

## Information and selection

- Use provider game_date and the snapshot's scheduled tip. The latest game state
  cannot reconstruct schedule revisions or when prior finals became available.
  Prior-day finals are admitted after the entire day's forecasts. No results from
  unfinished games enter history. Use the latest report globally by report_at,
  including incomplete reports. Team submission is a separate eligibility check.
  Missing entries count as unlisted. No use of today's player directory or team.
- Last known box team, including prior DNP rows, persists through five absent
  team games. No estimate before a positive-minute appearance. Match outcomes
  by game and player. Missing positive minutes mean void in the market study.
  This assumes complete historical boxes. No rookie or trade reconstruction.
  Season and career means count appearances only. Before a season debut the
  season baseline falls back to all past appearances. Last ten spans seasons.
- Freeze the blend, shrunk rates and opponent adjustment by development MAE
  averaged equally across eight stat markets. No thresholds fitted on validation.
  Each layer is selected as a package. Individual stats can worsen. Refit monthly
  on expanding history from 2023. The probability calibration criterion is mean
  grid log loss. Market weights necessarily start in the first season with prices.
  These are observational comparisons without multiple-testing correction.
- The candidate minutes model uses up to 40 appearances with geometric weight
  .91, two season pseudo-games, .8 times last-five starter share minus .4,
  -.4 on consecutive days, +.15 for 3-6 days and -2 for 7-90 days away.
  Missing rotation minutes add .015 per minute plus .055 for matching role.
  Scale against estimated participation with a 48-minute cap. Very thin inferred
  rosters can leave minutes unassigned. The selected blend keeps conditional
  minutes separate from participation-weighted team accounting. Count the
  reserve once per team and expected minutes once per player.
- Out, Doubtful, Questionable, Probable and other participation priors are
  0, .005, .53, .92 and .95. After the season opener multiply by .38 plus
  .14 per appearance in the preceding fortnight, capped at one. Absence
  adjustments use status alone. These are heuristics for rotation accounting,
  not estimated probabilities for betting on participation.
- With no recorded positions, infer roles as described in the report. Rates
  use a 200-minute position prior (points .45, rebounds .11/.17/.29, assists
  .17/.09/.07, threes .065/.055/.025 for guard/wing/big), then 100 minutes
  of that career estimate against up to 40 games with .91 decay. Lost scoring
  capped at 50 adds .2% per point to points and .1% to assists and threes.
  Matchup averages opponent allowance and both teams' pace over 30 games,
  with 30 prior games at 114/44/26/13 and 20 at 100 possessions respectively.
  No overtime normalization. Ridge alpha 500 after 500 examples uses role,
  rest capped at 30, starter share and season, recent, volatility and adjusted
  forecasts for minutes and four components. It was rejected.
- The count scale uses 40% last-ten variance plus 60% of the mean and
  propagated minutes variance, with .35 added variance. Continuity correction
  uses integer bin edges, with all lower tail mass assigned to zero.
  Earlier standardized errors are pooled per market after 100 examples.
  Each combination uses its own dispersion and residuals. Clip CDFs against
  all component subsets at both edges. These are marginal forecasts, not a
  joint simulator. A consistent central projection need not equal the exact
  mean of the calibrated discrete distribution.
- Opening scores, calibration and EV gates condition on no push. Offered
  decimal prices include stake. Reject missing sides and American magnitudes
  below 100. One comparison per game/player/market/line. First-month weight
  zero, grid-search later weights on prior decided quotes using log loss.
  Simulated selections rank conditional EV with game/player/market/line ties.
  Random is a pooled retrospective exact-price control, not a second
  constrained portfolio. The three-per-game cap applies to gated simulations.
  No attempt to reconstruct near-tip availability or live Stage 3 checks.
- Rule residuals subtract the model probability. The standalone rule samples
  include all decided quotes. Correlations use binary hits; reversing one
  side changes the sign. Bootstrap seed 217, 400 draws, 5th and 95th
  percentiles. The intervals condition on fitted forecasts and sampled dates,
  excluding model selection uncertainty. The historical packet is incomplete
  for prices. Rerun ordinary model-test when those tables change.
