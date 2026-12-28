# Stage 5A brief: the app runs on its own

Goal: GitHub Actions runs collection, picks and grading on time with no manual step, triggered by a
Supabase timer. Mirror the NFL Edge project (read-only reference, do not edit it):
the NFL Edge project folder on this PC — see `nfl_edge/auto.py`, `.github/workflows/nfl.yml`,
`supabase/migrations/006_trigger.sql`, `scripts/set_dispatch_token.py`, `tests/test_stage4.py`.

Facts:
- NBA and NFL share ONE Supabase database. Schemas `nba` and `nfl`. `pg_cron`, `pg_net`, `supabase_vault`
  are already installed. Cron job `nfl-dispatch` exists. **Never create, change or drop anything in the
  `nfl` schema or the `nfl-dispatch` cron job.**
- The Odds API key is shared with NFL. A refresh costs about 15 credits per game (10 games ≈ 150).
  `config.py` already has `ODDS_API_RESERVE` (default 500) and `ODDS_API_MAX_PER_RUN` (300); raise the
  reserve default to 1000 so NBA never uses NFL's last credits.
- GitHub repo will be private `UltimateJatt/nba-edge`, branch `main`. Private-repo Actions minutes are
  limited (2,000/month shared with NFL), so runs that do nothing must be rare and fast.
- Existing pieces to reuse, not rewrite: `collector.run_collection(settings, command=..., with_odds=...,
  options=day)`, `picks.store.run(cur, day, t, False)`, `picks.store.grade(cur, day)`, and the refresh
  logic in `nba_research/web/__init__.py` `work()` (prices failed → keep previous picks; partial flag).
  Factor that logic into a shared function the web app and the auto job both call, so behaviour stays
  identical; keep the web tests passing.
- Picks need FanDuel prices under 20 minutes old and an official injury report under 90 minutes old.
- All user-facing times are Eastern (`picks.store.ET`).

Build:
1. `nba_research/auto.py` with a pure `decide(now, tips, history)` (no I/O, fully unit tested) and
   `run(force=False)`. Rules, all catch-up style (a late or missed trigger still acts):
   - **Picks:** for each slate (ET date) the first refresh with odds when the first tip is 20–75 minutes
     away. Then one more refresh for later tip groups: any game tipping 90+ minutes after the slate's
     first tip gets a refresh when it is 20–75 minutes away, if the last pick refresh is 60+ minutes old.
     No more than 4 odds refreshes per slate. Skip when the credit reserve would be crossed, and record why.
   - **Free updates (no odds):** schedule + injuries collection at about 12:00 and 16:00 ET if not done
     since that slot.
   - **Grading:** stats-update then `store.grade` for every slate with ungraded picks/parlays/bets, once
     the slate's last game tipped 3+ hours ago, and again at about 09:00 ET as catch-up.
   - `force=True` runs a pick refresh now (if any game today hasn't started) plus grading.
   - Use a Postgres advisory lock so two runs (GitHub + the PC app) never overlap; the loser exits 0.
2. Table `nba.auto_runs(id bigserial pk, started_at timestamptz not null default now(), finished_at
   timestamptz, trigger text, action text, reason text, status text check (status in
   ('running','ok','partial','failed','skipped')), message text, credits_remaining int, pick_run_id bigint)`.
   Every run writes one row (skips too, with the reason). The Streamlit dashboard (built in parallel by
   someone else) reads this exact table — keep these column names.
3. CLI: `python -m nba_research.cli auto [--force] [--trigger github|cron|manual]`. Exit non-zero only on
   real failure.
4. Migration `supabase/migrations/20261228000007_auto.sql`: the table above; `nba.dispatch_due(at)` and
   `nba.dispatch(force boolean default false)` like NFL's but for workflow `nba.yml` in
   `UltimateJatt/nba-edge`, Vault secret name `nba_gh_dispatch`, input `{"task":"auto"}` (or
   `{"task":"auto","force":"true"}` when forced); revoke from public/anon/authenticated;
   `cron.schedule('nba-dispatch', '5,20,35,50 * * * *', 'select nba.dispatch()')` (idempotent: unschedule
   an existing `nba-dispatch` first). `dispatch_due` must be a conservative SQL mirror of `decide` so it
   only fires when the job will likely act (it may read `nba.games`, `nba.pick_runs`, `nba.auto_runs`).
   Target: about 6 or fewer dispatches on a typical 8–10 game night. Add a Python twin of `dispatch_due`
   and a test that checks it against `decide` over a simulated week.
5. `.github/workflows/nba.yml`: `workflow_dispatch` with inputs `task` (auto, grade, collect) and
   `force`; a backup `schedule` of at most 3 runs a day; `concurrency: nba`, `permissions: contents:
   read`, Python 3.13, pip cache, `requirements-jobs.txt`, secrets `BALLDONTLIE_API_KEY`, `ODDS_API_KEY`,
   `DATABASE_URL`, optional `ODDS_API_RESERVE` / `ODDS_API_MAX_PER_RUN`. Delete the old
   `.github/workflows/collect.yml` (never deployed; it would burn minutes every 15 minutes).
6. `requirements-jobs.txt`: what the jobs need (no flask, waitress or streamlit).
7. `scripts/set_dispatch_token.py`: copy of the NFL script for `UltimateJatt/nba-edge`, workflow `nba.yml`,
   Vault name `nba_gh_dispatch`. Hidden prompt; never print or store the token anywhere but Vault.
8. Tests in `tests/test_auto.py` (decide windows, catch-up, 4-refresh cap, reserve skip, grading timing,
   lock, SQL/Python mirror against the local test database). Run the full suite:
   `TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55433/postgres .venv/Scripts/python -m pytest -q --basetemp data/pytest-tmp-auto`

Do not touch: `streamlit_app.py`, `nba_research/ui/`, `.streamlit/`, `requirements.txt`, README, docs,
`nba_research/picks/rules.py`. Do not run migrations against Supabase, do not call paid APIs, do not
print secrets. Write files with LF line endings. Finish with a short summary of files and any decision
you had to make.
