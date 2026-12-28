alter table nba.api_calls add column provider text not null default 'bdl',
 add column requests_remaining int, add column requests_used int, add column requests_last int;
alter table nba.prop_odds_log drop constraint prop_odds_log_market_type_check,
 add check (market_type in ('milestone','over_under','alternate'));
alter table nba.game_state_log add column overtime_periods int generated always as
 (case when period is not null then greatest(period-4,0) end) stored;

create table nba.roster_checks (observed_at timestamptz primary key);
create table nba.injury_reports (
 id bigint generated always as identity primary key,
 report_at timestamptz not null,
 report_et timestamp generated always as (report_at at time zone 'America/New_York') stored,
 fetched_at timestamptz not null, url text not null, sha256 text not null,
 backfilled boolean not null, complete boolean not null,
 unique(report_at,sha256,backfilled)
);
create function nba.latest_report(t timestamptz, historical boolean default false)
returns setof nba.injury_reports language sql stable as $$
 select * from nba.injury_reports
 where report_at <= t and (case when backfilled then historical else fetched_at <= t end)
 order by report_at desc, id desc limit 1
$$;
create table nba.report_teams (
 report_id bigint references nba.injury_reports, game_date date, team_name text,
 team_id bigint, matchup text not null, game_time text not null, submitted boolean not null,
 primary key(report_id,game_date,team_name)
);
create table nba.report_entries (
 report_id bigint, game_date date, team_name text, player_name text not null,
 player_id bigint, status text not null, reason text,
 foreign key(report_id,game_date,team_name) references nba.report_teams
);
create index on nba.report_entries(report_id,game_date,team_name);

create table nba.box_stats (
 game_id bigint references nba.games, player_id bigint, team_id bigint not null,
 minutes numeric not null, dnp boolean generated always as (minutes=0) stored,
 stats jsonb not null, primary key(game_id,player_id)
);
create table nba.advanced_stats (
 game_id bigint references nba.games, player_id bigint, team_id bigint not null,
 minutes numeric, stats jsonb not null, primary key(game_id,player_id)
);
create table nba.lineups (
 game_id bigint references nba.games, player_id bigint, team_id bigint not null,
 starter boolean not null, primary key(game_id,player_id)
);
create table nba.backfill_done (job text, day date, primary key(job,day));
