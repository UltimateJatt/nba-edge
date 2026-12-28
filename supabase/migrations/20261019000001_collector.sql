-- Stage 1/2: auditable snapshot collector.
--
-- Design rules
--   * All timestamps are timestamptz in UTC.
--   * source_* columns hold what the provider said; *_seen_at / fetched_at hold when WE observed it.
--   * Snapshot tables are change logs ("intervals"): a row is opened when a value is first observed,
--     its last_seen_* is advanced while the value is unchanged, and it is closed (closed_at) when the
--     value changes or disappears. Nothing is overwritten, so "what did we know at time T" is:
--         first_seen_at <= T AND (closed_at IS NULL OR closed_at > T)
--     plus a freshness check on last_seen_at.
--   * Canonical IDs are BallDontLie IDs (provider 'bdl'). Other providers map in via *_xref tables,
--     where unconfirmed matches stay quarantined.

create schema if not exists nba;

-- ---------------------------------------------------------------- runs, calls, raw archive
create table nba.ingestion_runs (
    id              bigint generated always as identity primary key,
    trigger         text not null check (trigger in ('cron', 'manual', 'backfill', 'test')),
    started_at      timestamptz not null default now(),
    finished_at     timestamptz,
    status          text not null default 'running'
                    check (status in ('running', 'ok', 'partial', 'failed', 'skipped')),
    code_version    text,
    config          jsonb not null default '{}'::jsonb,
    stats           jsonb not null default '{}'::jsonb,
    error           text
);

create table nba.raw_responses (
    sha256          text primary key,             -- of the raw body; dedupes identical responses
    first_fetched_at timestamptz not null,
    endpoint        text not null,
    params          jsonb not null,
    body_gzip       bytea not null
);

create table nba.api_calls (
    id              bigint generated always as identity primary key,
    run_id          bigint not null references nba.ingestion_runs(id),
    endpoint        text not null,
    params          jsonb not null,
    fetched_at      timestamptz not null,
    http_status     int,
    latency_ms      int,
    attempts        int not null default 1,
    n_records       int,
    response_sha256 text references nba.raw_responses(sha256),
    rate_limit      int,
    rate_remaining  int,
    error           text
);
create index on nba.api_calls (run_id);
create index on nba.api_calls (endpoint, fetched_at desc);

create table nba.validation_issues (
    id              bigint generated always as identity primary key,
    run_id          bigint references nba.ingestion_runs(id),
    detected_at     timestamptz not null default now(),
    severity        text not null check (severity in ('info', 'warning', 'critical')),
    code            text not null,
    entity          text,
    entity_id       text,
    detail          jsonb not null default '{}'::jsonb
);
create index on nba.validation_issues (run_id);
create index on nba.validation_issues (code, detected_at desc);

-- ---------------------------------------------------------------- reference entities
create table nba.teams (
    team_id         bigint primary key,           -- BDL id
    abbreviation    text not null,
    full_name       text not null,
    conference      text,
    division        text,
    is_current      boolean not null,
    updated_at      timestamptz not null default now()
);

create table nba.players (
    player_id       bigint primary key,           -- BDL id
    first_name      text not null,
    last_name       text not null,
    position        text,
    current_team_id bigint,                       -- as last reported; history lives in player_team_log
    is_active       boolean,
    updated_at      timestamptz not null default now()
);

-- Team changes detected by diffing snapshots (BDL has no transactions feed).
create table nba.player_team_log (
    id              bigint generated always as identity primary key,
    player_id       bigint not null,
    team_id         bigint,
    first_seen_at   timestamptz not null,
    first_seen_run_id bigint references nba.ingestion_runs(id),
    last_seen_at    timestamptz not null,
    last_seen_run_id bigint references nba.ingestion_runs(id),
    closed_at       timestamptz,
    close_reason    text check (close_reason in ('changed', 'removed', 'game_started'))
);
create unique index player_team_log_open on nba.player_team_log (player_id) where closed_at is null;

create table nba.games (
    game_id         bigint primary key,           -- BDL id
    season          int not null,
    season_type     text,
    game_date       date not null,                -- league (US/Eastern) date as given by provider
    home_team_id    bigint not null,
    visitor_team_id bigint not null,
    updated_at      timestamptz not null default now()
);

-- Tip time / status / postponement history.
create table nba.game_state_log (
    id              bigint generated always as identity primary key,
    game_id         bigint not null references nba.games(game_id),
    scheduled_tip_utc timestamptz,
    status_state    text,
    status_text     text,
    period          int,
    postponed       boolean,
    home_score      int,
    visitor_score   int,
    first_seen_at   timestamptz not null,
    first_seen_run_id bigint references nba.ingestion_runs(id),
    last_seen_at    timestamptz not null,
    last_seen_run_id bigint references nba.ingestion_runs(id),
    closed_at       timestamptz,
    close_reason    text check (close_reason in ('changed', 'removed', 'game_started'))
);
create unique index game_state_log_open on nba.game_state_log (game_id) where closed_at is null;
create index on nba.game_state_log (game_id, first_seen_at);

-- ---------------------------------------------------------------- injuries
create table nba.injury_log (
    id              bigint generated always as identity primary key,
    player_id       bigint not null,
    team_id         bigint,
    status          text not null,                -- provider value, e.g. 'Out', 'Day-To-Day'
    return_date     date,
    description     text,
    first_seen_at   timestamptz not null,
    first_seen_run_id bigint references nba.ingestion_runs(id),
    last_seen_at    timestamptz not null,
    last_seen_run_id bigint references nba.ingestion_runs(id),
    closed_at       timestamptz,
    close_reason    text check (close_reason in ('changed', 'removed', 'game_started'))
);
create unique index injury_log_open on nba.injury_log (player_id) where closed_at is null;
create index on nba.injury_log (player_id, first_seen_at);

-- ---------------------------------------------------------------- odds
-- Jurisdiction is explicit. BDL FanDuel is US data used as an Ontario proxy (user decision 2026-10-19).
create table nba.game_odds_log (
    id              bigint generated always as identity primary key,
    game_id         bigint not null,
    vendor          text not null,
    jurisdiction    text not null default 'US-proxy',
    source          text not null default 'bdl',
    spread_home_line numeric, spread_home_odds int,
    spread_away_line numeric, spread_away_odds int,
    ml_home_odds    int,      ml_away_odds int,
    total_line      numeric,  total_over_odds int, total_under_odds int,
    source_updated_at timestamptz,             -- provider updated_at when this value was first seen
    source_last_updated_at timestamptz,        -- provider updated_at on the latest poll (BDL poll freshness)
    first_seen_at   timestamptz not null,
    first_seen_run_id bigint references nba.ingestion_runs(id),
    last_seen_at    timestamptz not null,
    last_seen_run_id bigint references nba.ingestion_runs(id),
    closed_at       timestamptz,
    close_reason    text check (close_reason in ('changed', 'removed', 'game_started'))
);
create unique index game_odds_log_open on nba.game_odds_log (game_id, vendor, jurisdiction, source)
    where closed_at is null;
create index on nba.game_odds_log (game_id, first_seen_at);

-- One row per (game, player, vendor, prop_type, market_type, line). Lines are part of the key:
-- FanDuel may offer several lines (milestones), and a line move is a different market.
create table nba.prop_odds_log (
    id              bigint generated always as identity primary key,
    game_id         bigint not null,
    player_id       bigint not null,
    vendor          text not null,
    jurisdiction    text not null default 'US-proxy',
    source          text not null default 'bdl',
    prop_type       text not null,
    market_type     text not null check (market_type in ('over_under', 'milestone')),
    line            numeric not null,
    over_odds       int,
    under_odds      int,
    milestone_odds  int,
    source_updated_at timestamptz,             -- provider updated_at when this value was first seen
    source_last_updated_at timestamptz,        -- provider updated_at on the latest poll (BDL poll freshness)
    first_seen_at   timestamptz not null,
    first_seen_run_id bigint references nba.ingestion_runs(id),
    last_seen_at    timestamptz not null,
    last_seen_run_id bigint references nba.ingestion_runs(id),
    closed_at       timestamptz,
    close_reason    text check (close_reason in ('changed', 'removed', 'game_started'))
);
create unique index prop_odds_log_open
    on nba.prop_odds_log (game_id, player_id, vendor, jurisdiction, source, prop_type, market_type, line)
    where closed_at is null;
create index on nba.prop_odds_log (game_id, first_seen_at);
create index on nba.prop_odds_log (player_id, prop_type, first_seen_at);

-- Manually entered prices (e.g. the actual FanDuel Ontario number). Never overwritten.
create table nba.manual_prices (
    id              bigint generated always as identity primary key,
    entered_at      timestamptz not null default now(),
    entered_by      text not null,
    observed_at     timestamptz not null,         -- when the user saw the price in the app
    jurisdiction    text not null default 'CA-ON',
    game_id         bigint not null,
    player_id       bigint,                       -- null for game markets
    market          text not null,                -- e.g. 'points', 'moneyline', 'spread', 'total'
    side            text not null,                -- over/under/home/away
    line            numeric,
    american_odds   int not null,
    note            text
);

-- ---------------------------------------------------------------- cross-provider mapping
create table nba.player_xref (
    provider        text not null,
    external_id     text not null,
    external_name   text,
    player_id       bigint,                       -- canonical BDL id; null while unresolved
    status          text not null check (status in ('confirmed', 'quarantined', 'rejected')),
    candidates      jsonb,
    decided_by      text,
    decided_at      timestamptz,
    primary key (provider, external_id)
);

-- ---------------------------------------------------------------- as-of helper views
create view nba.current_injuries as
    select * from nba.injury_log where closed_at is null;

create view nba.current_prop_odds as
    select * from nba.prop_odds_log where closed_at is null;

create view nba.current_game_odds as
    select * from nba.game_odds_log where closed_at is null;

-- ---------------------------------------------------------------- access control
-- Supabase exposes the "public" schema over its REST API; "nba" is not exposed by default.
-- Lock it down anyway: only the service connection (postgres role via DATABASE_URL) may touch it.
revoke all on schema nba from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on schema nba from anon, authenticated';
    end if;
end $$;
