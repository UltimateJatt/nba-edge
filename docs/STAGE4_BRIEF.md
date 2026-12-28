# Stage 4 brief: private web app

Single non-technical user, used equally on a phone (about 375 px) and a computer. Runs on this PC for now and must be hostable later. It never places bets. Read docs/PLAN.md, docs/STAGE3_METHOD.md and nba_research/picks/ first. Keep it small. Dependencies are already installed: Flask, waitress, React 19, Vite 8. Add no others. Add flask and waitress to requirements.txt.

## Money policy (user decision 2026-12-16, replaces the stage 3 stakes)
- Only a boost whose FanDuel quote is `good` is ever a real-money suggestion. Its stake is min($6, the boost's max bet, $20 minus real stakes already logged for that slate date). Zero left means no suggestion.
- The 3-, 4-, 5-leg and lotto parlays are paper: tracked with their existing $5/$4/$3/$2 as pretend stakes. Show them every night, labelled "Tracking only, don't bet". Never show a paper ticket's estimated loss as if it were a recommendation.
- Store mode `paper` or `real` on tickets. Show paper and real results separately, never added together.

## Backend: nba_research/web/
`create_app(database_url, clock=..., jobs=...)`, served by waitress via `cli serve [--port 8200] [--lan]`. Serves web/dist plus a JSON API. SQL stays in Python modules, parameterized, with short-lived connections.
- GET /api/slate?date= : current saved run (never recompute), every game that date including those with no picks and why in plain words, tickets, changes since the previous run, price age, whether each game has started, and counts. Use store.saved.
- POST /api/refresh : one background job at a time. Runs collection with odds, then a live pick run for today. GET /api/refresh returns state idle/running/done/failed, a plain message and the last finish time. Before running, the UI shows the estimated credits: 15 x games not yet started. Partial collection is reported as such, and a failed odds step must not produce a new pick run. After a run, report credits left.
- POST /api/boost : terms plus optional quote, calculated from the current run's saved qualifying pool so it is instant and never creates a new pick run. Store that pool with the run: new migration 20261217000006_web.sql. Refuse games that have started and prices over 20 minutes old (say to refresh first).
- Bets: POST /api/bets logs a bet the user says they placed (ticket snapshot with legs, boost terms, actual stake, actual American odds before boost, book FanDuel Ontario, time). DELETE marks it removed, never hard-deletes. A bet that takes the night's real total over $20 is still recorded, because it happened, but returns a clear warning.
- POST /api/results : background job. stats-update, then grade every ungraded slate date that has final box scores: picks, paper tickets, bets. Refactor store.grade to return data and have the CLI print it. A postponed game must not stop the other games that day from loading or grading. Its legs are void.
- GET /api/results : real bets (staked, returned, profit, record) and paper tickets by kind, and picks (n, hit rate, average predicted chance), each using only the last live run made before each game's tip. Show n, and "too few to judge" under 100 picks or 50 tickets.
- GET /api/injuries?date= : teams playing that date, from the latest official report plus BallDontLie, with report time and teams that have not submitted.
- GET /api/players?q= and /api/players/<id> : name search, then last 10 played games (PTS REB AST PRA MIN), season averages, status, and tonight's FanDuel lines with our estimated chance where one exists. Label as the other books' view, not a projection.

## Security
- Default bind is 127.0.0.1. `--lan` binds 0.0.0.0 and refuses to start unless APP_PASSCODE (at least 8 characters, read through config._env) is set.
- If APP_PASSCODE is set, everything under /api except login needs a session. Compare with hmac.compare_digest. Cookie HttpOnly, SameSite=Strict, Secure when served over https, 30 days. Signing secret from APP_SECRET or random per start. Limit failed logins to 5 per 15 minutes overall.
- Without a passcode accept only Host localhost/127.0.0.1 (DNS rebinding). All POST/DELETE need JSON and a same-origin Origin header. CSP default-src 'self', no inline script, nosniff, no framing.
- Errors return a short plain message, never exception text, SQL, connection details or keys. Validate all input types and ranges.

## Frontend: web/
Vite + React, plain CSS. web/src/styles.css is the February app's stylesheet: keep its palette, card, overlay and table look, and replace what isn't used. System fonts only, no external requests. The old components in the February app's frontend/src folder are read-only reference.
Five tabs: bottom bar on phones, top bar on computers.
1. Tonight: date bar, price age, Refresh button with credit estimate, changes ("Dropped: ... now Questionable"), then a card per game with picks (player, "Over 8.5 rebounds", "needs 9+", odds, chance bar, cautions in words). Started games dimmed. Player names open the player panel.
2. Parlays: boost calculator first (percent, min legs 3-6, min odds, max bet, optional game), ranked games with legs and "lowest quote that's worth it", a quote box, then a large GOOD or SKIP with the reason and suggested stake, and "I placed this bet". Below it the paper tickets.
3. Injuries: grouped by game, colour plus text for status, filter box.
4. Players: search and panel.
5. Results: real money first, then paper, then pick accuracy. Update results button.
Requirements: all odds and times in American odds and ET; every price screen says "US FanDuel prices. Confirm in your FanDuel Ontario app."; tap targets at least 44 px; visible focus, labels on inputs, aria-live for job status, overlays close with Escape and trap focus; text contrast at least 4.5:1 (the old --text-muted fails, so lighten it); no horizontal page scroll at 320 px; loading, empty, error and stale states on every tab. No emojis as icons. Plain words, no jargon such as EV or no-vig. A short "unproven" note once per screen, not on every row.

## Tests and done
Flask test client with the existing TEST_DATABASE_URL pattern and an injected clock: auth, host and origin checks, refresh locking and failure, boost boundaries (19/21 minute prices, started game, remaining $20), bet logging and over-cap warning, paper and real kept apart, postponed game, results using the last pre-tip run. All existing tests still pass. `npm run build` succeeds. docs/STAGE4_METHOD.md under 80 lines with deviations. README gets short start instructions for a non-technical Windows user, plus `Start NBA Picks.cmd` in the project root that builds if needed, starts the server on 8200 and opens the browser.
Never use the saved DATABASE_URL or API keys, call external APIs, or print secrets. Don't touch nba_research/model/, data/ or existing migrations.
