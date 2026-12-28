from datetime import timedelta
import re

from . import normalize as n
from .feeds import EVENTS
from .matching import aliases_for, resolve, compact, directory, save_matches

MARKETS = {"player_"+prop+suffix: (prop, "alternate" if suffix else "over_under")
           for prop in n.PROP_MAX_LINE for suffix in ("", "_alternate")
           if not (suffix and prop == "threes")}


def match_event(event, games, teams):
    tip = n.parse_ts(event.get("commence_time"))
    home = teams.get(compact(event["home_team"]))
    away = teams.get(compact(event["away_team"]))
    matches = [gid for gid, g in games.items() if tip and g["scheduled_tip_utc"]
               and abs(g["scheduled_tip_utc"]-tip) <= timedelta(hours=6)
               and (home, away) == (g["home_team_id"], g["visitor_team_id"])]
    return matches[0] if len(matches)==1 else None


def normalize(payload, gid, roster, sides, books, aliases=None, methods=None):
    methods = {} if methods is None else methods
    result = n.Normalized()
    matches = {}
    if not isinstance(payload["bookmakers"], list):
        raise ValueError("missing books")
    for book in payload["bookmakers"]:
        vendor = book["key"]
        if not isinstance(vendor,str) or not vendor:
            raise ValueError("invalid bookmaker")
        if vendor not in books:
            continue
        if not isinstance(book["markets"], list):
            raise ValueError("invalid markets")
        for market in book["markets"]:
            if not isinstance(market.get("key"),str) or market["key"] not in MARKETS:
                result.issues.append(n.issue("warning","unknown_market","game",gid,vendor=vendor))
                continue
            if not isinstance(market["outcomes"], list):
                raise ValueError("invalid outcomes")
            prop, kind = MARKETS[market["key"]]
            for o in market["outcomes"]:
                if not isinstance(o, dict):
                    o = {}
                name = o.get("description")
                line = n.parse_line(o.get("point"))
                if (not isinstance(name,str) or not name.strip() or line is None or line < 0
                        or not n.valid_american(o.get("price")) or o.get("name") not in ("Over","Under")):
                    result.issues.append(n.issue("warning","invalid_outcome","game",gid,
                                                 vendor=vendor,market=market["key"]))
                    continue
                ids, methods[name] = resolve(name, roster, sides, aliases)
                matches[name] = ids
                if len(ids)!=1:
                    continue
                region = "US-proxy" if vendor=="fanduel" else "US"
                key = gid, ids[0], vendor, prop, kind, line, region
                row = result.rows.setdefault(key, dict(over_odds=None, under_odds=None, milestone_odds=None))
                row[{"Over":"over_odds","Under":"under_odds"}[o["name"]]] = o["price"]
                result.source_ts[key] = n.parse_ts(market.get("last_update"))
    return result, matches


def affordable(remaining, spent, reserve, maximum):
    return remaining is not None and remaining-len(MARKETS)>=reserve and spent+len(MARKETS)<=maximum


def collect(cur, feed, audit, now, settings, games):
    from .collector import PROP_ODDS, LogSpec, apply_log, close_started_games
    books = settings.bookmakers
    if not 1 <= len(books) <= 10 or any(not re.fullmatch("[a-z0-9_]+", b) for b in books):
        raise ValueError("invalid bookmakers")
    spec = LogSpec(PROP_ODDS.table, PROP_ODDS.key_cols+("jurisdiction",),
                   PROP_ODDS.value_cols, True, (("source","odds_api"),))
    close_started_games(cur, spec, [gid for gid,g in games.items()
                                   if g["status_state"] in ("final","in progress")], now)
    teams, roster = directory(cur)
    aliases = aliases_for(cur, "odds_api")
    rec, events = feed.get(EVENTS)
    remaining, spent = rec.requests_remaining, 0
    targets = {}
    for event in events:
        gid = match_event(event, games, teams)
        if gid is None:
            audit.add([n.issue("warning","unmatched_event","event",event["id"])])
            continue
        g = games[gid]
        if g["status_state"]=="scheduled" and not g["postponed"] and g["scheduled_tip_utc"]>now:
            targets[gid] = event["id"]
    fetched = []
    order = sorted(targets, key=lambda gid: games[gid]["scheduled_tip_utc"])
    for i,gid in enumerate(order):
        if not affordable(remaining, spent, settings.reserve, settings.maximum):
            audit.add([n.issue("warning","odds_budget_stop","games",None, skipped=order[i:])])
            break
        eid = targets[gid]
        if not re.fullmatch("[a-zA-Z0-9_-]+",eid):
            raise ValueError("invalid event")
        try:
            rec, payload = feed.get(f"{EVENTS}/{eid}/odds", dict(
                bookmakers=",".join(books), markets=",".join(MARKETS), oddsFormat="american"))
            if payload.get("id",eid)!=eid:
                raise ValueError("wrong event")
            g = games[gid]
            methods = {}
            norm, matches = normalize(payload,gid,roster,(g["home_team_id"],g["visitor_team_id"]),
                                      books,aliases,methods)
        except Exception:
            audit.add([n.issue("critical","odds_fetch_failed","game",gid)])
            spent += len(MARKETS)
            remaining -= len(MARKETS)
            continue
        cost = rec.requests_last if rec.requests_last is not None else len(MARKETS)
        spent += cost
        remaining = min(remaining-cost, rec.requests_remaining) if rec.requests_remaining is not None else remaining-cost
        audit.add(norm.issues)
        save_matches(cur,audit,"odds_api",matches,methods)
        apply_log(cur,spec,norm,audit.run_id,rec.fetched_at,lambda k:k[2] in books,[gid])
        fetched.append(gid)
    return dict(fetched=fetched, credits=spent)
