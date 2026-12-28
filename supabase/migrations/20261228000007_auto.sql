create table nba.auto_runs (
 id bigserial primary key, started_at timestamptz not null default now(),
 finished_at timestamptz, trigger text, action text, reason text,
 status text check(status in ('running','ok','partial','failed','skipped')),
 message text, credits_remaining int, pick_run_id bigint
);

-- Failed price requests may still consume credits. Count them toward the slate cap.
create view nba.refresh_history as
select slate_date,as_of,false as failed from nba.pick_runs where not replay
union all
select (started_at at time zone 'America/New_York')::date,started_at,true
from nba.auto_runs where action like '%pick%' and pick_run_id is null and status='failed';

create view nba.pending_slates as
select distinct slate_date from nba.pick_runs r where
 exists(select from nba.picks p left join nba.pick_results x on x.pick_id=p.id
        where p.run_id=r.id and x.pick_id is null)
 or exists(select from nba.parlays p left join nba.parlay_results x on x.parlay_id=p.id
        where p.run_id=r.id and x.parlay_id is null)
 or exists(select from nba.bets b where b.run_id=r.id and removed_at is null and result is null);

create function nba.dispatch_due(at timestamptz default now()) returns boolean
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
 and (last_pick is null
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

create function nba.dispatch(force boolean default false) returns bigint
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare token text;
begin
 if not (coalesce(force,false) or nba.dispatch_due()) then return null; end if;
 select decrypted_secret into token from vault.decrypted_secrets where name='nba_gh_dispatch' limit 1;
 if token is null then return null; end if;
 return net.http_post(
   url := 'https://api.github.com/repos/UltimateJatt/nba-edge/actions/workflows/nba.yml/dispatches',
   body := jsonb_build_object('ref','main','inputs',case when force then
     '{"task":"auto","force":"true"}'::jsonb else '{"task":"auto"}'::jsonb end),
   headers := jsonb_build_object('Authorization','Bearer '||token,'Accept','application/vnd.github+json',
    'X-GitHub-Api-Version','2022-11-28','User-Agent','nba-edge-scheduler','Content-Type','application/json'),
   timeout_milliseconds := 10000);
end $$;

do $$
declare role_name text;
begin
 foreach role_name in array array['public','anon','authenticated'] loop
  if role_name='public' or exists(select from pg_roles where rolname=role_name) then
   execute format('revoke all on nba.auto_runs,nba.pending_slates,nba.refresh_history from %s',role_name);
   execute format('revoke all on function nba.dispatch(boolean),nba.dispatch_due(timestamptz) from %s',role_name);
  end if;
 end loop;
 if exists(select from pg_extension where extname='pg_cron') then
  perform cron.unschedule(jobid) from cron.job where jobname='nba-dispatch';
  perform cron.schedule('nba-dispatch', '5,20,35,50 * * * *', 'select nba.dispatch()');
 end if;
end $$;
