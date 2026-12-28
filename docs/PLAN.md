# NBA picks app: approved plan (2026-12-16)

Private, single user. Finds 0-3 player prop picks per game and builds parlays. It never places bets.

## Decisions
- Target roughly 60-70% wins. All picks and parlays are unproven.
- Use points, rebounds, assists, PRA, P+R, P+A and R+A. Never pick threes.
- Rank each game's best pick by estimated return. Use ranks 1-3 for $5, 4-7 (or 1-4) for $4 and 1-5 for $3. Skip short or duplicate tickets.
- Lotto costs $2. Take the first 4-8 ranked games until +1000, flag a shortfall.
- One profit boost costs up to $6, limited by the user's maximum. Use the required number of distinct players (at least three), checking leg and combined minimum odds. Confirm the same-game quote before judging value.
- Cap total stakes at $20 per slate. Never redistribute unused stakes.
- Main run: 60 minutes before the first game, rechecks to tip-off. Early run in the afternoon.
- Small real bets from the first live night, so unproven pick types must be labelled "unproven".
- Book: FanDuel Ontario. Feeds only have US FanDuel, so prices are labelled US-proxy and confirmed by the user.
- Screens (phone and computer): tonight's picks, parlays, injuries, player lookup, bet tracker and results. No ladder, streaks or Monte Carlo pages.

## Stage 3 pick gates
1. Apply as-of roster, injury and game eligibility. Require 10 played games across this and the previous season, averaging at least 15 minutes in the last 10.
2. Use Odds API prices confirmed within 20 minutes. Require FanDuel decimal 1.3333 through 1.6667 estimated chance at least 60% and estimated return at least -5%. Boost legs skip only the return limit, because the boosted ticket is judged on FanDuel's quote.
3. Require three other books on the same line. Calibrate alternate Overs and remove the margin on two-sided main lines separately. Prefer qualifying alternates for duplicates.
4. Block Overs on the eligible top scorer for a favourite of nine or more. Flag missing spreads.
5. Rank by estimated return, keeping up to three distinct players per game. Zero is valid.

## Stages
1. Data: Supabase, BallDontLie, Odds API, official injury reports, game-log history.
2. Projections and walk-forward testing. Results shown to the user before stage 3.
3. Picks, parlays, boosts, lotto.
4. Web app, reusing the February React design.
5. Scheduling, grading, and a check on a real slate.
