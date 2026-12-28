create table nba.pick_runs (
 id bigint generated always as identity primary key,
 slate_date date not null, as_of timestamptz not null, created_at timestamptz default now(),
 config jsonb not null, version text not null, replay boolean not null,
 counts jsonb not null, changes jsonb not null, alternatives jsonb not null
);
create index on nba.pick_runs(slate_date,id desc) where not replay;
create table nba.picks (
 id bigint generated always as identity primary key, run_id bigint references nba.pick_runs,
 displayed boolean not null, detail jsonb not null
);
create index on nba.picks(run_id);
create table nba.parlays (
 id bigint generated always as identity primary key, run_id bigint references nba.pick_runs,
 kind text not null, stake numeric not null check(stake between 0 and 6),
 status text not null, detail jsonb not null
);
create table nba.parlay_legs (
 parlay_id bigint references nba.parlays, pick_id bigint references nba.picks,
 primary key(parlay_id,pick_id)
);
create table nba.pick_results (
 pick_id bigint primary key references nba.picks, result text not null, net numeric not null
);
create table nba.parlay_results (
 parlay_id bigint primary key references nba.parlays, result text not null, net numeric not null
);

-- Preserve overwritten confirmation times for eligibility replays.
create table nba.injury_confirmations (
 injury_id bigint, observed_at timestamptz, primary key(injury_id,observed_at)
);
create function nba.record_injury_confirmation() returns trigger language plpgsql as $$
begin
 insert into nba.injury_confirmations values(old.id,old.last_seen_at) on conflict do nothing;
 return new;
end $$;
create trigger preserve_confirmation before update of last_seen_at on nba.injury_log
 for each row execute function nba.record_injury_confirmation();
create index on nba.api_calls(fetched_at) where provider='odds_api';
create index on nba.box_stats(player_id,game_id) where minutes>0;

-- Keep historical minutes and points even if a later stats update corrects them.
alter table nba.box_stats add column observed_at timestamptz not null default now();
create table nba.box_history (
 game_id bigint, player_id bigint, minutes numeric, stats jsonb,
 observed_at timestamptz, closed_at timestamptz
);
create index on nba.box_history(player_id,closed_at);
create function nba.preserve_box() returns trigger language plpgsql as $$
begin
 if (old.minutes,old.stats) is distinct from (new.minutes,new.stats) then
   insert into nba.box_history values(old.game_id,old.player_id,old.minutes,old.stats,
                                      old.observed_at,now());
   new.observed_at := now();
 end if;
 return new;
end $$;
create trigger preserve_box before update on nba.box_stats
 for each row execute function nba.preserve_box();
