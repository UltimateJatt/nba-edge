"""One collection pass: schedule -> injuries -> game odds -> player props, written as change logs.

Each step is independent: a failure is recorded (api_calls + validation_issues) and the remaining
steps still run, and a failed step never closes rows as 'removed'. The run is serialised with a
Postgres advisory lock so a cron run and a manual run cannot interleave.
"""
from __future__ import annotations

import gzip
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from . import normalize as N
from .bdl_client import BDLClient, BDLError, CallRecord
from .changelog import diff, scope_by_first
from .config import Settings

log = logging.getLogger(__name__)
LEAGUE_TZ = ZoneInfo("America/New_York")
LOCK_KEY = 0x4E4241_01  # "NBA" + 1: one collector at a time


# ---------------------------------------------------------------- change-log table specs
@dataclass(frozen=True)
class LogSpec:
    table: str
    key_cols: tuple[str, ...]
    value_cols: tuple[str, ...]
    has_source_ts: bool = False
    fixed: tuple[tuple[str, Any], ...] = ()       # constant columns that are part of identity


GAME_STATE = LogSpec("nba.game_state_log", ("game_id",),
                     ("scheduled_tip_utc", "status_state", "status_text", "period", "postponed",
                      "home_score", "visitor_score"))
INJURY = LogSpec("nba.injury_log", ("player_id",), ("team_id", "status", "return_date", "description"))
GAME_ODDS = LogSpec("nba.game_odds_log", ("game_id", "vendor"),
                    ("spread_home_line", "spread_home_odds", "spread_away_line", "spread_away_odds",
                     "ml_home_odds", "ml_away_odds", "total_line", "total_over_odds", "total_under_odds"),
                    has_source_ts=True, fixed=(("jurisdiction", "US-proxy"), ("source", "bdl")))
PROP_ODDS = LogSpec("nba.prop_odds_log",
                    ("game_id", "player_id", "vendor", "prop_type", "market_type", "line"),
                    ("over_odds", "under_odds", "milestone_odds"),
                    has_source_ts=True, fixed=(("jurisdiction", "US-proxy"), ("source", "bdl")))


def load_open(cur: psycopg.Cursor, spec: LogSpec, game_ids: Iterable[int] | None = None) -> dict:
    cols = spec.key_cols + spec.value_cols
    where = ["closed_at is null"] + [f"{c} = %s" for c, _ in spec.fixed]
    params: list[Any] = [v for _, v in spec.fixed]
    if game_ids is not None:
        where.append("game_id = any(%s)")
        params.append(list(game_ids))
    cur.execute(f"select id, {', '.join(cols)} from {spec.table} where {' and '.join(where)}", params)
    nk = len(spec.key_cols)
    return {tuple(r[1:1 + nk]): (r[0], dict(zip(spec.value_cols, r[1 + nk:]))) for r in cur.fetchall()}


def apply_log(cur: psycopg.Cursor, spec: LogSpec, norm: N.Normalized, run_id: int, now: datetime,
              in_scope: Callable[[tuple], bool] | None, game_ids: Iterable[int] | None = None) -> dict:
    open_rows = load_open(cur, spec, game_ids)
    d = diff(open_rows, norm.rows, in_scope)
    if d.closes:
        cur.executemany(f"update {spec.table} set closed_at = %s, close_reason = %s where id = %s",
                        [(now, reason, rid) for rid, reason in d.closes])
    if d.unchanged:
        if spec.has_source_ts:
            cur.executemany(f"update {spec.table} set last_seen_at = %s, last_seen_run_id = %s, "
                            f"source_last_updated_at = %s where id = %s",
                            [(now, run_id, norm.source_ts.get(k), rid) for rid, k in d.unchanged])
        else:
            cur.execute(f"update {spec.table} set last_seen_at = %s, last_seen_run_id = %s where id = any(%s)",
                        (now, run_id, [rid for rid, _ in d.unchanged]))
    if d.inserts:
        cols = list(spec.key_cols) + list(spec.value_cols) + [c for c, _ in spec.fixed] + \
            ["first_seen_at", "first_seen_run_id", "last_seen_at", "last_seen_run_id"] + \
            (["source_updated_at", "source_last_updated_at"] if spec.has_source_ts else [])
        rows = []
        for k in d.inserts:
            v = norm.rows[k]
            row = list(k) + [v[c] for c in spec.value_cols] + [x for _, x in spec.fixed] + [now, run_id, now, run_id]
            if spec.has_source_ts:
                row += [norm.source_ts.get(k)] * 2
            rows.append(row)
        cur.executemany(f"insert into {spec.table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})", rows)
    return {"unchanged": len(d.unchanged), "inserted": len(d.inserts),
            "changed": sum(1 for _, r in d.closes if r == "changed"),
            "removed": sum(1 for _, r in d.closes if r == "removed")}


def close_started_games(cur: psycopg.Cursor, spec: LogSpec, game_ids: list[int], now: datetime) -> int:
    if not game_ids:
        return 0
    fixed = "".join(f" and {c} = %s" for c, _ in spec.fixed)
    cur.execute(f"update {spec.table} set closed_at = %s, close_reason = 'game_started' "
                f"where closed_at is null and game_id = any(%s){fixed}",
                [now, game_ids] + [v for _, v in spec.fixed])
    return cur.rowcount


# ---------------------------------------------------------------- audit writer (autocommit conn)
class Audit:
    def __init__(self, conn: psycopg.Connection, archive_raw: bool):
        self.conn, self.archive_raw = conn, archive_raw
        self.run_id: int | None = None
        self.issues: list[dict] = []

    def start(self, trigger: str, settings: Settings) -> int:
        cfg = {"prop_vendors": settings.prop_vendors, "props_window_hours": settings.props_window_hours}
        self.run_id = self.conn.execute(
            "insert into nba.ingestion_runs (trigger, code_version, config) values (%s, %s, %s) returning id",
            (trigger, settings.code_version, Jsonb(cfg))).fetchone()[0]
        return self.run_id

    def record_call(self, rec: CallRecord) -> None:
        sha = rec.sha256 if rec.body is not None and rec.http_status == 200 else None
        if sha and self.archive_raw:
            self.conn.execute(
                "insert into nba.raw_responses (sha256, first_fetched_at, endpoint, params, body_gzip) "
                "values (%s, %s, %s, %s, %s) on conflict (sha256) do nothing",
                (sha, rec.fetched_at, rec.endpoint, Jsonb(rec.params), gzip.compress(rec.body)))
        self.conn.execute(
            "insert into nba.api_calls (run_id, endpoint, params, fetched_at, http_status, latency_ms, attempts, "
            "n_records, response_sha256, rate_limit, rate_remaining, error, provider, requests_remaining, requests_used, requests_last) "
            "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (self.run_id, rec.endpoint, Jsonb(rec.params), rec.fetched_at, rec.http_status, rec.latency_ms,
             rec.attempts, rec.n_records, sha if self.archive_raw else None, rec.rate_limit,
             rec.rate_remaining, rec.error, rec.provider, rec.requests_remaining, rec.requests_used, rec.requests_last))

    def add(self, issues: Iterable[dict]) -> None:
        self.issues.extend(issues)

    def flush_issues(self) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(
                "insert into nba.validation_issues (run_id, severity, code, entity, entity_id, detail) "
                "values (%s,%s,%s,%s,%s,%s)",
                [(self.run_id, i["severity"], i["code"], i["entity"], i["entity_id"], Jsonb(i["detail"], dumps=_dumps))
                 for i in self.issues])
        self.issues.clear()

    def finish(self, status: str, stats: dict, error: str | None = None) -> None:
        self.conn.execute("update nba.ingestion_runs set finished_at = now(), status = %s, stats = %s, error = %s "
                          "where id = %s", (status, Jsonb(stats, dumps=_dumps), error, self.run_id))


def _dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


# ---------------------------------------------------------------- the run
def league_dates(now: datetime) -> tuple[date, date, date]:
    today = now.astimezone(LEAGUE_TZ).date()
    return today - timedelta(days=1), today, today + timedelta(days=1)


def run_collection(settings: Settings, trigger: str = "manual", now: datetime | None = None,
                   client: BDLClient | None = None, *, command='collect', with_odds=False, feed=None, options=None) -> dict:
    if not settings.database_url:
        raise SystemExit("DATABASE_URL is not set")
    if not settings.bdl_api_key and client is None and command!="rematch-injuries":
        raise SystemExit("BALLDONTLIE_API_KEY is not set")
    with psycopg.connect(settings.database_url, autocommit=True) as audit_conn, \
            psycopg.connect(settings.database_url) as conn:
        if not audit_conn.execute("select pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]:
            log.warning("another collector run holds the lock; skipping")
            return {"status": "skipped"}
        try:
            return _run(settings, trigger, now, client, audit_conn, conn, command, with_odds, feed, options)
        finally:
            audit_conn.execute("select pg_advisory_unlock(%s)", (LOCK_KEY,))


def _run(settings, trigger, now, client, audit_conn, conn, command, with_odds, feed, options) -> dict:
    audit = Audit(audit_conn, settings.archive_raw)
    run_id = audit.start(trigger, settings)
    client = client or BDLClient(settings.bdl_api_key, settings.bdl_base_url)
    client.on_call = audit.record_call
    if command=="backfill-injuries" and isinstance(client, BDLClient):
        client.paced = True
    stats: dict[str, Any] = {"run_id": run_id}
    from . import odds, official, history, openings
    from .feeds import Feeds
    feed = feed or Feeds(settings.odds_key, audit.record_call, paced=command=="backfill-injuries")
    failed: list[str] = []
    attempted = 0

    def step(name: str, fn: Callable[[psycopg.Cursor, datetime], dict]) -> None:
        nonlocal attempted
        attempted += 1
        before = len(audit.issues)
        # Each step commits on its own: a later failure never rolls back an earlier consistent step.
        t = now or datetime.now(timezone.utc)
        try:
            with conn.transaction(), conn.cursor() as cur:
                stats[name] = fn(cur, t)
            if any(i["severity"]=="critical" for i in audit.issues[before:]):
                failed.append(name)
        except BDLError as exc:
            failed.append(name)
            audit.add([N.issue("critical", f"{name}_fetch_failed", "endpoint", exc.record.endpoint,
                               status=exc.record.http_status, error=exc.record.error)])
            log.error("%s: %s", name, exc)
        except Exception as exc:  # keep the other steps alive; surface the bug in the run record
            failed.append(name)
            audit.add([N.issue("critical", f"{name}_error", "step", name, error=type(exc).__name__)])
            log.error("%s failed: %s", name, type(exc).__name__)

    ctx = {"refresh": command in ("collect", "injuries", "odds", "backfill-injuries")}
    if command=="rematch-injuries":
        step("rematch", lambda cur,t: official.rematch(cur,audit))
    else:
        step("teams", lambda cur, t: _teams(cur, client))
    if command in ("collect","odds","injuries"):
        step("games", lambda cur, t: _games(cur, client, run_id, t, audit, ctx))
    if command in ("collect","injuries"):
        step("injuries", lambda cur, t: _injuries(cur, client, run_id, t, audit))
    if command=="collect":
        step("game_odds", lambda cur, t: _game_odds(cur, client, run_id, t, audit, ctx))
        step("props", lambda cur, t: _props(cur, client, run_id, t, audit, ctx, settings))
    if command in ("collect","injuries","odds"):
        step("players", lambda cur, t: _players(cur, client, run_id, t, audit, ctx))
    if command in ("collect","injuries"):
        step("official", lambda cur,t: official.collect(cur,feed,audit,t))
    if command=="odds" or with_odds:
        if "players" in failed or "games" in failed:
            audit.add([N.issue("critical","odds_prerequisite_failed","step","odds")])
        else:
            targets = ctx.get("games",{})
            if isinstance(options,date):
                targets = {gid:g for gid,g in targets.items() if g["game_date"]==options}
            step("odds", lambda cur,t: odds.collect(cur,feed,audit,t,settings,targets))
    if command == "backfill-openings":
        with conn.transaction(), conn.cursor() as c:
            todo = openings.pending(c)
        for gid in todo:
            step(f"openings_{gid}", lambda cur, t: openings.load(cur, client, audit, gid))
            audit.flush_issues()
    if command in ("backfill","stats-update","backfill-injuries"):
        for day in history.days(command, options, now or datetime.now(timezone.utc)):
            step(str(day), lambda cur,t: history.load(cur,client,feed,audit,t,day,command,options))
            audit.flush_issues()

    status = "ok" if not failed else ("failed" if len(failed) == attempted else "partial")
    stats["failed_steps"] = failed
    stats["rate_remaining_min"] = audit_conn.execute(
        "select min(rate_remaining) from nba.api_calls where run_id = %s", (run_id,)).fetchone()[0]
    audit.flush_issues()
    audit.finish(status, stats)
    stats["status"] = status
    return stats


def _teams(cur, client) -> dict:
    cur.execute("select count(*), max(updated_at) from nba.teams")
    n, last = cur.fetchone()
    if n >= 30 and last and datetime.now(timezone.utc) - last < timedelta(days=7):
        return {"skipped": True}
    teams = client.get("/v1/teams")["data"]
    cur.executemany(
        "insert into nba.teams (team_id, abbreviation, full_name, conference, division, is_current, updated_at) "
        "values (%s,%s,%s,%s,%s,%s, now()) on conflict (team_id) do update set abbreviation = excluded.abbreviation, "
        "full_name = excluded.full_name, conference = excluded.conference, division = excluded.division, "
        "is_current = excluded.is_current, updated_at = now()",
        [(t["id"], t["abbreviation"], t["full_name"], t.get("conference") or None, t.get("division") or None,
          bool((t.get("conference") or "").strip())) for t in teams])
    return {"upserted": len(teams)}


def _games(cur, client, run_id, now, audit, ctx, dates=None) -> dict:
    dates = dates or league_dates(now)
    records = client.get_all("/v1/games", [("dates[]", d.isoformat()) for d in dates])
    games, state = N.normalize_games(records)
    audit.add(state.issues)
    cur.executemany(
        "insert into nba.games (game_id, season, season_type, game_date, home_team_id, visitor_team_id) "
        "values (%(game_id)s, %(season)s, %(season_type)s, %(game_date)s, %(home_team_id)s, %(visitor_team_id)s) "
        "on conflict (game_id) do update set game_date = excluded.game_date, season = excluded.season, "
        "home_team_id = excluded.home_team_id, visitor_team_id = excluded.visitor_team_id, updated_at = now()",
        list(games.values()))
    # A game missing from its own date query has been rescheduled or removed: flag, never close silently.
    cur.execute("select game_id from nba.games where game_date = any(%s) and not (game_id = any(%s))",
                ([d for d in dates], list(games)))
    for (gid,) in cur.fetchall():
        audit.add([N.issue("warning", "game_disappeared_from_schedule", "game", gid)])
    res = apply_log(cur, GAME_STATE, state, run_id, now, in_scope=lambda k: False, game_ids=list(games))
    ctx["games"] = {gid: {**games[gid], **state.rows[(gid,)]} for gid in games if (gid,) in state.rows}
    ctx["slate_dates"] = dates[1:]
    for gid, g in ctx["games"].items():
        if g["postponed"]:
            audit.add([N.issue("warning", "game_postponed", "game", gid)])
    return {"games": len(games), **res}


def _injuries(cur, client, run_id, now, audit) -> dict:
    records = client.get_all("/v1/player_injuries")
    norm = N.normalize_injuries(records)
    audit.add(norm.issues)
    _upsert_players(cur, [r["player"] for r in records if r.get("player")])
    return {"records": len(records), **apply_log(cur, INJURY, norm, run_id, now, in_scope=None)}


def _game_odds(cur, client, run_id, now, audit, ctx) -> dict:
    dates = ctx.get("slate_dates") or league_dates(now)[1:]
    records = client.get_all("/v2/odds", [("dates[]", d.isoformat()) for d in dates])
    norm = N.normalize_game_odds(records)
    audit.add(norm.issues)
    games = ctx.get("games") or {}
    slate_ids = [gid for gid, g in games.items() if g["game_date"] in dates]
    for (gid, _vendor) in norm.rows:
        if gid not in games:
            audit.add([N.issue("warning", "odds_unknown_game", "game_odds", gid)])
    res = apply_log(cur, GAME_ODDS, norm, run_id, now, in_scope=scope_by_first(slate_ids),
                    game_ids=slate_ids or None)
    started = [gid for gid, g in games.items() if g["status_state"] not in (None, "scheduled")]
    res["closed_game_started"] = close_started_games(cur, GAME_ODDS, started, now)
    fd_games = {k[0] for k in norm.rows if k[1] == "fanduel"}
    for gid in slate_ids:
        if games[gid]["status_state"] == "scheduled" and gid not in fd_games:
            audit.add([N.issue("warning", "fanduel_game_odds_missing", "game", gid)])
    return {"records": len(records), **res}


def _props(cur, client, run_id, now, audit, ctx, settings) -> dict:
    games = ctx.get("games") or {}
    horizon = now + timedelta(hours=settings.props_window_hours)
    targets = [gid for gid, g in games.items()
               if g["status_state"] == "scheduled" and not g["postponed"]
               and g["scheduled_tip_utc"] and now <= g["scheduled_tip_utc"] <= horizon]
    vendors = set(settings.prop_vendors)
    combined = N.Normalized()
    fetched: list[int] = []
    n_records = 0
    for gid in targets:
        try:
            records = client.get("/v2/odds/player_props",
                                  [("game_id", str(gid))] + [("vendors[]", v) for v in sorted(vendors)])["data"]
        except BDLError as exc:
            audit.add([N.issue("critical", "props_fetch_failed", "game", gid, status=exc.record.http_status)])
            continue
        if not isinstance(records, list) or any(r.get("game_id") != gid for r in records):
            audit.add([N.issue("critical", "props_invalid_response", "game", gid)])
            continue
        n_records += len(records)
        part = N.normalize_props(records, vendors)
        combined.issues.extend(part.issues)
        for k, v in part.rows.items():
            combined.put(k, v, "prop", part.source_ts.get(k))
        fetched.append(gid)
        if not part.rows:
            audit.add([N.issue("warning", "props_empty", "game", gid)])
    audit.add(combined.issues)
    ctx["prop_player_ids"] = {k[1] for k in combined.rows}
    res = apply_log(cur, PROP_ODDS, combined, run_id, now, in_scope=lambda k: k[0] in fetched and k[2] in vendors,
                    game_ids=fetched or [-1])
    started = [gid for gid, g in games.items() if g["status_state"] not in (None, "scheduled")]
    res["closed_game_started"] = close_started_games(cur, PROP_ODDS, started, now)
    return {"games_targeted": len(targets), "games_fetched": len(fetched), "records": n_records, **res}


def _players(cur, client, run_id, now, audit, ctx) -> dict:
    out: dict[str, Any] = {}
    cur.execute("select max(observed_at) from nba.roster_checks")
    last_active = cur.fetchone()[0]
    if last_active is None or now - last_active > timedelta(hours=12) or ctx.get("refresh"):
        active = client.get_all("/v1/players/active")
        if len({p["id"] for p in active}) < 300:   # a full league is ~450-550; a short list is a partial response
            audit.add([N.issue("critical", "active_players_short", "endpoint", "/v1/players/active", n=len(active))])
        else:
            out["team_changes"] = _upsert_players(cur, active, active=True, run_id=run_id, now=now)
            cur.execute("update nba.players set is_active = false where is_active and not (player_id = any(%s))",
                        ([p["id"] for p in active],))
            cur.execute("insert into nba.roster_checks values (%s) on conflict do nothing",(now,))
            out["active"] = len(active)
    wanted = ctx.get("prop_player_ids") or set()
    if wanted:
        cur.execute("select player_id from nba.players where player_id = any(%s)", (list(wanted),))
        missing = wanted - {r[0] for r in cur.fetchall()}
        if missing:
            found = client.get_all("/v1/players", [("player_ids[]", str(p)) for p in sorted(missing)])
            _upsert_players(cur, found)
            for pid in missing - {p["id"] for p in found}:
                audit.add([N.issue("critical", "prop_player_unknown", "player", pid)])
            out["fetched_missing"] = len(found)
    return out


def _upsert_players(cur, players: list[dict], active: bool | None = None, run_id: int | None = None,
                    now: datetime | None = None) -> int:
    rows = []
    for p in players:
        team = p.get("team_id") or (p.get("team") or {}).get("id")
        rows.append((p["id"], p.get("first_name") or "", p.get("last_name") or "", p.get("position") or None, team, active))
    if not rows:
        return 0
    cur.executemany(
        "insert into nba.players (player_id, first_name, last_name, position, current_team_id, is_active) "
        "values (%s,%s,%s,%s,%s,%s) on conflict (player_id) do update set first_name = excluded.first_name, "
        "last_name = excluded.last_name, position = excluded.position, current_team_id = case when excluded.is_active then excluded.current_team_id else nba.players.current_team_id end, "
        "is_active = coalesce(excluded.is_active, nba.players.is_active), updated_at = now()", rows)
    if run_id is None:
        return 0
    # Team history from the authoritative active-players list only.
    observed = N.Normalized()
    for pid, *_rest, team, _a in rows:
        observed.rows[(pid,)] = {"team_id": team}
    spec = LogSpec("nba.player_team_log", ("player_id",), ("team_id",))
    return apply_log(cur, spec, observed, run_id, now, in_scope=None)["changed"]
