# Status

## Stage 1: data (verified 2026-12-16)
- Supabase tables created; collection run live (18 games, about 17,500 FanDuel props, 140 injury-report players).
- Odds API live: 15 credits per game for 8 books, 15 markets. Plan allowance 20,000 credits. Tonight's 13 games cost 210 including a test.
- FanDuel main lines, BallDontLie vs Odds API: 1,060 of 1,073 identical. The rest differ by a line and must be held back by the pick gate.
- Official injury PDFs parsed and checked against the page. Archive goes back to at least December 2023.
- Surname-only matching matched Seth Curry to Stephen Curry; now needs the same injury from a second source.

## Open
- Automatic runs are not set up. Data is only collected when a command is run on this PC.
- History (2023-24 onward) is loading into a local test database; it still has to be loaded into Supabase.
- Historical player prop prices cost 10x credits, so test on a sample, not every game.
- Supabase grew to 51 MB after one night; raw odds need a retention rule before automatic runs start.

## Next
Stage 2: projections and walk-forward testing. Show the user the results before stage 3.

## Stage 2: projections (final test run once, 2026-12-16)
Season 2026-27 to Dec 15, 54 game days, never used for building. Hash in data/final_runs.jsonl.
- Calibration held: blend 60%+ predicted 62.5%, hit 63.1% (n=2,241). Log loss beat consensus by 0.00081 [0.00023, 0.00137].
- Learned minutes error 4.50 vs 4.83 baseline.
- Return at blend EV >= 0 on FanDuel OPENING prices: +6.6% [3.9, 8.8], n=8,295. NOT evidence of a live edge: where no other book opened after FanDuel it was -2.8% [-9.9, +4.6], n=497; with consensus rebuilt at FanDuel's opening time, -1.8% [-8.4, +4.6], n=944.
- 60%+ at any price loses 3.7% [1.3, 6.2]. Likely is not the same as good value.
- No standalone rule (blowout, streaks, assist unders, threes, big-man rebounds) reliably adds to the blend across both seasons.
- Legs from the same player correlate 0.35. Teammates and opponents average near 0.
- Alternate-line probabilities from one anchor are not accurate enough (above anchor: predicted 38.6%, hit 42.5%).

Same-moment live check, 2026-12-16 17:57 ET, 13 games, consensus only (no model): 1,776 FanDuel main sides excluding threes, 50 at fair price or better, 1 of them 55%+, none 60%+. Alternates with a two-sided consensus: 1,119, 68 fair, 1 at 55%+, none 60%+.

Consequence: the 60% + fair price gate gives almost no picks an hour before tip. Gate decision is with the user.
The 2026-27 season to Dec 15 is now used up as a holdout. Further proof must come from forward tracking.

## Approach test: 60-70% legs, 3 to 5 per parlay (2026-12-16)
User direction: no 50% legs. Legs about -150 to -300, parlays of 3 to 5, lotto = best pick per game at about -250.
Data: 12 random nights (6 per season), 92 games, FanDuel alternate OVERS one hour before tip, PTS/REB/AST/PRA. Scripts and raw responses in data/approach. Credits 19,790 -> 16,046.
- Unselected legs lose: -300 to -250 hit 67.6% (needs 73.5%), -250 to -200 hit 63.4% (needs 69.5%), -200 to -150 hit 57.1% (needs 63.4%).
- Best leg per game, 88 legs, average about -225, three ranking methods: hit 72.7% / 72.7% / 68.2%, needs about 69%. Returns +4.9%, +5.8%, -1.1%; every interval spans zero.
- Best two per game, 177 legs: -1.2%, -2.4%, +4.8%. The ranking of methods flips, so no method is proven better.
- Adding projections to other books' prices did not improve log loss on alternates (0.65016 vs 0.64994).
- All-games lotto (5 to 9 legs): won 1, 2 and 0 of 12 by method.
- Standard lines, best per game at 60-75%: 2025-26 about break-even (n=325), 2026-27 +2.9% to +6.6% (n about 318). Opening prices, so same timing caveat.
- Not tested: same-game parlay pricing, alternate unders, P+R / P+A / R+A alternates.

## Stage 3: picks, parlays, boosts, lotto (built 2026-12-16)
Rules in docs/STAGE3_BRIEF.md, method in docs/STAGE3_METHOD.md. 121 tests pass.
- After the first trial: added a 60% minimum chance per leg. Boost legs skip the -5% return limit, since the boosted ticket is judged on FanDuel's quote. Player checks now read each game once (Supabase run 117 s -> 7 s, identical picks).
- Trial on 2026-12-16 prices at 17:58 ET: 14 picks in 10 of 13 games, none in the rest. Estimated returns before any boost: 3-leg -7%, 4-leg -13%, 5-leg -13%, lotto -19%. Boosted 3-leg at 30%: +6% at the product price, good only at a quote of +215 or better.
- Supabase: migrations 04 and 05 applied, 1,703 games and 58,100 box rows added, 110 MB. anon has no access to schema nba.
- Not verified: grading on real final box scores (tests only), a live run with fresh odds, FanDuel same-game quotes. /codex:review not run because this folder is not a git repository.

## Stage 4: web app (built 2026-12-16)
Brief in docs/STAGE4_BRIEF.md, method in docs/STAGE4_METHOD.md. 126 tests pass, web build passes.
- Checked in a browser at 375, 320 and 1280 px: all five tabs, boost GOOD/SKIP, bet logging, the $20 warning, failed refresh, player panel. No sideways scrolling or console errors.
- Fixed after Codex: price query repeated per row (a slate took minutes, now about 1 s locally), endless reload when the browser clock is ahead of the server, duplicate injury rows, wording.
- Supabase: migration 06 applied. Real app run from the start file: screens load in 0.3 to 2 s, live refresh under a minute, 0 credits used because all games had started.
- Not verified: refresh with fresh odds before tip, grading on real final scores, a physical phone on Wi-Fi, FanDuel same-game quotes. No formal /codex:review (needs git).

## Rules 3.2 (2026-12-17, user decision)
User accepts FanDuel's markup: the goal is legs that hit. Picks now rank by estimated chance first, then return.
The 5% return floor is now a label ("Below the price bar"); a hard floor stays at -12%. Boosts still rank legs by return.
Dec 17 at 5:12 PM prices: 3.1 gave 0 picks; 3.2 gives 3 per game, mostly -270 to -300, returns -6% to -9%. 127 tests pass.

## Phone access (2026-12-18, user chose Tailscale)
Tailscale Serve on the PC forwards https://<pc>.<tailnet>.ts.net to 127.0.0.1:8200; the app stays bound to 127.0.0.1.
The app accepts that HTTPS origin only from loopback with a *.ts.net host, sets Secure cookies there, and keeps the PC
awake while serving. "Set Up Phone Access.cmd" runs `tailscale serve --bg 8200` once. 128 tests pass.
Not yet tested on the real tailnet (Tailscale not installed yet).

## Factor backtest (2026-12-22)
Brief docs/FACTORS_BRIEF.md; Codex code data/approach/factors.py; report data/reports/factors.md (+csv).
Main over/under lines: 54k discovery (2025-26), 24k confirmation (2026-27). No single factor and not the combined model
improved holdout log loss (combined worse: -0.95e-3). Codex's "Held up" rule (any bucket, confirmation CI only) is too
loose; under a stricter both-periods reading only two weak signals remain: cold last-10 (0-2 of 10, about -1 to -1.5 pt
vs prediction, both periods on alternates; same direction on main lines) and FanDuel stingier than consensus on the over
(about -1 to -1.4 pt). Hot streaks, teammates out, return from injury, minutes trend, rest, blowout, total, opponent,
venue: not confirmed. Line movement not testable (opening prices only).

## Rules 3.3: last-10 record (2026-12-23)

Added after the factor backtest (`data/reports/factors.md`).

- Every pick carries `trend`: the hits in the player's last 10 games with minutes against the line, the games counted and the average. A player with fewer than 10 games gets no record.
- **Cold:** an over hit 2 times or fewer in 10. The chance drops by 1.5 points before the 60% gate, and the caution `cold_last_10` is added. This was the only trend that held up in both seasons.
- **Hot:** an over hit 9 or 10 times in 10. It is a label only, with no change to the chance, because it did not hold up last season.
- Unders show their record but get no label, because they were not tested.
- **Ranking:** chance is rounded to the nearest point, then the better estimated return wins. When two legs have about the same chance, the one where FanDuel's price is closest to the other books ranks first.
- Boost ranking is unchanged.
- **Checks:** 131 tests pass. A replay of Dec 22 at 6:52 PM ET (rolled back) gave 9 picks. Of 97 legs in the pool, 1 was Cold (Barrett over 19.5 points, now 65.7%) and 9 were Hot.

## Robustness backtest (2026-12-31)
Brief docs/ROBUST_BRIEF.md; Codex code data/robust/robust.py; report data/reports/robust.md (+csv). Data copied
read-only from Supabase into data/robust/ (box scores to Dec 30; fresh holdout = all books' props 60 min before tip,
Dec 16-29, never used before). Ideas from a projection-style checklist: volume vs shooting spikes, minutes stability,
stat volatility (CV) and cushion, foul rate, offensive-rebound share, pace, stage-2 projection disagreement,
blowout by side and market, market calibration, unders.
- Codex judged most ideas on the app-like main-line band (402 / 304 / 23 rows): far too small. Its three "Held up"
  calls (CV B/C, low cushion) rest on 4-8 fresh rows and are rejected.
- On all main overs (54k / 24k / 5k) every bucket sits within about 1 pt of the overall gap (-1.2 / -1.0 / -2.4).
  No log-loss gain that holds in both holdouts. Market: rebounds and P+R no worse than other markets historically;
  fresh rebounds -6.6 and R+A -5.9 (two weeks only, matches the live Results tab).
- Alternates (620 / 913 / 2,166): app chance is calibrated (fresh +1.9 [0.6, 3.4]). Only lead: low-volatility
  players (CV bucket A) +4.4 / +6.8 / +2.1 [-0.9, 5.9]; not seen on main lines. Watch, don't apply.
- Unders in the app band: +1.1 / +4.8 / -5.6. Not stable. Usage %, potential assists, rebound chances: too little history.
Decision pending with the user. Recommendation: no rule changes; optionally label and track volatility forward.

## Steady / Swingy labels (2027-01-01, user decision)
Display and tracking only; chance and ranking unchanged (replay of run 36 gives the same 12 picks).
- Each pick carries `swing`: cv = std/mean of the market stat over the last 15 played games, fouls per 36 over the
  same games, minutes_sd over the last 10. Steady = cv <= .38, Swingy = cv > .50 (alternate-line edges from the
  robustness backtest). Fewer than 15 games: no cv or label.
- Results adds three groups: Steady or swingy, Fouls per 36 minutes, Minutes steadiness. Older picks are filled in
  from box scores before their slate. Review after a month or two of picks before making any of it a rule.
