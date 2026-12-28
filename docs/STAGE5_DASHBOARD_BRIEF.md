# Stage 5B brief: Streamlit dashboard

Goal: a Streamlit Cloud dashboard so the user can open the picks on a phone without the PC on. It
replaces the Flask + React screen for daily use; the local Flask app stays as a backup and must keep
working. Mirror the look and structure of NFL Edge (read-only reference, do not edit it):
the NFL Edge project folder on this PC — `streamlit_app.py`, `nfl_edge/ui/`, `.streamlit/`.

Source of truth for content: `web/src/main.jsx` (labels, wording, what each tab shows, including the
last-10 record line, Cold/Hot badges, caution labels, "Tracking only, don't bet", the FanDuel Ontario
notice) and the data functions in `nba_research/web/data.py` and routes in `nba_research/web/__init__.py`.
Reuse those functions; do not duplicate SQL or pick logic.

Build:
1. `streamlit_app.py` at the repo root plus `nba_research/ui/` (pages, formatting helpers). Pages:
   **Tonight** (date picker, games with their 3 picks, chance bar, odds, last-10 line, badges,
   cautions, "Since the last refresh" changes, per-game notes), **Parlays** (3/4/5-leg and lotto as
   tracking only; boost checker form with percent, minimum legs, maximum bet, optional game and
   FanDuel quote, which returns the boost ticket and lets the user log a real bet; logged bets list with
   remove), **Injuries**, **Players** (search + player panel), **Results** (graded record), **Status**.
2. **Status:** last 10 rows of `nba.auto_runs` (columns: started_at, finished_at, trigger, action,
   reason, status, message, credits_remaining, pick_run_id; created in parallel by someone else — if the
   table is missing, show "Automatic runs not set up yet" instead of failing), the latest pick run time,
   Odds API credits left (latest `nba.api_calls.requests_remaining` for odds_api), and a **Refresh now**
   button that runs `select nba.dispatch(true)` (if that function does not exist, show that setup is not
   finished). Debounce it: refuse if a forced dispatch was requested in the last 10 minutes (store the
   time in `st.session_state` and check `nba.auto_runs` for a running row).
3. **Login:** passcode from Streamlit secret `APP_PASSCODE` (falls back to env var). Compare with
   `hmac.compare_digest`; after 5 wrong tries in a session, wait 60 seconds. No passcode configured →
   refuse to show data and say the passcode is not set (never leave it open).
4. `DATABASE_URL` from `st.secrets` first, then the environment. One cached connection factory; every
   read in a repeatable-read transaction like the Flask app; writes (bets) commit explicitly.
   Never show the URL, keys or exception text containing them; show a friendly error instead.
5. Phone-first: centered layout, max width ~920px, 44px tap targets, the same dark colours as the React
   CSS (`web/src/styles.css`). All times Eastern.
6. `.streamlit/config.toml` (dark theme matching the CSS) and `.streamlit/secrets.toml.example` (names
   only: DATABASE_URL, APP_PASSCODE). Add `streamlit` to `requirements.txt` (keep everything already
   there, Streamlit Cloud installs from this file).
7. Tests in `tests/test_ui.py` using `streamlit.testing.v1.AppTest` against the local test database
   (seed data the way `tests/test_web.py` does): login required, wrong passcode, Tonight renders picks
   with the last-10 line and badge, Status without `nba.auto_runs`, Refresh now without `nba.dispatch`.
   Full suite:
   `TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55433/postgres .venv/Scripts/python -m pytest -q --basetemp data/pytest-tmp-ui`
   (install streamlit into `.venv` first).

Do not touch: `nba_research/auto.py`, `nba_research/cli.py`, `.github/`, `supabase/`, `scripts/`,
`requirements-jobs.txt`, `nba_research/web/__init__.py`, `nba_research/picks/`, README, docs. If you
need a small change in `nba_research/web/data.py`, keep the Flask tests passing. Do not run anything
against Supabase or paid APIs, do not print secrets. LF line endings. Finish with a short summary.
