from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import mean

from psycopg.types.json import Jsonb
from werkzeug.exceptions import BadRequest, Conflict, NotFound

from ..picks import store, rules


def check(ok):
    if not ok:
        raise BadRequest("Check the fields and try again.")


def integer(x, low=0, high=2**53-1):
    check(type(x) is int and low <= x <= high)
    return x


def schedule(cur, day, now):
    rows = cur.execute("""select game_id,visitor_team_id,home_team_id,v.full_name,h.full_name,
        scheduled_tip_utc,status_state,postponed from nba.games
        left join nba.game_state_log using(game_id)
        left join nba.teams v on v.team_id=visitor_team_id
        left join nba.teams h on h.team_id=home_team_id
        where game_date=%s and closed_at is null order by scheduled_tip_utc,game_id""",(day,))
    return [dict(game=i, teams=[a,b], matchup=f"{v or a} at {h or b}",
                 tip=t.isoformat() if t else None, postponed=bool(pp),
                 started=bool((t and t<=now) or state in ("in progress","final")),
                 available=bool(t and t>now and state=="scheduled" and not pp))
            for i,a,b,v,h,t,state,pp in rows]


def latest(cur,day,now):
    return cur.execute("""select id,pool,notes,as_of from nba.pick_runs where slate_date=%s
        and not replay and as_of<=%s order by as_of desc,id desc limit 1""",(day,now)).fetchone()


def confirmed(p,t):
    return datetime.fromisoformat(p["confirmed"]) if p.get("confirmed") else t


def slate(cur,day,now):
    games = schedule(cur,day,now)
    row = latest(cur,day,now)
    data = dict(picks=[],changes=[],counts={},parlays=[],age=None,run_id=None)
    notes = {}
    if row:
        rid,pool,notes,t = row
        data.update(store.saved(cur,rid))
        data["as_of"] = t.isoformat()
        data["parlays"] = [dict(x,mode="paper") for x in data["parlays"] if x["kind"]!="boost"]
        data.pop("alternatives")
        active = {g["game"] for g in games if g["available"]}
        stamps = [confirmed(p,t) for p in pool if p["game"] in active]
        if pool:
            data["age"] = (now-min(stamps or [confirmed(p,t) for p in pool])).total_seconds()/60
    for g in games:
        g["reason"] = ("Postponed" if g["postponed"] else "Game started" if g["started"]
                       else notes.get(str(g["game"]),"No qualifying picks saved. Refresh for prices."))
    return dict(data,games=games,date=str(day),today=str(now.date()),
                credits=15*sum(g["available"] for g in games),spent=float(store.spent(cur,day)))


def calculate(cur,now,body,log):
    args = body.copy()
    rid = integer(args.pop("run_id"),1) if "run_id" in args else None
    stake = args.pop("stake",None) if log else None
    check({"percent","min_legs","max_bet"} <= args.keys() <=
          {"percent","min_legs","max_bet","min_odds","min_leg_odds","game","quote"})
    integer(args["min_legs"],3,6)
    for x in [args["percent"],args["max_bet"]] + ([stake] if log else []):
        check(type(x) in (int,float) and 0<x<=1000000 and Decimal(str(x)).as_tuple().exponent>=-2)
    for k in ("min_odds","min_leg_odds","quote"):
        if k in args:
            check(abs(integer(args[k],-1000000,1000000))>=100)
    if "game" in args:
        integer(args["game"])
    check("quote" not in args or "game" in args)
    if log:
        check(rid and "quote" in args)
        row = cur.execute("""select slate_date,pool from nba.pick_runs
            where id=%s and not replay and as_of<=%s""",(rid,now)).fetchone()
        check(row)
        day,pool = row
        cur.execute("select pg_advisory_xact_lock(41002)")
    else:
        day = now.date()
        row = latest(cur,day,now)
        if not row or rid and rid!=row[0]:
            raise Conflict("Refresh first and check the legs again.")
        rid,pool,_,t = row
        active = {g["game"] for g in schedule(cur,day,now) if g["available"]}
        if "game" in args and args["game"] not in active:
            raise Conflict("Game started or unavailable. Refresh first.")
        pool = [p for p in pool if p["game"] in active]
        if now-t>timedelta(minutes=20) or any(now-confirmed(p,t)>timedelta(minutes=20)
                for p in pool if args.get("game",p["game"])==p["game"]):
            raise Conflict("Prices are over 20 minutes old. Refresh first.")
    minimum = args.pop("min_odds",None) if "quote" in args else None
    options = rules.boosts(pool,**args)
    if minimum is not None:
        for ticket in options:
            ticket["min_odds"] = minimum
            if ticket["base"]<rules.decimal(minimum):
                ticket.update(status="skip",reason="Below the minimum odds.")
            if rules.decimal(ticket["lowest"])<rules.decimal(minimum):
                ticket["lowest"] = minimum
    store.budget(cur,day,options)
    if not log:
        for ticket in options:
            if ticket["status"]=="good" and not ticket["stake"]:
                ticket.update(status="skip",reason="No money left in tonight's $20 limit.")
        return dict(run_id=rid,options=options)
    check(len(options)==1)
    ticket = dict(options[0],stake=stake,payout=stake*options[0]["decimal"])
    bid = cur.execute("""insert into nba.bets(run_id,placed_at,stake,odds,detail)
        values(%s,%s,%s,%s,%s) returning id""",(rid,now,stake,args["quote"],Jsonb(ticket))).fetchone()[0]
    return dict(id=bid,warning="Recorded. Tonight's real bets exceed $20." if store.spent(cur,day)>20 else "")


def summary(rows):
    settled = [(r,s,n) for r,s,n in rows if r]
    wins = sum(r=="win" for r,s,n in settled)
    losses = sum(r=="loss" for r,s,n in settled)
    stake = sum(s for r,s,n in settled)
    profit = sum(s*n for r,s,n in settled)
    return dict(n=wins+losses,wins=wins,losses=losses,staked=float(stake),
                returned=float(stake+profit),profit=float(profit),
                pending=float(sum(s for r,s,n in rows if not r)),few=wins+losses<50)


def results(cur):
    bets = []
    real = []
    for i,day,s,o,r,n,d in cur.execute("""select b.id,slate_date,stake,odds,result,net,detail
            from nba.bets b join nba.pick_runs on run_id=pick_runs.id
            where removed_at is null order by b.id desc"""):
        bets.append(dict(id=i,date=str(day),stake=float(s),odds=o,result=r,detail=d))
        real.append((r,s,n))
    # Select the run before looking for picks, so a dropped pick stays dropped.
    cutoffs = {}
    def current(day,legs,rid):
        tip = min(datetime.fromisoformat(p["tip"]) for p in legs)
        if (day,tip) not in cutoffs:
            cutoffs[day,tip] = cur.execute("""select id from nba.pick_runs where slate_date=%s
                and not replay and as_of<%s order by as_of desc,id desc limit 1""",(day,tip)).fetchone()
        return cutoffs[day,tip]==(rid,)
    picks = []
    settled = []
    for rid,day,p,r in cur.execute("""select run_id,slate_date,detail,result from nba.picks p
            join nba.pick_runs a on a.id=run_id join nba.pick_results b on b.pick_id=p.id
            where displayed and not replay and result in ('win','loss')""").fetchall():
        if current(day,[p],rid):
            picks.append((r=="win",p["chance"]))
            settled.append((rid,day,p,r=="win"))
    paper = defaultdict(list)
    counted = set()
    for rid,day,d,r,n,s,k in cur.execute("""select run_id,slate_date,detail,result,net,stake,kind
            from nba.parlays p join nba.pick_runs a on a.id=run_id
            left join nba.parlay_results b on b.parlay_id=p.id
            where mode='paper' and not replay order by as_of,a.id""").fetchall():
        if (day,k) not in counted and current(day,d["legs"],rid):
            counted.add((day,k))
            paper[k].append((r,s,n))
    return dict(real=summary(real),bets=bets,paper={k:summary(v) for k,v in paper.items()},
                picks=dict(n=len(picks),few=len(picks)<100,
                    hit=mean(x for x,y in picks) if picks else None,
                    chance=mean(y for x,y in picks) if picks else None),
                **dict(zip(("groups","labelled"),breakdown(cur,settled))))


NAMES = {"points":"Points","rebounds":"Rebounds","assists":"Assists",
         "points_rebounds_assists":"Points + rebounds + assists","points_rebounds":"Points + rebounds",
         "points_assists":"Points + assists","rebounds_assists":"Rebounds + assists"}
BANDS = [(-150,"-149 or longer"),(-200,"-150 to -199"),
         (-250,"-200 to -249"),(-300,"-250 to -299"),(None,"-300 or shorter")]
TRENDS = ["9-10 of 10 (hot)","7-8 of 10","5-6 of 10","3-4 of 10","0-2 of 10 (cold)","Fewer than 10 games"]
CHANCES = ["70% or more","65% to 69%","60% to 64%","Under 60%"]


STEADY = ["Steady","In between","Swingy","Fewer than 15 games"]
FOULS = ["Under 2.4","2.4 to 3.1","Over 3.1","Fewer than 15 games"]
MINUTES = ["Steady (spread 4 min or less)","4 to 5.3 min","Up and down (over 5.3 min)","Fewer than 10 games"]


def steadiness(v):
    if not v or v.get("cv") is None:
        return STEADY[-1]
    return {"steady":STEADY[0],"swingy":STEADY[2]}.get(v.get("label"),STEADY[1])


def fouls(v):
    f = (v or {}).get("fouls")
    return FOULS[-1] if f is None else FOULS[0] if f<2.4 else FOULS[1] if f<=3.1 else FOULS[2]


def minutes(v):
    m = (v or {}).get("minutes_sd")
    return MINUTES[-1] if m is None else MINUTES[0] if m<=4 else MINUTES[1] if m<=5.3 else MINUTES[2]


def band(odds):
    if odds>-150:
        return "-149 or longer"
    for edge,label in BANDS[1:-1]:
        if odds>edge:
            return label
    return BANDS[-1][1]


def trend(t):
    if not t or t["games"]<rules.CONFIG["trend"]:
        return TRENDS[-1]
    h = t["hits"]
    return TRENDS[0] if h>=9 else TRENDS[1] if h>=7 else TRENDS[2] if h>=5 else TRENDS[3] if h>=3 else TRENDS[4]


def chance(c):
    return CHANCES[0] if c>=.695 else CHANCES[1] if c>=.645 else CHANCES[2] if c>=.595 else CHANCES[3]


def histories(cur,pairs):
    # Last-10 box scores before each slate, for picks saved before the record was stored.
    if not pairs:
        return {}
    ids,days = zip(*pairs)
    return {(pid,day):recent for pid,day,recent in cur.execute("""select x.pid,x.day,
        coalesce(jsonb_agg(b.stats||jsonb_build_object('minutes',b.minutes) order by b.game_date desc,b.game_id desc)
          filter (where b.stats is not null),'[]')
        from unnest(%s::bigint[],%s::date[]) x(pid,day) left join lateral (
          select g.game_date,s.game_id,s.stats,s.minutes from nba.box_stats s join nba.games g using(game_id)
          where s.player_id=x.pid and s.minutes>0 and g.game_date<x.day
          order by g.game_date desc,s.game_id desc limit %s) b on true
        group by x.pid,x.day""",(list(ids),list(days),max(rules.CONFIG["trend"],rules.CONFIG["swing"])))}


def breakdown(cur,settled):
    """Settled picks split by bet type, side, price, estimated chance, last-10 record and best in game."""
    tops = {}
    for rid in {rid for rid,*_ in settled}:
        shown = [d for d, in cur.execute("select detail from nba.picks where run_id=%s and displayed",(rid,))]
        tops[rid] = {rules.key(p) for p in rules.best(shown).values()}
    missing = {(p["player_id"],day) for rid,day,p,w in settled if "trend" not in p or "swing" not in p}
    recent = histories(cur,sorted(missing))
    groups = {k:defaultdict(list) for k in ("Bet type","Over or under","Odds range",
              "Estimated chance","Last 10 record","Best in game","Steady or swingy",
              "Fouls per 36 minutes","Minutes steadiness")}
    labelled = []
    for rid,day,p,win in settled:
        past = dict(recent=recent.get((p["player_id"],day)))
        t = p["trend"] if "trend" in p else rules.record(past,p["market"],p["line"],p["side"])
        v = p["swing"] if "swing" in p else rules.swing(past,p["market"])
        row = (win,p["chance"],rules.decimal(p["odds"])-1 if win else -1)
        labels = {"Bet type":NAMES.get(p["market"],p["market"]),"Over or under":p["side"],
            "Odds range":band(p["odds"]),"Estimated chance":chance(p["chance"]),"Last 10 record":trend(t),
            "Best in game":"Best in game" if rules.key(p) in tops[rid] else "Other picks",
            "Steady or swingy":steadiness(v),"Fouls per 36 minutes":fouls(v),"Minutes steadiness":minutes(v)}
        for k,label in labels.items():
            groups[k][label].append(row)
        labelled.append(dict(labels=labels,win=win,chance=p["chance"],units=row[2]))
    order = {"Bet type":list(NAMES.values()),"Over or under":["Over","Under"],
             "Odds range":["-149 or longer",*(b for e,b in BANDS[1:])],
             "Estimated chance":CHANCES,"Last 10 record":TRENDS,"Best in game":["Best in game","Other picks"],
             "Steady or swingy":STEADY,"Fouls per 36 minutes":FOULS,"Minutes steadiness":MINUTES}
    result = []
    for title,rows in groups.items():
        known = order[title]
        labels = [k for k in known if k in rows]+sorted(k for k in rows if k not in known)
        result.append(dict(title=title,rows=[stats(k,rows[k]) for k in labels]))
    return result,labelled


def stats(label,rows):
    return dict(label=label,n=len(rows),wins=sum(w for w,c,u in rows),hit=mean(w for w,c,u in rows),
        chance=mean(c for w,c,u in rows),units=sum(u for w,c,u in rows),few=len(rows)<30)


def cross(groups,labelled,a,b):
    """Settled picks split by two groups at once, in each group's display order."""
    order = {g["title"]:[r["label"] for r in g["rows"]] for g in groups}
    cells = defaultdict(list)
    for p in labelled:
        x,y = p["labels"][a],p["labels"][b]
        if not (x.startswith("Fewer than") or y.startswith("Fewer than")):
            cells[x,y].append((p["win"],p["chance"],p["units"]))
    keys = sorted(cells,key=lambda k:(order[a].index(k[0]),order[b].index(k[1])))
    return [dict(stats(y,cells[x,y]),first=x,second=y) for x,y in keys]


def injuries(cur,day,now):
    games = schedule(cur,day,now)
    report = cur.execute("select id,report_at from nba.latest_report(%s)",(now,)).fetchone()
    rid,stamp = report or (None,None)
    for g in games:
        rows = cur.execute("""select t.team_id,t.full_name,r.submitted,e.player_name,e.status,e.reason,e.player_id
            from nba.teams t left join nba.report_teams r on r.team_id=t.team_id and
            report_id=%s and game_date=%s left join nba.report_entries e using(report_id,game_date,team_name)
            where t.team_id=any(%s)""",(rid,day,g["teams"])).fetchall()
        g["missing"] = sorted({team for _,team,ok,*rest in rows if not ok})
        g["entries"] = [dict(team=team,name=name,status=status,reason=reason,id=pid,source="NBA")
            for _,team,ok,name,status,reason,pid in rows if name]
        for team,name,status,reason,pid in cur.execute("""select full_name,concat_ws(' ',first_name,last_name),
                status,description,player_id from nba.current_injuries join nba.teams using(team_id)
                left join nba.players using(player_id) where team_id=any(%s)""",(g["teams"],)):
            g["entries"].append(dict(team=team,name=name,status=status,reason=reason,id=pid,source="BallDontLie"))
    return dict(games=games,report=stamp.isoformat() if stamp else None)


def player(cur,pid,now):
    row = cur.execute("select first_name||' '||last_name from nba.players where player_id=%s",(pid,)).fetchone()
    if not row:
        raise NotFound()
    logs = cur.execute("""select game_date::text,(stats->>'pts')::int p,(stats->>'reb')::int r,
        (stats->>'ast')::int a,round(minutes,1)::float,season from nba.box_stats join nba.games using(game_id)
        where player_id=%s and minutes>0 order by game_date desc,game_id desc""",(pid,)).fetchall()
    games = [[day,p,r,a,p+r+a if None not in (p,r,a) else None,m] for day,p,r,a,m,y in logs]
    season = [game[1:] for game,log in zip(games,logs) if log[-1]==logs[0][-1]]
    avg = [round(mean(v),1) if None not in v else None for v in zip(*season)]
    info = injuries(cur,now.date(),now)
    status = [e for g in info["games"] for e in g["entries"] if e["id"]==pid and e["source"]=="NBA"]
    for value,reason in cur.execute("select status,description from nba.current_injuries where player_id=%s",(pid,)):
        status.append(dict(source="BallDontLie",status=value,reason=reason))
    lines = []
    team = cur.execute("select team_id from nba.player_team_log where player_id=%s and closed_at is null",(pid,)).fetchone()
    for g in info["games"]:
        if not g["available"] or not team or team[0] not in g["teams"]:
            continue
        prices,_ = store.prices(cur,g["game"],now)
        for (i,market,line,kind),books in prices.items():
            if i==pid and "fanduel" in books:
                for j,o in enumerate(books["fanduel"]):
                    if o:
                        lines.append(dict(market=market,line=line,side=["Over","Under"][j],odds=o,
                            chance=rules.estimate(books,kind=="alternate",j)))
    return dict(name=row[0],games=games[:10],season=logs[0][-1] if logs else None,avg=avg,status=status,lines=lines)
