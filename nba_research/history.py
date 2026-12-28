from datetime import datetime, date, timedelta
from decimal import Decimal

from psycopg.types.json import Jsonb

from .reports import ET
from . import official
from .normalize import issue


def minutes(value):
    m, _, s = str(value or "").strip().partition(":")
    return Decimal(m or 0) + Decimal(s or 0)/60


def normalize(records, table):
    rows = {}
    for r in records:
        if table=="advanced_stats" and r.get("period")!=0:
            continue
        key = (r.get("game_id") or r["game"]["id"], r["player"]["id"])
        team = r["team"]["id"]
        if table=="lineups":
            rows[key] = (team,r["starter"])
        else:
            stats = {k:v for k,v in r.items() if k not in ("player","team","game","id")}
            rows[key] = (team,minutes(r.get("min")) if "min" in r else None,stats)
    return rows


def days(command, options, now):
    today = now.astimezone(ET).date()
    if command=="stats-update":
        # Grading passes the slates it settles; otherwise the last three days.
        yield from (sorted(options) if isinstance(options,(list,tuple)) and options else (today-timedelta(days=i) for i in (3,2,1)))
        return
    ranges = ([(options.start, options.end)] if command=="backfill-injuries" else
              [(date(y,10,1),date(y+1,6,30)) for y in sorted(set(options.seasons))])
    for day,end in ranges:
        while day<=min(end,today):
            yield day
            day += timedelta(days=1)


def upsert(cur, client, table, path, games):
    if not games:
        return
    params = [("game_ids[]",str(g)) for g in games]
    if table=="advanced_stats":
        params.append(("period","0"))
    records = client.get_all(path,params)
    rows = normalize(records,table)
    cur.executemany("""insert into nba.players(player_id,first_name,last_name)
        values (%s,%s,%s) on conflict(player_id) do nothing""",
        [(p["id"],p.get("first_name") or "",p.get("last_name") or "")
         for p in (r["player"] for r in records)])
    if {k[0] for k in rows} != set(games):
        raise ValueError("incomplete game coverage")
    if table=="lineups":
        cur.executemany("""insert into nba.lineups values (%s,%s,%s,%s)
            on conflict(game_id,player_id) do update set team_id=excluded.team_id,
            starter=excluded.starter""", [(*k,*v) for k,v in rows.items()])
    else:
        cur.executemany(f"""insert into nba.{table}(game_id,player_id,team_id,minutes,stats)
            values (%s,%s,%s,%s,%s) on conflict(game_id,player_id) do update set
            team_id=excluded.team_id, minutes=excluded.minutes, stats=excluded.stats""",
            [(*k,tid,m,Jsonb(stats)) for k,(tid,m,stats) in rows.items()])


def load(cur,client,feed,audit,now,day,command,options):
    from .collector import _games
    reports = command=="backfill-injuries"
    job = "reports:"+str(sorted(options.times)) if reports else "stats"
    if command!="stats-update" and cur.execute(
            "select 1 from nba.backfill_done where job=%s and day=%s",(job,day)).fetchone():
        return {"skipped":True}
    ctx = {}
    before = len(audit.issues)
    _games(cur,client,audit.run_id,now,audit,ctx,[day])
    games = {k:g for k,g in ctx["games"].items() if reports or not g["postponed"]}
    final = reports or all(g["status_state"]=="final" and not g["postponed"] and
                None not in (g["home_score"],g["visitor_score"]) for g in games.values())
    complete = final and not any(i["severity"]=="critical" or i["code"]=="game_disappeared_from_schedule"
                                 for i in audit.issues[before:])
    if reports:
        for slot in options.times if games else ():
            result = official.collect(cur,feed,audit,datetime.combine(day,slot,ET),True)
            complete &= result["complete"]
    elif complete:
        upsert(cur,client,"box_stats","/v1/stats",games)
        upsert(cur,client,"advanced_stats","/nba/v2/stats/advanced",games)
        upsert(cur,client,"lineups","/v1/lineups",[gid for gid,g in games.items() if g["season"]>=2025])
    if complete and day < now.astimezone(ET).date():
        cur.execute("insert into nba.backfill_done values (%s,%s) on conflict do nothing",(job,day))
    elif not complete:
        audit.add([issue("critical","day_incomplete","day",day)])
    return dict(games=len(games),complete=complete)
