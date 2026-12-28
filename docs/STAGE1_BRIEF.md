# Stage 1 brief: complete the data layer

Extend the existing Python package `nba_research`. Read README.md, audit/COVERAGE.md, docs/PLAN.md, the package and the migration first. Keep its design: change logs, independent steps, audit of every HTTP call, validation issues, pure normalisers separate from I/O. Do not rewrite working code. Do not build projections, picks or UI.

Ground rules: never edit the existing migration, add new ones. Never print, log, archive or store an API key (including in URLs, exception text or params). Do not commit, push, or call paid APIs. Do not access DATABASE_URL. Python 3.13 and 3.14 must both work. Windows console: ASCII output only.

## A. Odds API (the-odds-api.com v4)
- Host `https://api.the-odds-api.com`, env `ODDS_API_KEY`, send the key as header `x-api-key`. Sport `basketball_nba`.
- `GET /v4/sports/basketball_nba/events` is free. `GET /v4/sports/basketball_nba/events/{id}/odds` costs (unique markets returned) x (regions); up to 10 `bookmakers` counts as one region. Use `oddsFormat=american`.
- Response: `bookmakers[].key`, `.markets[].key`, `.markets[].last_update`, `.outcomes[]` where `name` is Over/Under, `description` is the player, `price`, `point`.
- Headers: `x-requests-remaining`, `x-requests-used`, `x-requests-last`. Record them per call (nullable new columns on nba.api_calls plus a `provider` column).
- Markets: `player_points, player_rebounds, player_assists, player_threes, player_points_rebounds_assists, player_points_rebounds, player_points_assists, player_rebounds_assists`, and the same names with `_alternate` (no alternates for threes).
- Bookmakers configurable, default fanduel, draftkings, betmgm, williamhill_us, fanatics, espnbet, betrivers, bovada (max 10; reject more).
- Store in nba.prop_odds_log with source `odds_api`, vendor = bookmaker key, jurisdiction `US` (FanDuel `US-proxy`). Map prop types to the BDL names. Alternate outcomes are stored separately from main lines so a later reader can tell them apart (extend the market_type check). Integer lines can push: keep the line as given. Do not mix sources when closing rows: one source's fetch must never close the other's rows, and an absent bookmaker in a successful response is "removed" only for games actually fetched.
- Match events to BDL games by both team names and tip time within 6 hours. Match players by normalised name (accents, punctuation, Jr/Sr/II/III/IV) only among active players on the two teams. Exactly one match is confirmed in nba.player_xref; anything else is quarantined with candidates and its odds are not stored. A traded player must not keep a stale mapping that breaks matching: re-validate the team each run.
- Budget: separate command and flag, NOT part of the 15-minute collect by default. Estimate cost before each game and stop before going below `ODDS_API_RESERVE` (default 500) or above `ODDS_API_MAX_PER_RUN` (default 300), with a validation issue saying which games were skipped. Unknown remaining credits: get them from the free events call first.

## B. Official NBA injury report
- URL `https://ak-static.cms.nba.com/referee/injury/Injury-Report_{YYYY-MM-DD}_{HH_MM}{AM|PM}.pdf` for reports every 15 minutes (verified 2025-12-22 onward). Older hourly format `_{HH}{AM|PM}.pdf` verified 2023-12-15 to 2025-12-15. The exact switch day is unknown, so try both for dates from 2025-12-15 to 2025-12-22. Times are Eastern. Missing files return 403, which is normal for "not published", not a failure.
- Live: walk back from now in 15-minute steps, up to 3 hours, and take the newest. No report found is critical.
- Parse with pdfplumber using word positions, not plain text. Sample at the path given in the task prompt. Columns (x0, page 842 wide): GameDate 23, GameTime 120, Matchup 200, Team 264, PlayerName 425, CurrentStatus 586, Reason 666. Derive them from the header row rather than hard-coding. Headers may appear only on page 1. Date, time, matchup and team carry forward across rows AND pages. Reason text wraps above and below its player row: attach each reason line to the correct player, including across a page break. Words are joined without spaces ("ClevelandCavaliers", "UdehJr.,Ernest"), so match on space-free normalised names; tune extraction tolerance if it recovers spaces reliably. Handle "NOT YET SUBMITTED" team rows.
- Statuses: Out, Doubtful, Questionable, Probable, Available. Any other value is a warning issue.
- Tables: a report table (report time ET and UTC, url, sha256, fetched time) and append-only report entries, plus per-team submission status per report. Keep every distinct report; do not deduplicate away the report timestamp. Matching rules as in A; unmatched names are kept with null player_id and flagged.
- Provide a view or SQL function answering "latest report at or before time T" so backtests cannot see later reports. The join key for live use is ingestion time; for backfilled reports it is the report's own timestamp. Make that explicit.
- A parse that yields zero rows, or fewer teams than the slate needs, is critical, never "everyone is healthy".

## C. History from BallDontLie
- Tables and idempotent upserts for per-game player box stats (`/v1/stats`), advanced stats (`/nba/v2/stats/advanced`, period 0 only) and starters (`/v1/lineups`, 2025-26 onward). Keep team_id from the stat row, not the player's current team. `min` is a string ("29", "29:31", "", null) stored as numeric minutes; blank or 0 is did-not-play. Real samples are in audit/samples/.
- Games must be loaded before stats, with final scores. Derive overtime from `period`. 
- `backfill --seasons 2023 2024 2025 2026`: resumable by date, safe to interrupt and rerun, does not mark a date done unless all its pages succeeded and its games are final. `backfill-injuries --from --to --times 17:00 ...`: same properties, polite pacing (at least 0.5 s between requests).
- `stats-update`: refresh the last 3 days for stat corrections.
- The existing collector closes its run as failed only when exactly 6 steps fail; make that count correct as steps are added.

## D. Pick eligibility (player and injury safety)
A pure, tested function plus a DB loader returning, for a player and game at time T: `eligible` (bool) and machine-readable reasons. Fail closed. Not eligible when: current team is not one of the two teams; active-roster data older than 24 h; no official report, or the latest is older than 90 minutes; the team has not submitted; status Out, Doubtful or Questionable; BDL says Out; game started or postponed. BDL Day-To-Day with no official listing after the team has submitted is eligible with a caution. Probable is eligible with a caution. Also list unavailable teammates.

## E. CLI
`odds`, `injuries`, `backfill`, `backfill-injuries`, `stats-update`, `health`. `health` prints ages of each source, missing configuration by name only, quarantined names and issues from the last run. Injury report collection also joins the normal `collect` pass. Update README and requirements, using plain language for a non-technical owner.

## F. Tests
Unit tests for every rule above without network, including adversarial cases: same last name on both teams, traded player, unsubmitted team, reason wrapping across pages, over-budget stop, partial fetch not closing rows, key never appearing in records or errors. Generate synthetic fixtures; do not commit provider data. Database tests run only when `TEST_DATABASE_URL` is set, against a disposable database, and skip otherwise. They must apply all migrations from empty and exercise the collector end to end with a fake client, including a second run for idempotency. Run the whole suite before finishing and report exactly what was and was not verified.
