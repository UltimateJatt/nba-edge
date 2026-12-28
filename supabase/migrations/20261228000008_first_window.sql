-- An afternoon or forced refresh no longer replaces the refresh before the first tip.
create or replace function nba.dispatch_due(at timestamptz default now()) returns boolean
language sql stable as $$
with local_time as (select at at time zone 'America/New_York' as t),
slots as (select t::date d,
 (t::date + case when t::time >= time '16:00' then time '16:00' else time '12:00' end)
 at time zone 'America/New_York' as free,
 (t::date + time '09:00') at time zone 'America/New_York' as morning from local_time),
history as (
 select max(started_at) filter(where action like '%grade%') graded,
 max(started_at) filter(where action like '%collect%' or action like '%pick%') collected
 from nba.auto_runs where status in ('ok','partial') and started_at<=at
), games as (
 select game_date, scheduled_tip_utc tip,status_state from nba.games join nba.game_state_log using(game_id)
 where closed_at is null and not coalesce(postponed,false) and scheduled_tip_utc is not null
), picks as (
 select count(*) n,max(as_of) filter(where not failed) last_pick from nba.refresh_history,slots
 where slate_date=d and as_of<=at
)
select (at>=free and greatest(collected,last_pick, '-infinity'::timestamptz)<free)
 or (n<4 and not exists(select from nba.auto_runs where reason like 'Credit reserve%'
      and started_at between (d::timestamp at time zone 'America/New_York') and at)
 and exists(select from games where game_date=d and status_state='scheduled'
 and tip between at+interval '20 minutes' and at+interval '75 minutes'
 and ((tip<(select min(tip) from games where game_date=d)+interval '90 minutes'
 and (last_pick is null or last_pick<(select min(tip) from games where game_date=d)-interval '75 minutes'))
 or (tip>=(select min(tip) from games where game_date=d)+interval '90 minutes'
 and (last_pick is null or last_pick<=at-interval '60 minutes')))))
 or exists(select from nba.pending_slates left join
 (select game_date,max(tip)+interval '3 hours' ready from games group by game_date) g
 on game_date=slate_date
 where (ready<=at and (graded is null or graded<ready))
 or (slate_date<d and morning<=at and (graded is null or graded<morning)
     and (ready is null or ready<=at)))
from slots,history,picks
$$;
