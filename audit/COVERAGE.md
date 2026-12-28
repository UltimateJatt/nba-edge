# BallDontLie (GOAT) data coverage audit

- **Probed:** 2026-10-19 20:06 UTC with the live key (`audit/probe_bdl.py`; summary in `audit/probe_summary.json`, raw samples in `audit/samples/` — git-ignored).
- **Docs:** https://docs.balldontlie.io/ (read 2026-10-19).
- **Tier:** GOAT, $39.99/mo. All 26 probed endpoints returned HTTP 200.
- **Rate limit:** 600 requests/min, confirmed by `x-ratelimit-limit: 600`. `x-ratelimit-remaining` and `x-ratelimit-reset` (epoch seconds) arrive on every response and are used for quota monitoring.
- **Auth:** `Authorization: <key>` header. Pagination uses `cursor` + `per_page` (max 100), with `meta.next_cursor`.
- **Season numbering:** `season` is the starting year (2025 = 2025-26). The 2026-27 regular season opens 2026-10-20.

Legend: ✅ available and verified live · ⚠️ partial or caveated · ❌ not available · ❔ documented but not verified

## Coverage matrix

| Required input | Status | Endpoint | Historical coverage | Update / timestamp semantics | Extra cost |
|---|---|---|---|---|---|
| Schedule, tip time, status | ✅ | `/v1/games` | Back to 1946 (2015 verified) | `datetime` = scheduled tip in UTC. `status_state` takes scheduled / in progress / final. `postponed` flag. **No `updated_at`.** ⚠️ The 2026-10-20 BOS@DET tip shows 19:00Z (3 pm ET), which may be a placeholder: re-check close to game day. | — |
| Stable team IDs | ✅ | `/v1/teams` | — | 89 rows, including defunct franchises; only 30 have a conference. Filter to those. | — |
| Stable player IDs | ✅ | `/v1/players`, `/v1/players/active` | — | Integer IDs, mixing small legacy IDs (e.g. 3) and large new ones (e.g. 1057263194). `team` = current team only. | — |
| Rosters / trades | ⚠️ | `/v1/players/active` | Current snapshot only | **No transaction feed and no roster history.** A trade appears only as a changed `team` on the player. We detect it by diffing our own snapshots, and use the team in each game log for history. | — |
| Player game logs and minutes | ✅ | `/v1/stats` | Back to 1946 | `min` is a **string** ("29"). Per-period queries via `period`. | — |
| Starters (historical) | ✅ | `/v1/lineups` | 2025-26 onward | `starter` boolean for each player. | — |
| **Confirmed pregame lineups** | ❌ | `/v1/lineups` | — | **Empty until the game starts** (verified on game 21717855). Starters are unknown pregame. | Would need another source |
| Box scores | ✅ | `/v1/box_scores`, `/v1/box_scores/live` | By date | Live endpoint is empty when no games are in progress. | — |
| Injuries / availability | ⚠️ | `/v1/player_injuries` | **Current snapshot only** | Fields: `status` (Day-To-Day, Out), `return_date`, free-text `description`. **No published/updated timestamp, and no Questionable / Doubtful / Probable levels.** Freshness = our ingestion time. "First seen" and status changes come from our own snapshots. | — |
| Injury change events (webhooks) | ❌ on GOAT | Webhooks `nba.injury.created` / `.updated` / `.cleared` | Forward only | Listed on https://www.balldontlie.io/webhooks/ (checked 2026-10-19). **Injury events need ALL-ACCESS; GOAT gets only `nba.game.started` and `nba.game.ended`.** Signed (HMAC-SHA256) push with `event.created_at`, up to 1 minute delay, and a public HTTPS receiver required (e.g. a Supabase Edge Function). On GOAT we poll and snapshot instead. | ALL-ACCESS $299.99/mo |
| Minutes restrictions | ❌ | — | — | Not a field. Sometimes mentioned in `description` text. **Not parsed automatically:** a manual override covers it. | — |
| Possessions, pace, usage | ✅ | `/nba/v1/stats/advanced` (1996+), `/nba/v2/stats/advanced` (2015+) | Per game, per period (v2) | **Only after the game is final.** v2 adds possessions, touches, rebound chances, contested shots and matchup data. | — |
| Shot attempts and free throws | ✅ | `/v1/stats` | Back to 1946 | FGA, 3PA, FTA, OREB, DREB. | — |
| Shot locations | ⚠️ | `/v1/plays` (coordinates), v2 `pct_pts_paint`/`pct_pts_midrange_2pt` | 2025-26 onward | Missing coordinates use sentinel values (`-214748340`). We must treat them as null. | — |
| Season and team averages | ✅ | `/v1/season_averages/{cat}`, `/nba/v1/team_season_averages/{cat}` | 1996 onward | **No as-of date.** These are current aggregates and leak future data in backtests. Use them only for live display. Backtests rebuild from game logs. | — |
| Lineup combinations / on-off | ❌ | — | — | No endpoint. Could be derived from play-by-play substitutions later (substantial work). | — |
| Play-by-play | ✅ | `/v1/plays` | 2025-26 onward | `wallclock` UTC per event. | — |
| Provider projections | ❌ | — | — | None documented. DFS draftables exist but are ❔ unverified, with no documented projection field. | — |
| Game odds (ML, spread, total) | ✅ / ⚠️ | `/v2/odds` | **Live only.** A past date returned 0 rows. | 12 vendors including `fanduel`. American odds as integers, lines as strings. `updated_at` = **BDL's last poll of the book, not the price-change time** (all FanDuel props in one game share one timestamp). | — |
| Opening game odds | ✅ | `/nba/v2/odds/opening` | Last completed season and current season | `opened_at` per vendor. This is the opening price, **not** a 60-minutes-before-tip price. | — |
| Player props | ✅ / ⚠️ | `/v2/odds/player_props?game_id=` | **Live only. BDL stores no history.** | FanDuel on one game: O/U markets for points, rebounds, assists, threes, PRA (`points_rebounds_assists`), P+R, P+A, R+A, plus many *milestone* (X+) markets. No pagination. | — |
| Opening player props | ✅ | `/nba/v2/odds/player_props/opening` | Last completed season and current season | `opened_at`. FanDuel included. | — |
| Market status (suspended / open) | ❌ | — | — | No status field. A market that disappears from the response is our only signal. | — |
| Settlement rules | ❌ | — | — | Not provided. FanDuel house rules (OT included, player must play, etc.) are configured manually per market. | — |
| **FanDuel Ontario jurisdiction** | ❌ | — | — | No jurisdiction field. Deeplinks are null or US-state based. **Decision (user, 2026-10-19):** use BDL FanDuel as a labelled "US proxy" and downgrade recommendations. Manual Ontario price entry stays available. | — |

## Gaps and design consequences

1. **No pregame confirmed starters.** Starting status is modelled as a probability from recent starts and injuries. The confidence of any projection that depends on it is capped. A manual "confirmed starter" override is provided.
2. **No injury timestamps or history.** Every injury pull is stored as a snapshot with our ingestion time, and history is built forward from 2026-10-20. Past availability (seasons before we began collecting) **cannot be reconstructed**. Backtests on those seasons use "who actually played" and are labelled as optimistic (hindsight availability).
3. **No historical odds except opening lines.** A returns backtest at the 60-minute price is impossible for past seasons. We can backtest only against **opening** lines (labelled as such), and run **forward paper tracking** from opening night with our own odds snapshots.
4. **BDL's `updated_at` is a poll time.** Freshness is measured with it, but it does not tell us when the price moved. Line movement is detected by diffing our snapshots.
5. **Season averages have no as-of date.** They are never used as model inputs in validation, only in the live dashboard.
6. **US FanDuel as an Ontario proxy.** Every price is tagged `jurisdiction = 'US-proxy'`. Opportunities get a robustness penalty and the label "verify price in FanDuel Ontario before acting".
7. **Combined props:** PRA, P+R, P+A and R+A exist as separate markets, so correlation modelling is required.
8. **Milestone markets** (e.g. 20+ points at a single price) are one-sided. No-vig is impossible without a matching opposite outcome, so they show raw implied probability only.

## Update cadence and quota

A full slate refresh is about `1 games + 1 injuries + ⌈odds rows/100⌉ + 1 props call per game`. For 15 games that is roughly 20–25 requests, which is well within 600/min. The quota is not a constraint; the GitHub Actions cron start delay is.
