# Stage 3 brief: picks, parlays, boosts, lotto

Read docs/STATUS.md (last two sections) first. These rules replace the gate, parlay and stake rules in docs/PLAN.md; update PLAN.md to match. The user wants legs that win about 60-70% of the time, 3 to 5 per parlay. They are not proven profitable, so every pick and parlay carries label "unproven". The app never places bets.

Keep the code small and in the existing style. New package `nba_research/picks/`: pure functions for pricing, selection and parlay building, separate from database reads and writes. No new dependencies. Don't touch `nba_research/model/`, `data/`, or the existing migrations.

## 1. Legs, as of a time T (default now; `--at` ISO timestamp for replays)
Read every input as of T from the change logs: first_seen_at<=T and (closed_at is null or closed_at>T). Nothing seen after T may influence a run, including last_seen_at advances, box scores of games on or after the slate date, and game state.

Prices: source 'odds_api' only. A price is usable when it was confirmed no more than 20 minutes before T. last_seen_at is overwritten on later polls, so for replays treat a row as confirmed at T when first_seen_at<=T and some successful Odds API odds call for that game (nba.api_calls) lies in [T-20min, T] while the row was open. If you find a simpler correct method, use it and say so.

Markets: points, rebounds, assists, PRA, P+R, P+A, R+A. Never threes.

Two pricing methods. Never mix them in one estimate:
- `alternate`: FanDuel alternate Over. implied = mean of 1/decimal over other books' alternate Over at the identical line, at least 3 books. chance = sigmoid(0.948*logit(implied) - 0.237).
- `main`: FanDuel two-sided line, Over and Under. chance = mean of other books' proportional no-vig chance at the identical line, at least 3 books.
estimated return = chance*decimal - 1. Constants live in one config dict with a version string, stored with each run.

Leg rules, each with a machine-readable rejection reason:
- decimal price 1.3333 to 1.6667 inclusive (-300 to -150)
- estimated chance >= 0.60 (added after the first trial, 2026-12-16)
- estimated return >= -0.05
- eligibility.load(...) says eligible. Keep its cautions on the leg.
- at least 10 played games and mean minutes >= 15 over the player's last 10 played games, current and previous season
- no Over on the favourite's top scorer (highest mean points over last 10 played among eligible teammates) when the median spread across books is 9 or more. Missing spread adds caution `no_spread`, does not reject.
- same player/market/side/line in both methods: prefer `alternate`
- caution `untested_market` for alternate P+R/P+A/R+A and for every `main` leg. Only alternate PTS/REB/AST/PRA overs were tested.

Per game, up to 3 picks, at most one per player, ordered by estimated return (deterministic tie break: chance desc, player_id, market, line). Zero is valid. Keep counts by rejection reason for display.

## 2. Parlays. `best` = each game's first pick, ranked by estimated return
- 3-leg $5: ranks 1-3. 4-leg $4: ranks 4-7 if they exist, otherwise ranks 1-4. 5-leg $3: ranks 1-5. Skip when there are too few games.
- Lotto $2: add best picks in rank order until combined decimal >= 11.0. Minimum 4 legs, maximum 8. If it ends below 11.0, still return it with caution `below_1000`.
- A parlay identical to one already built is skipped.
- Different games are treated as independent: chance = product, price = product. Store combined decimal, American odds, chance, estimated return, stake, payout if it wins.
- Boosted same-game, $6 (never above the user's max bet): input boost percent, minimum legs (3 or more), optional minimum combined odds, maximum bet, optional minimum odds per leg. For each game use N = minimum legs different players, the highest-ranked qualifying legs (look past the 3 displayed picks). Reject if unboosted combined odds miss the minimum. boosted decimal = 1 + (d-1)*(1+boost). Return the best game by boosted estimate plus alternatives.
  The product price is only a guess for same-game parlays. Status is `needs_quote` until the user supplies FanDuel's quoted odds. With a quote, recompute using the quote: `good` when chance*boosted decimal - 1 >= 0, else `skip`. Also show the lowest American quote that would be `good`.
- Hard cap: total stakes per slate date never exceed $20. Unused money is never moved to other parlays.

## 3. Storage: migration 20261217000005_picks.sql, schema nba
Append-only: pick_runs (slate date, as_of, created_at, config jsonb + version, replay flag, counts), picks (all fields needed to explain and grade it later), parlays (kind, stake, prices, chance, status, boost terms, quote), parlay_legs. The latest non-replay run for a date is current. Reprinting a run must not need odds again.
Each run lists changes against the previous non-replay run for that date: picks added, dropped (with the reason now), price moved.

## 4. Grading
`grade --date`: from nba.box_stats for final games. No box row or 0 minutes = void, equal to line = push. Void and push legs leave the parlay (price 1). A leg is ungraded until its game is final with box scores. Store results separately from picks; regrading is idempotent. Report by label: n, hit rate, average predicted chance, return.

## 5. CLI
`picks [--date] [--at] [--json]`, `boost --percent --min-legs [--min-odds] [--max-bet] [--min-leg-odds] [--game] [--quote]`, `grade --date`. Plain readable text for a non-technical reader: player full name, matchup, side/line, American odds, estimated chance, cautions in words. ET times. Say clearly when there are no picks and why. Prices are US FanDuel: print "confirm in your FanDuel Ontario app".

## 6. Tests
Pure tests for every rule above including boundaries, the $20 cap, small slates, duplicates, boost arithmetic, quote good/skip, void/push grading. Database test (existing TEST_DATABASE_URL pattern) that rows first seen after T, and rows last confirmed over 20 minutes before T, are not used. All existing tests must still pass. Use the local test database only. Never use the saved DATABASE_URL, call any API, or print secrets.

Done means: tests pass, `picks`, `boost` and `grade` work on a seeded local database, and docs/STAGE3_METHOD.md (under 80 lines) records any deviation from this brief and why.
