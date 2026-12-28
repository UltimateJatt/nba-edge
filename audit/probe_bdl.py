"""Probe BallDontLie NBA endpoints with the configured key and record what comes back.

Writes raw responses to audit/samples/ (git-ignored: provider data, licensing) and a
structural summary to audit/probe_summary.json. Never prints or stores the API key.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://api.balldontlie.io"
HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"


def load_key() -> str:
    key = os.environ.get("BALLDONTLIE_API_KEY")
    if not key and sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            key, _ = winreg.QueryValueEx(k, "BALLDONTLIE_API_KEY")
    if not key:
        sys.exit("BALLDONTLIE_API_KEY is not set")
    return key


KEY = load_key()


def get(path: str, params: list[tuple[str, str]] | None = None) -> dict:
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": KEY, "User-Agent": "nba-pregame-audit/0.1"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, headers, body = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        status, headers, body = e.code, dict(e.headers), e.read()
    except Exception as e:  # network failure
        return {"url": url, "status": None, "error": repr(e)}
    ms = round((time.monotonic() - t0) * 1000)
    try:
        payload = json.loads(body)
    except ValueError:
        payload = {"_non_json": body[:500].decode("utf-8", "replace")}
    return {"url": url, "status": status, "ms": ms, "headers": headers, "payload": payload}


def describe(res: dict) -> dict:
    p = res.get("payload")
    out = {
        "url": res["url"],
        "status": res.get("status"),
        "ms": res.get("ms"),
        "error": res.get("error"),
        "rate_headers": {k: v for k, v in (res.get("headers") or {}).items() if "rate" in k.lower() or "retry" in k.lower()},
    }
    if isinstance(p, dict):
        out["top_keys"] = list(p.keys())
        data = p.get("data")
        if isinstance(data, list):
            out["n"] = len(data)
            if data and isinstance(data[0], dict):
                out["record_keys"] = list(data[0].keys())
                out["first"] = data[0]
        elif isinstance(data, dict):
            out["record_keys"] = list(data.keys())
            out["first"] = data
        if "meta" in p:
            out["meta"] = p["meta"]
        if res.get("status") != 200:
            out["body"] = p
    return out


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).astimezone().date()
    upcoming = [(today + timedelta(days=i)).isoformat() for i in range(0, 4)]
    summary: dict[str, dict] = {}

    def run(name: str, path: str, params=None) -> dict:
        res = get(path, params)
        (SAMPLES / f"{name}.json").write_text(json.dumps(res.get("payload"), indent=2), encoding="utf-8")
        summary[name] = describe(res)
        print(f"{name:32s} {res.get('status')}  {summary[name].get('n', '')}")
        time.sleep(0.15)
        return res

    run("teams", "/v1/teams")
    run("players", "/v1/players", [("per_page", "3"), ("search", "james")])
    run("players_active", "/v1/players/active", [("per_page", "3")])

    up = run("games_upcoming", "/v1/games", [("dates[]", d) for d in upcoming] + [("per_page", "100")])
    hist = run("games_last_season_end", "/v1/games", [("dates[]", "2026-04-10"), ("per_page", "100")])
    run("games_2015", "/v1/games", [("seasons[]", "2015"), ("per_page", "2")])

    up_games = (up.get("payload") or {}).get("data") or []
    past_games = (hist.get("payload") or {}).get("data") or []
    up_id = str(up_games[0]["id"]) if up_games else None
    past_id = str(past_games[0]["id"]) if past_games else None
    summary["_ids"] = {"upcoming_game_id": up_id, "past_game_id": past_id, "upcoming_dates": upcoming}

    run("stats_past_date", "/v1/stats", [("dates[]", "2026-04-10"), ("per_page", "3")])
    run("season_avg_general_base", "/v1/season_averages/general", [("season", "2025"), ("season_type", "regular"), ("type", "base"), ("per_page", "2")])
    run("season_avg_general_advanced", "/v1/season_averages/general", [("season", "2025"), ("season_type", "regular"), ("type", "advanced"), ("per_page", "2")])
    run("team_season_avg_general", "/nba/v1/team_season_averages/general", [("season", "2025"), ("season_type", "regular"), ("type", "base"), ("per_page", "2")])
    run("advanced_v1", "/nba/v1/stats/advanced", [("dates[]", "2026-04-10"), ("per_page", "2")])
    run("advanced_v2", "/nba/v2/stats/advanced", [("dates[]", "2026-04-10"), ("per_page", "2")])
    run("box_scores_past", "/v1/box_scores", [("date", "2026-04-10")])
    run("box_scores_live", "/v1/box_scores/live")
    run("injuries", "/v1/player_injuries", [("per_page", "100")])
    run("standings", "/v1/standings", [("season", "2025")])

    if past_id:
        run("lineups_past", "/v1/lineups", [("game_ids[]", past_id)])
        run("plays_past", "/v1/plays", [("game_id", past_id)])
        run("odds_opening_past", "/nba/v2/odds/opening", [("game_ids[]", past_id)])
        run("props_opening_past", "/nba/v2/odds/player_props/opening", [("game_id", past_id)])
        run("props_live_past_game", "/v2/odds/player_props", [("game_id", past_id)])
    run("odds_past_date", "/v2/odds", [("dates[]", "2026-04-10"), ("per_page", "100")])
    run("odds_upcoming", "/v2/odds", [("dates[]", d) for d in upcoming] + [("per_page", "100")])
    if up_id:
        run("props_upcoming", "/v2/odds/player_props", [("game_id", up_id)])
        run("props_upcoming_fanduel", "/v2/odds/player_props", [("game_id", up_id), ("vendors[]", "fanduel")])
        run("lineups_upcoming", "/v1/lineups", [("game_ids[]", up_id)])

    summary["_probed_at_utc"] = {"value": datetime.now(timezone.utc).isoformat()}
    (HERE / "probe_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
