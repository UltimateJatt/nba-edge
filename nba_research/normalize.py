"""Pure functions turning BDL payload records into keyed, validated rows.

Every normaliser returns (rows, issues). Rows are dicts keyed by the change-log identity; issues
are dicts matching nba.validation_issues. Nothing here touches the network or the database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

Key = tuple
Issue = dict[str, Any]


def issue(severity: str, code: str, entity: str, entity_id: Any, **detail: Any) -> Issue:
    return {"severity": severity, "code": code, "entity": entity,
            "entity_id": None if entity_id is None else str(entity_id), "detail": detail}


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_line(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def valid_american(odds: Any) -> bool:
    return isinstance(odds, int) and not isinstance(odds, bool) and abs(odds) >= 100


@dataclass
class Normalized:
    rows: dict[Key, dict] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    # source timestamp per key (kept apart from values so it never counts as a change)
    source_ts: dict[Key, datetime | None] = field(default_factory=dict)

    def put(self, key: Key, values: dict, entity: str, ts: datetime | None = None) -> None:
        if key in self.rows:
            prev_ts = self.source_ts.get(key)
            self.issues.append(issue("warning", "duplicate_record", entity, "|".join(map(str, key)),
                                     kept="newer" if (ts and (not prev_ts or ts >= prev_ts)) else "older"))
            if prev_ts and ts and ts < prev_ts:
                return
        self.rows[key] = values
        self.source_ts[key] = ts


# ---------------------------------------------------------------- games
def normalize_games(records: list[dict]) -> tuple[dict[int, dict], Normalized]:
    """Returns ({game_id: static game row}, Normalized of game state keyed by (game_id,))."""
    games: dict[int, dict] = {}
    state = Normalized()
    for r in records:
        gid = r.get("id")
        home, away = (r.get("home_team") or {}).get("id"), (r.get("visitor_team") or {}).get("id")
        if not gid or not home or not away or not r.get("date"):
            state.issues.append(issue("critical", "game_missing_fields", "game", gid))
            continue
        if home == away:
            state.issues.append(issue("critical", "game_same_teams", "game", gid))
            continue
        games[gid] = {
            "game_id": gid, "season": r.get("season"),
            "season_type": "postseason" if r.get("postseason") else "regular",
            "game_date": date.fromisoformat(r["date"][:10]),
            "home_team_id": home, "visitor_team_id": away,
        }
        tip = parse_ts(r.get("datetime"))
        if tip is None:
            state.issues.append(issue("warning", "game_missing_tip_time", "game", gid))
        state.put((gid,), {
            "scheduled_tip_utc": tip,
            "status_state": r.get("status_state"),
            "status_text": r.get("status"),
            "period": r.get("period"),
            "postponed": bool(r.get("postponed")),
            "home_score": r.get("home_team_score"),
            "visitor_score": r.get("visitor_team_score"),
        }, "game")
    return games, state


# ---------------------------------------------------------------- injuries
KNOWN_INJURY_STATUSES = {"Out", "Day-To-Day", "Available", "Questionable", "Doubtful", "Probable"}


def normalize_injuries(records: list[dict]) -> Normalized:
    out = Normalized()
    for r in records:
        player = r.get("player") or {}
        pid = player.get("id")
        status = (r.get("status") or "").strip()
        if not pid or not status:
            out.issues.append(issue("warning", "injury_missing_fields", "player", pid))
            continue
        if status not in KNOWN_INJURY_STATUSES:
            out.issues.append(issue("warning", "injury_unknown_status", "player", pid, status=status))
        ret = r.get("return_date")
        try:
            ret_d = date.fromisoformat(ret[:10]) if ret else None
        except ValueError:
            ret_d = None
            out.issues.append(issue("info", "injury_bad_return_date", "player", pid, value=ret))
        values = {"team_id": player.get("team_id"), "status": status, "return_date": ret_d,
                  "description": (r.get("description") or "").strip() or None}
        if (pid,) in out.rows and out.rows[(pid,)]["status"] != status:
            out.issues.append(issue("warning", "injury_conflicting_status", "player", pid,
                                    statuses=[out.rows[(pid,)]["status"], status]))
        out.put((pid,), values, "injury")
    return out


# ---------------------------------------------------------------- game odds
def normalize_game_odds(records: list[dict]) -> Normalized:
    out = Normalized()
    for r in records:
        gid, vendor = r.get("game_id"), r.get("vendor")
        if not gid or not vendor:
            out.issues.append(issue("warning", "odds_missing_fields", "game_odds", r.get("id")))
            continue
        v = {
            "spread_home_line": parse_line(r.get("spread_home_value")),
            "spread_home_odds": r.get("spread_home_odds"),
            "spread_away_line": parse_line(r.get("spread_away_value")),
            "spread_away_odds": r.get("spread_away_odds"),
            "ml_home_odds": r.get("moneyline_home_odds"),
            "ml_away_odds": r.get("moneyline_away_odds"),
            "total_line": parse_line(r.get("total_value")),
            "total_over_odds": r.get("total_over_odds"),
            "total_under_odds": r.get("total_under_odds"),
        }
        for k in ("spread_home_odds", "spread_away_odds", "ml_home_odds", "ml_away_odds",
                  "total_over_odds", "total_under_odds"):
            if v[k] is not None and not valid_american(v[k]):
                out.issues.append(issue("warning", "odds_impossible_price", "game_odds", gid,
                                        vendor=vendor, field=k, value=v[k]))
                v[k] = None
        sh, sa = v["spread_home_line"], v["spread_away_line"]
        if sh is not None and sa is not None and sh != -sa:
            out.issues.append(issue("warning", "odds_spread_mismatch", "game_odds", gid,
                                    vendor=vendor, home=str(sh), away=str(sa)))
        if v["total_line"] is not None and not (150 <= v["total_line"] <= 300):
            out.issues.append(issue("warning", "odds_implausible_total", "game_odds", gid,
                                    vendor=vendor, total=str(v["total_line"])))
            v["total_line"] = v["total_over_odds"] = v["total_under_odds"] = None
        out.put((gid, vendor), v, "game_odds", parse_ts(r.get("updated_at")))
    return out


# ---------------------------------------------------------------- player props
PROP_MAX_LINE = {"points": 80, "rebounds": 35, "assists": 30, "threes": 15, "points_rebounds_assists": 110,
                 "points_rebounds": 100, "points_assists": 95, "rebounds_assists": 50}


def normalize_props(records: list[dict], vendors: set[str] | None = None) -> Normalized:
    out = Normalized()
    for r in records:
        vendor = r.get("vendor")
        if vendors is not None and vendor not in vendors:
            continue
        gid, pid, ptype = r.get("game_id"), r.get("player_id"), r.get("prop_type")
        market = r.get("market") or {}
        mtype = market.get("type")
        line = parse_line(r.get("line_value"))
        ident = f"{gid}|{pid}|{vendor}|{ptype}"
        if not gid or not pid or not ptype or mtype not in ("over_under", "milestone") or line is None:
            out.issues.append(issue("warning", "prop_missing_fields", "prop", ident, market_type=mtype))
            continue
        if line < 0 or line > PROP_MAX_LINE.get(ptype, 150):
            out.issues.append(issue("warning", "prop_implausible_line", "prop", ident, line=str(line)))
            continue
        v = {"over_odds": market.get("over_odds"), "under_odds": market.get("under_odds"),
             "milestone_odds": market.get("odds")}
        bad = [k for k, x in v.items() if x is not None and not valid_american(x)]
        if bad:
            out.issues.append(issue("warning", "prop_impossible_price", "prop", ident,
                                    fields=bad, values={k: v[k] for k in bad}))
            continue
        if mtype == "over_under" and (v["over_odds"] is None or v["under_odds"] is None):
            out.issues.append(issue("info", "prop_one_sided_over_under", "prop", ident))
        out.put((gid, pid, vendor, ptype, mtype, line), v, "prop", parse_ts(r.get("updated_at")))
    return out
