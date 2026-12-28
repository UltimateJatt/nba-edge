# Stage 2b implementation and replication notes

This supersedes the model choices in STAGE2_METHOD.md. Run from the repository
root with .venv/Scripts/python. The ordinary model-test command ends at June
30, 2026. No training cache, prototype output, database or network is required.
The separate final switch logs the UTC time and model source/settings hash
before reading the holdout. The specification is frozen before October 2026.
Always fit on months strictly before the target month and update rolling
histories only after a game day finishes. The reviewer owns the final run.

## Independent replication

I read the two prototype scripts to identify the estimands and model family.
The new implementation builds histories directly from prior team rotations.
It does not run those scripts or import any reviewer predictions. An independent
pivot, shift and rolling mean audit of 135,432 rows found zero discrepancies.
The team window counts up to ten games in the current season, including zeros
for absences, and uses zero until three games are available. Summed Out and
Doubtful workloads are relative to that window. Thus 30+ newly vacated minutes
can represent several players or a continuing absence. It does not require a
single starter to change status since yesterday. Return workload is positive
conditional blend minutes minus that rolling workload for non-out players.
Early in the season that proxy includes established players. Same role and
whole team totals exclude the subject. Roles and prior rates retain the
historical heuristics in STAGE2_METHOD.md because position fields were empty.

The benchmark is the previous season-to-date/last-ten minutes blend with
shrunk matchup-adjusted rates. Each correction targets actual minus benchmark.
Fit a separate histogram gradient boosting model per stat from October 2024,
up to 200 iterations, rate .04, 15 leaves, minimum 200 examples per leaf,
L2 penalty 10, default early stopping and seed 217. No sportsbook spread,
total, price, current game lineup or participation enters the trees. The
ablation removes total and role-specific vacancy and return features only.
The count distribution publishes coherent component sums while the direct
combo regressions supply the prototype error comparisons and standardized
gaps. The gm field is that direct estimate. The mean field is the coherent
center. Before the first trained month the previous baseline is used.

The prototype omitted random_state. Repeating the January 2026 fit with seed
217 reproduced minutes and points exactly for 4,982 appearances. Changing
only the seed to 218 moved individual forecasts by a mean absolute .261
minutes and .197 points. The points fit stopped at 157 instead of 179
iterations. This can change threshold membership. The original random splits
are unavailable. No seed or threshold was chosen for agreement or return.

## Samples, prices and interpretation

- FanDuel at identical player/game/market/line is the evaluation target.
  The earliest eligible two-sided quote per other vendor contributes one
  equally weighted probability after dividing each inverse payout by the sum.
  Save contributor count, range, oldest and newest times. Two contributors
  minimum. Without support leave the blend empty and show the independent p.
- The full consensus comparison joins outcomes separately to include players
  absent from the historical roster. For the trained sample require a matched
  forecast and positive last-ten standard deviation. Use consensus alone for
  flat histories or fewer than two previously priced months. Fit logistic
  models with intercept and alpha .01 (equivalent to C 100) on decided
  over outcomes only. The second predictor is the forecast minus line divided
  by sqrt(.5 times recent variance plus max(.5, direct estimate)), clipped
  to [-3,3]. The baseline comparison uses that same denominator.
- The main analysis is deliberately uncapped to replicate the prototype.
  It includes all supported markets, both sides and only decisions. Separate
  sensitivities include void refunds, historical eligibility restrictions and
  a three-per-game cap applied before settlement. Random controls are exact
  price matches with replacement. Per-day volume uses every covered date
  in the evaluation window, including days with no selections.
- The stricter quote-time audit rebuilds both training and test consensus
  after removing quotes later than the FanDuel opener. The independent model
  still sees T-60 injury news. No timestamp check proves the FanDuel price
  remained available. The two samples need not have identical composition.
- Every comparison is exploratory except the three designated final endpoints.
  Whole-day intervals condition on the particular fitted models and sample.
  They do not cover seed, model selection or price availability uncertainty.
  See the generated report for sample sizes, intervals and comparison counts.

## Projections and alternate lines

model-project --date YYYY-MM-DD reads only earlier box and lineup rows.
The grid CSV gives independent probabilities. FanDuel CSV fields blend,
fair_over, fair_under, ev_over and ev_under condition on a decision.
Fair prices are decimal. The bundle stores latest trees, residual distributions,
stacking models, settings and first excluded month. Rebuild histories from
the input tables to use it. Only load trusted local pickle files.

Call nba_research.model.market.alternate(main, chance, width, line) for a
conditional over probability. Pass the anchor line, its blended over chance,
the projected count width and the target line, for example 14.5 for 15+.
The function uses bisection to shift the center of the model's logistic count
kernel. It preserves the width, uses continuity correction and refunds pushes.
Use a single fixed anchor across the ladder. The most-supported main line
wins, with lower lines breaking ties. The alternate kernel omits empirical
residual steps so the anchor can be matched continuously. It does not
interpolate several potentially contradictory anchors.

When available, FanDuel milestones are interpreted as at-least counts and
half-points as overs. The alternate CSV marks them unvalidated. The validation
proxy uses each distinct different two-sided line once per anchored market
across vendors. No target-line odds enter the prediction. Alternate lines
are a selected sample, and this proxy is not validation of one-sided prices.
