from collections import Counter, defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .. import eligibility
from . import rules

ET = ZoneInfo("America/New_York")
C = rules.CONFIG
OPEN = " first_seen_at<=%(t)s and (closed_at is null or closed_at>%(t)s)"


def prices(cur,gid,t, stamps=None):
    # The collector stamps newly opened rows with the event call's fetched_at.
    rows = cur.execute("""with events as materialized (
        select distinct a.endpoint from nba.api_calls a join nba.prop_odds_log p
          on p.first_seen_run_id=a.run_id and p.first_seen_at=a.fetched_at
        where p.game_id=%(g)s and p.source='odds_api' and a.provider='odds_api'
          and a.fetched_at<=%(t)s and a.endpoint like '%%/events/%%/odds'
          and a.http_status=200 and a.error is null
    ), calls as materialized (
        select fetched_at,params from nba.api_calls join events using(endpoint)
        where provider='odds_api' and http_status=200 and error is null
          and fetched_at between %(since)s and %(t)s
    )
    select player_id,prop_type,line,market_type,vendor,over_odds,under_odds,
        (select max(fetched_at) from calls where fetched_at>=first_seen_at and
            vendor=any(string_to_array(coalesce((select elem->>1
                from jsonb_array_elements(case when jsonb_typeof(params)='array'
                    then params else '[]'::jsonb end) elem where elem->>0='bookmakers'),vendor),',')))
    from nba.prop_odds_log where game_id=%(g)s and source='odds_api'
        and market_type in ('alternate','over_under') and """+OPEN,
        dict(g=gid,t=t,since=t-timedelta(minutes=C["freshness"])))
    groups = defaultdict(dict)
    stale = 0
    for pid,market,line,kind,vendor,over,under,fresh in rows:
        if fresh:
            if stamps is not None:
                stamps[pid,market,float(line),kind,vendor] = fresh
            groups[pid,market,float(line),kind][vendor] = (over,under)
        elif vendor=="fanduel":
            stale += 1
    return groups,stale


def roster(cur,game,season,day,t):
    params = dict(t=t,teams=[game["home"],game["away"]],season=season,
                  day=min(day,t.astimezone(ET).date()),n=C["games"],
                  window=max(C["games"],C["swing"]))
    rows = cur.execute("""select player_id,team_id,concat_ws(' ',first_name,last_name),
        count(minutes) filter (where rn<=%(n)s),avg(minutes) filter (where rn<=%(n)s),avg(pts) filter (where rn<=%(n)s),
        coalesce(jsonb_agg(b.stats||jsonb_build_object('minutes',b.minutes) order by b.game_date desc,b.game_id desc)
          filter (where b.stats is not null),'[]')
        from nba.player_team_log r left join nba.players using(player_id)
        left join lateral (
          select game_id,game_date,minutes,stats,(stats->>'pts')::numeric pts,
            row_number() over (order by game_date desc,game_id desc) rn from (
            select game_id,player_id,minutes,stats from nba.box_stats where observed_at<=%(t)s
            union all
            select game_id,player_id,minutes,stats from nba.box_history
            where observed_at<=%(t)s and closed_at>%(t)s
          ) history join nba.games using(game_id)
          where player_id=r.player_id and minutes>0 and game_date<%(day)s
            and season between %(season)s-1 and %(season)s
          order by game_date desc,game_id desc limit %(window)s
        ) b on true where team_id=any(%(teams)s) and """+OPEN+"""
        group by player_id,team_id,first_name,last_name""",params).fetchall()
    players = {}
    shared = eligibility.context(cur,game["game"],t)
    for pid,team,name,n,minutes,points,recent in rows:
        gate = eligibility.load(cur,pid,game["game"],t,shared=shared)
        players[pid] = dict(gate,name=name,team=team,played=n,minutes=float(minutes or 0),
                            points=float(points or 0),recent=recent)
    return players


def snapshot(cur,day,t,notes=None):
    notes = {} if notes is None else notes
    games = cur.execute("""select game_id,season,home_team_id,visitor_team_id,
        v.full_name||' at '||h.full_name,scheduled_tip_utc,
        (select percentile_cont(0.5) within group(order by coalesce(spread_home_line,-spread_away_line))
         from nba.game_odds_log o where o.game_id=g.game_id and """+OPEN+""")
        from nba.games g join nba.game_state_log using(game_id)
        left join nba.teams h on h.team_id=home_team_id
        left join nba.teams v on v.team_id=visitor_team_id
        where game_date=%(day)s and """+OPEN+" order by game_id",dict(day=day,t=t)).fetchall()
    counts, reasons, picks, pool = Counter(), {}, [], []
    if not games:
        counts["no_games"] += 1
    for gid,season,home,away,matchup,tip,spread in games:
        stamps = {}
        groups,stale = prices(cur,gid,t,stamps)
        if stale:
            counts["stale_price"] += stale
        if not any("fanduel" in b for b in groups.values()):
            counts["no_fresh_fanduel"] += 1
            notes[gid] = "No recent FanDuel prices."
            continue
        game = dict(game=gid,home=home,away=away,matchup=matchup or f"{away} at {home}",
                    tip=tip.astimezone(ET).isoformat() if tip else None)
        players = roster(cur,game,season,day,t)
        for pid,*_ in groups:
            if pid not in players:
                players[pid] = dict(eligible=False,reasons=["wrong_team"],played=0,minutes=0,team=None)
        chosen,all_rows,rejections,failed = rules.select(game,players,spread,groups)
        for p in all_rows:
            kind = "alternate" if p["method"]=="alternate" else "over_under"
            p["confirmed"] = min(stamps[p["player_id"],p["market"],p["line"],kind,v]
                                 for v in p["books"]).isoformat()
        if not chosen:
            notes[gid] = "No bet had at least a 60% chance at a price FanDuel had within 12% of fair."
        counts.update(rejections)
        reasons.update(failed)
        picks.extend(chosen)
        pool.extend(all_rows)
    if not counts and not picks:
        counts["no_supported_sides"] += 1
    return picks,pool,counts,reasons


def changes(cur,day,t,picks,reasons):
    old = {rules.key(p):p for p, in cur.execute("""select detail from nba.picks
        where displayed and run_id=(select id from nba.pick_runs where slate_date=%s
        and not replay and as_of<=%s order by id desc limit 1) order by id""",(day,t))}
    new = {rules.key(p):p for p in picks}
    result = []
    for k,p in old.items():
        if k not in new:
            result.append(dict(change="dropped",pick=p,reasons=reasons.get(k,["price_unavailable_or_stale"])))
        elif new[k]["odds"]!=p["odds"]:
            result.append(dict(change="price_moved",pick=new[k],previous=p["odds"]))
    for k,p in new.items():
        if k not in old:
            result.append(dict(change="added",pick=p))
    return result


def spent(cur,day):
    return cur.execute("""select coalesce(sum(stake),0) from nba.bets join nba.pick_runs r
        on run_id=r.id where slate_date=%s and removed_at is null""",(day,)).fetchone()[0]


def budget(cur,day,options):
    left = max(0,C["cap"]-spent(cur,day))
    for ticket in options:
        stake = min(float(left),ticket["stake"]) if ticket["status"]=="good" else 0
        ticket.update(stake=stake,payout=stake*ticket["decimal"],mode="real")


def run(cur,day,t,replay,terms=None):
    notes = {}
    picks,pool,counts,reasons = snapshot(cur,day,t,notes)
    diff = changes(cur,day,t,picks,reasons)
    options = rules.boosts(pool,**terms) if terms else []
    budget(cur,day,options)
    tickets = rules.slate(picks,options)
    rid = cur.execute("""insert into nba.pick_runs(slate_date,as_of,config,version,replay,counts,changes,alternatives)
        values(%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
        (day,t,Jsonb(C),C["version"],replay,Jsonb(counts),Jsonb(diff),Jsonb(options[1:]))).fetchone()[0]
    cur.execute("update nba.pick_runs set pool=%s,notes=%s where id=%s",(Jsonb(pool),Jsonb(notes),rid))
    ids = {}
    for p in picks+(options[0]["legs"] if options else []):
        k = rules.key(p)
        if k not in ids:
            ids[k] = cur.execute("""insert into nba.picks(run_id,displayed,detail)
                values(%s,%s,%s) returning id""",(rid,p in picks,Jsonb(p))).fetchone()[0]
    for ticket in tickets:
        ticket.setdefault("mode","paper")
        tid = cur.execute("""insert into nba.parlays(run_id,kind,stake,status,detail)
            values(%s,%s,%s,%s,%s) returning id""",(rid,ticket["kind"],ticket["stake"],
            ticket["status"],Jsonb(ticket))).fetchone()[0]
        cur.executemany("insert into nba.parlay_legs values(%s,%s)",
                        [(tid,ids[rules.key(p)]) for p in ticket["legs"]])
    return saved(cur,rid)


def saved(cur,rid):
    day,t,replay,counts,diff,alternatives = cur.execute("""select slate_date,as_of,replay,
        counts,changes,alternatives from nba.pick_runs where id=%s""",(rid,)).fetchone()
    picks = [p for p, in cur.execute("""select detail from nba.picks
        where run_id=%s and displayed order by id""",(rid,))]
    tickets = [t for t, in cur.execute("""select detail from nba.parlays
        where run_id=%s order by id""",(rid,))]
    return dict(run_id=rid,date=day,as_of=t.astimezone(ET),replay=replay,counts=counts,
                picks=picks,parlays=tickets,changes=diff,alternatives=alternatives)


def grade(cur,day):
    boxes = defaultdict(dict)
    for gid,pid,m,stats in cur.execute("""select game_id,player_id,minutes,stats from nba.box_stats
        join nba.game_state_log using(game_id) join nba.games using(game_id)
        where game_date=%s and closed_at is null and status_state='final'""",(day,)):
        boxes[gid][pid] = m,stats
    postponed = {gid for gid, in cur.execute("""select game_id from nba.game_state_log
        join nba.games using(game_id) where closed_at is null and (postponed or game_date<>%s)
        and game_id in (select (leg->>'game')::bigint from nba.pick_runs,
            jsonb_array_elements(pool) leg where slate_date=%s
            union select (detail->>'game')::bigint from nba.picks join nba.pick_runs r
            on run_id=r.id where slate_date=%s)""",(day,day,day))}
    def outcomes(legs):
        return ["void" if p["game"] in postponed else rules.grade(p,boxes.get(p["game"])) for p in legs]

    for bid,detail in cur.execute("""select b.id,detail from nba.bets b join nba.pick_runs r
            on r.id=b.run_id where slate_date=%s and removed_at is null""",(day,)).fetchall():
        result,net = rules.settle(detail,outcomes(detail["legs"]))
        cur.execute("update nba.bets set result=%s,net=%s where id=%s",(result,net,bid))
    current = cur.execute("""select max(id) from nba.pick_runs where slate_date=%s and not replay""",
                          (day,)).fetchone()[0]
    report = {"picks":[],"parlays":[]}
    for table in report:
        rows = cur.execute(f"""select x.id,x.detail,x.run_id from nba.{table} x
            join nba.pick_runs r on r.id=x.run_id where slate_date=%s""",(day,)).fetchall()
        for ident,item,rid in rows:
            legs = item.get("legs",[item])
            results = outcomes(legs)
            if table=="picks":
                outcome = results[0]
                net = {"win":item["decimal"]-1,"loss":-1}.get(outcome,0)
            else:
                outcome,net = rules.settle(item,results)
            if outcome is None:
                continue
            name = table[:-1]
            cur.execute(f"""insert into nba.{name}_results values(%s,%s,%s)
                on conflict({name}_id) do update set result=excluded.result,net=excluded.net""",
                (ident,outcome,net))
            if rid==current and item.get("kind")!="boost" and outcome in ("win","loss"):
                report[table].append((outcome=="win",item["chance"],net,item.get("stake",1)))
    return report
