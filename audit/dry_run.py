"""Run the collector's fetch + normalise + validate path against the live API without a database.
Prints counts and validation issues; writes nothing."""
from __future__ import annotations

import collections
from datetime import datetime, timedelta, timezone

from nba_research import normalize as N
from nba_research.bdl_client import BDLClient
from nba_research.collector import league_dates
from nba_research.config import load_settings

s = load_settings()
calls = []
c = BDLClient(s.bdl_api_key, on_call=calls.append)
now = datetime.now(timezone.utc)
dates = league_dates(now)
games, state = N.normalize_games(c.get_all("/v1/games", [("dates[]", d.isoformat()) for d in dates]))
inj_raw = c.get_all("/v1/player_injuries")
inj = N.normalize_injuries(inj_raw)
odds = N.normalize_game_odds(c.get_all("/v2/odds", [("dates[]", d.isoformat()) for d in dates[1:]]))
horizon = now + timedelta(hours=s.props_window_hours)
targets = [g for g, v in state.rows.items() if v["status_state"] == "scheduled" and v["scheduled_tip_utc"]
           and now <= v["scheduled_tip_utc"] <= horizon]
props = N.Normalized()
for (gid,) in targets:
    p = N.normalize_props(c.get("/v2/odds/player_props", [("game_id", str(gid)), ("vendors[]", "fanduel")])["data"],
                          set(s.prop_vendors))
    props.rows.update(p.rows); props.issues += p.issues
active = c.get_all("/v1/players/active")

print("league dates", [d.isoformat() for d in dates])
print("games", len(games), "props targets (next %sh)" % s.props_window_hours, [t[0] for t in targets])
print("injuries", len(inj.rows), "game odds rows", len(odds.rows), "fanduel prop rows", len(props.rows))
print("active players", len(active))
print("props by type/market", collections.Counter((k[3], k[4]) for k in props.rows).most_common())
for name, n in [("games", state), ("injuries", inj), ("odds", odds), ("props", props)]:
    print(name, "issues", collections.Counter(i["code"] for i in n.issues))
print("api calls", len(calls), "all ok", all(r.ok for r in calls), "min rate remaining",
      min(r.rate_remaining for r in calls if r.rate_remaining is not None))
