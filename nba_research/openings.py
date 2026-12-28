"""Opening prices for finished games (BallDontLie keeps 2025-26 onward). Resumable per game."""
from __future__ import annotations

from . import normalize as N

PROP_COLS = ("over_odds", "under_odds", "milestone_odds")
GAME_COLS = ("spread_home_line", "spread_home_odds", "spread_away_line", "spread_away_odds", "ml_home_odds",
             "ml_away_odds", "total_line", "total_over_odds", "total_under_odds")


def _opened(records: list[dict]) -> list[dict]:
    return [{**r, "updated_at": r.get("opened_at")} for r in records]


def pending(cur) -> list[int]:
    return [r[0] for r in cur.execute(
        "select g.game_id from nba.games g join nba.game_state_log s on s.game_id = g.game_id and s.closed_at is null "
        "left join nba.openings_done d on d.game_id = g.game_id "
        "where g.season >= 2025 and s.status_state = 'final' and d.game_id is null order by g.game_date")]


def load(cur, client, audit, game_id: int) -> dict:
    raw = client.get_all("/nba/v2/odds/player_props/opening", [("game_id", str(game_id))])
    if any(r.get("game_id") != game_id for r in raw):
        raise ValueError("opening props for the wrong game")
    props = N.normalize_props(_opened(raw))
    games = N.normalize_game_odds(_opened(client.get_all("/nba/v2/odds/opening", [("game_ids[]", str(game_id))])))
    audit.add(i for i in props.issues + games.issues if i["severity"] == "critical")
    for table, cols, norm in (("opening_props", PROP_COLS, props), ("opening_game_odds", GAME_COLS, games)):
        rows = [(*k, *(v[c] for c in cols), norm.source_ts.get(k)) for k, v in norm.rows.items() if k[0] == game_id]
        if rows:
            cur.executemany(f"insert into nba.{table} values ({','.join(['%s'] * len(rows[0]))}) on conflict do nothing", rows)
    cur.execute("insert into nba.openings_done values (%s, %s) on conflict do nothing", (game_id, len(props.rows)))
    return {"props": len(props.rows), "books": len(games.rows)}
