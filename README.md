## Start NBA Picks on Windows

After setup, double-click **Start NBA Picks.cmd**. Leave the window open.
If the browser opens too early, reload http://127.0.0.1:8200/.
Use Tonight to refresh prices and Results to update scores. Refresh spends data credits.
Only log bets you already placed. The app never places a bet. Close the window to stop.

One-time setup requires the configured private database, feed credentials and installed dependencies.
Check the database destination before applying the new migration with
`.venv\Scripts\python.exe -m nba_research.cli migrate` from this folder.
Phone access from anywhere uses Tailscale (private, encrypted, nothing public):
install Tailscale on this PC and the phone with the same account, set APP_PASSCODE (at least eight characters),
then run **Set Up Phone Access.cmd** once. It links https://<pc>.<tailnet>.ts.net to the app on 127.0.0.1:8200.
The PC must be on with Start NBA Picks running; the app keeps the PC awake while it runs.
`serve --lan` still exists for a trusted home network only (plain HTTP).

# NBA pregame research

A private research and decision-support tool. It **never places bets** and makes no promise of profitable predictions.

## Stage 1 data collection

The collector is a service that records timestamped history BallDontLie doesn't keep: injuries, FanDuel props, game odds and schedule changes. The data audit is in [audit/COVERAGE.md](audit/COVERAGE.md).

Each run:
1. Takes a Postgres advisory lock, so a cron run and a manual run can't overlap.
2. Logs every HTTP call (`nba.api_calls`) and archives each distinct raw response gzipped, deduplicated by SHA-256 (`nba.raw_responses`).
3. Updates the schedule and game state, then injuries, game odds (all vendors) and player props (FanDuel by default, for games tipping within 30 hours). Each is written as a **change log**: rows open, stay open while unchanged, and close as `changed`, `removed` or `game_started`.
4. Writes validation issues (`nba.validation_issues`) with a severity.

A step that fails is recorded and **never** reads as "removed". The other steps still run.

**What did we know at time T?**
```sql
select * from nba.prop_odds_log
where game_id = :g and first_seen_at <= :T and (closed_at is null or closed_at > :T);
```

### Limitations at this stage
- FanDuel odds are the **US** feed, tagged `jurisdiction = 'US-proxy'`. They are not verified Ontario prices.
- No pregame confirmed lineups, injury timestamps or minutes restrictions are available from BDL. See the audit.
- Change timing is only as precise as the collection interval: every 15 minutes on the evening cron, plus manual runs.
- No projections or dashboard yet. Those come in the next stage.

## Running Stage 1

After setup, install the updated requirements and run the migration once.
Use the following commands from this folder in Windows PowerShell.

```
.venv\Scripts\python -m pip install -r requirements.txt pytest
.venv\Scripts\python -m nba_research.cli migrate
.venv\Scripts\python -m nba_research.cli collect
.venv\Scripts\python -m nba_research.cli health
.venv\Scripts\python -m nba_research.cli injuries
```

The normal collection now includes the official NBA report. A missing PDF
(403) makes the collector check earlier slots for up to three hours.
Health shows missing settings, time since successful calls, roster and
report ages, unresolved names and the latest run's issues. A missing submission from the player's own team blocks eligibility.
The injury command refreshes both injury sources and their reference data.

### Optional paid odds

Only run `odds` or `collect --odds` when you want to spend Odds API credits.
Set ODDS_API_KEY privately in the environment. Leave it out of commands and files.
ODDS_API_RESERVE keeps 500 credits in reserve and ODDS_API_MAX_PER_RUN limits
each pass to 300 by default. Each game needs room for 15 credits before it starts.
ODDS_API_BOOKMAKERS accepts up to ten comma-separated keys. The default is
`fanduel,draftkings,betmgm,williamhill_us,fanatics,espnbet,betrivers,bovada`.
FanDuel is still a US proxy. Other books use US prices.

### History

```
.venv\Scripts\python -m nba_research.cli backfill --seasons 2023 2024 2025 2026
.venv\Scripts\python -m nba_research.cli stats-update
.venv\Scripts\python -m nba_research.cli backfill-injuries --from 2025-03-10 --to 2025-03-12 --times 17:00 19:00
```

Use the season's starting year. The loader scans October through June up to today.
Repeat the command after interruption. Finished past dates are skipped.
Stats-update revisits the previous three Eastern calendar days for corrections.
Report times are Eastern. Use whole hours for older reports. Their printed :30 publication times are correct. Missing or unreadable reports leave the date open for retry.
Days without games need no report. A missing team produces a warning.
Load stats first. Historical matching uses team box scores within 45 days
on either side of publication for identity only, then unique exact names.
Run `rematch-injuries` after loading more stats to update stored backfills offline.

For a reviewed spelling use `alias "nba" "Last, First" 123` with the actual
player ID. Use `odds_api` for odds names. Aliases still require roster membership.
Unresolved G League listings and missing opponent submissions are cautions.
Other unresolved listings on the player's team block eligibility.

For a live decision use `nba.latest_report(T)`. It requires the report to have
been collected by T and excludes backfills. For historical research use
`nba.latest_report(T, true)` to include backfills at their printed publication time.
Check completeness and team submission for the game's date. Roster checks
only go back to when collection started.

## Setup

### 1. BallDontLie API key — done
Saved as the Windows user variable `BALLDONTLIE_API_KEY`.

### 2. Supabase database connection
The app writes to the database through a **connection string**: one line holding the address, user name and password.

**a. Set a simple database password.** The password must contain only letters and numbers. Symbols such as `@ # % / : ?` break the connection string.
1. Go to https://supabase.com/dashboard and open the project.
2. In the left sidebar, click the gear icon (**Project Settings**), then **Database**.
3. Under **Database password**, click **Reset database password**. Type a long password of 20 or more characters using only letters and numbers, and save it. Store it in a password manager, because Supabase won't show it again.

**b. Copy the connection string.**
1. Go back to the project home and click **Connect** at the top of the page.
2. On the **Connection String** tab, set **Type** to `URI` and **Method** to **Session pooler**. Don't choose "Direct connection" or "Transaction pooler".
3. Copy the string. It looks like
   `postgresql://postgres.<project-ref>:[YOUR-PASSWORD]@aws-1-<region>.pooler.supabase.com:5432/postgres`
   Check that it ends in **`:5432/postgres`**.
4. Paste it into Notepad and replace `[YOUR-PASSWORD]`, including the square brackets, with your password.

**c. Save it on this PC.** Open **Command Prompt** (Start → type `cmd`) and run:
```
setx DATABASE_URL "postgresql://postgres.<project-ref>:YourPassword@aws-1-<region>.pooler.supabase.com:5432/postgres"
```
Use your own pasted string, not this example. You should see `SUCCESS: Specified value was saved.` Close Notepad without saving.

**d. Fully quit the Claude app** (right-click its tray icon → Quit) and reopen it.

Why the Session pooler: the direct connection is IPv6-only, which GitHub Actions can't reach, and the Transaction pooler breaks the lock that stops two runs overlapping.

### 3. Install
Already done on this PC. To set up again elsewhere:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt pytest
   ```
4. **Migrate:** `.venv\Scripts\python -m nba_research.cli migrate`
5. **Collect once by hand:** `.venv\Scripts\python -m nba_research.cli collect`
6. **Schedule:** push this folder to a **private** GitHub repo, then add repository secrets `BALLDONTLIE_API_KEY` and `DATABASE_URL` (Settings → Secrets and variables → Actions).

## Tests
```
.venv\Scripts\python -m pytest -q
```
The tests cover parsing, validation (impossible prices, duplicate records, conflicting injuries, postponed games, integer lines), change-log diffing (late scratch, partial outage, duplicate response) and client retry and pagination. `audit/dry_run.py` runs the fetch and validation path against the live API without a database.

The database test needs TEST_DATABASE_URL pointing to localhost or 127.0.0.1 with permission to create databases. It creates and drops its own test database. Without that setting it skips.
