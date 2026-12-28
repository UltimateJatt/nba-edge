from datetime import datetime

from . import reports
from .matching import aliases_for, canonical, compact, directory, resolve, save_matches
from .normalize import issue


def collect(cur, feed, audit, now, historical=False):
    paths = reports.urls(now) if historical else reports.recent(now)
    for path in paths:
        rec, _ = feed.get(path)
        if rec.http_status == 403:
            continue
        stamp, rows = reports.parse(rec.body)
        if (historical and stamp.date()!=now.date()) or (not historical and stamp > now):
            continue
        return store(cur, audit, rec, stamp, rows, historical)
    audit.add([issue("critical","report_missing","report",now)])
    return {"complete":False}


def historical_rosters(cur, day):
    by_team, known = {}, {}
    for pid, name in cur.execute("select player_id,first_name||' '||last_name from nba.players"):
        known.setdefault(canonical(name), []).append(pid)
    for tid, pid, name in cur.execute("""select distinct b.team_id,b.player_id,first_name||' '||last_name
            from nba.box_stats b join nba.games using(game_id) join nba.players using(player_id)
            where game_date between %s::date-45 and %s::date+45""", (day,day)):
        by_team.setdefault(tid, {})[pid] = (tid, name)
    return by_team, known


def corroborated(pid, reason, bdl):
    """A surname alone is not identity (Seth Curry is not Stephen Curry). Accept it only when
    BallDontLie independently lists that exact player with the same injury."""
    reason, described = compact(reason or ""), compact(bdl.get(pid) or "")
    return bool(reason) and not reason.startswith("gleague") and described.startswith(reason)


def identify(name, tid, roster, aliases, history, reason=None, bdl=None):
    if history is not None:
        by_team, known = history
        roster = by_team.get(tid, {})
    ids, method = resolve(name, roster, [tid], aliases, official=True) if tid else ([], None)
    if method == "surname_only" and not corroborated(ids[0], reason, bdl or {}):
        method = None
    if history is not None and not method:
        exact = known.get(canonical(name), [])
        if len(exact)==1:
            return exact, "historical_exact"
    return ids, method


def rematch(cur, audit):
    aliases = aliases_for(cur, "nba")
    backfills = cur.execute("select id, report_et::date from nba.injury_reports where backfilled").fetchall()
    total = 0
    for rid, day in backfills:
        history = historical_rosters(cur, day)
        updates, matches, methods = [], {}, {}
        for date, team, tid, name in cur.execute("""select game_date,team_name,team_id,player_name
                from nba.report_entries join nba.report_teams using(report_id,game_date,team_name)
                where report_id=%s""", (rid,)):
            ids, method = identify(name, tid, {}, aliases, history)
            matches[name], methods[name] = ids, method
            updates.append((ids[0] if method else None,method,rid,date,team,name))
        cur.executemany("""update nba.report_entries set player_id=%s,match_method=%s
            where report_id=%s and game_date=%s and team_name=%s and player_name=%s""",updates)
        save_matches(cur,audit,"nba",matches,methods)
        total += len(updates)
    return {"entries": total}


def store(cur, audit, rec, stamp, rows, historical):
    teams, roster = directory(cur)
    aliases = aliases_for(cur, "nba")
    history = historical_rosters(cur, stamp.date()) if historical else None
    bdl = {} if historical else dict(cur.execute(
        "select player_id,description from nba.injury_log where closed_at is null"))
    methods = {}
    expected = {tid for pair in cur.execute("""select home_team_id,visitor_team_id from nba.games
        where game_date=%s""",(stamp.date(),)) for tid in pair}
    submissions, entries, matches = {}, [], {}
    for r in rows:
        day = datetime.strptime(r["date"],"%m/%d/%Y").date()
        team = r["team"]
        tid = teams.get(compact(team))
        name = r["name"]
        submissions[day,team] = (tid,r["matchup"],r["time"],name is not None)
        if name is None:
            continue
        ids, methods[name] = identify(name, tid, roster, aliases, history, r["reason"], bdl)
        matches[name] = ids
        if r["status"] not in reports.STATUSES:
            audit.add([issue("warning","unknown_status","player",name,status=r["status"])])
        entries.append((day,team,name,ids[0] if methods[name] else None,r["status"],r["reason"],methods[name]))
    missing = expected - {v[0] for (d,_),v in submissions.items() if d==stamp.date()}
    complete = bool(rows) and not missing
    if not complete:
        audit.add([issue("warning" if historical and rows else "critical","report_incomplete","report",stamp,missing=sorted(missing))])
    result = cur.execute("""insert into nba.injury_reports
        (report_at,fetched_at,url,sha256,backfilled,complete) values (%s,%s,%s,%s,%s,%s)
        on conflict do nothing returning id""",
        (stamp,rec.fetched_at,rec.endpoint,rec.sha256,historical,complete)).fetchone()
    save_matches(cur,audit,"nba",matches,methods)
    if result:
        rid = result[0]
        cur.executemany("insert into nba.report_teams values (%s,%s,%s,%s,%s,%s,%s)",
                        [(rid,*k,*v) for k,v in submissions.items()])
        cur.executemany("insert into nba.report_entries values (%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(rid,*e) for e in entries])
    else:
        # Same report seen again: keep its content, but apply improved name matches and aliases.
        cur.executemany("""update nba.report_entries e set player_id=%s,match_method=%s
            from nba.injury_reports r where r.id=e.report_id and r.report_at=%s and r.sha256=%s
            and r.backfilled=%s and e.game_date=%s and e.team_name=%s and e.player_name=%s""",
            [(pid,method,stamp,rec.sha256,historical,day,team,name)
             for day,team,name,pid,_,_,method in entries])
    return dict(complete=complete or (historical and bool(rows)), players=len(entries),teams=len(submissions))
