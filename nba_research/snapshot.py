"""Export model inputs from Postgres to data/snapshot/*.parquet (git-ignored).

    python -m nba_research.snapshot
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import psycopg

from .config import load_settings

OUT = Path(__file__).resolve().parent.parent / "data" / "snapshot"
QUERIES = {
    "games": "select * from nba.games",
    "game_state": "select distinct on (game_id) * from nba.game_state_log order by game_id, first_seen_at desc, id desc",
    "players": "select * from nba.players",
    "teams": "select * from nba.teams where is_current",
    "box_stats": "select game_id, player_id, team_id, minutes, dnp, stats::text stats from nba.box_stats",
    "advanced_stats": "select game_id, player_id, team_id, stats::text stats from nba.advanced_stats",
    "lineups": "select * from nba.lineups",
    "injury_reports": "select * from nba.injury_reports",
    "report_teams": "select * from nba.report_teams",
    "report_entries": "select * from nba.report_entries",
    "opening_props": "select * from nba.opening_props",
    "opening_game_odds": "select * from nba.opening_game_odds",
}
DECIMALS = {"minutes", "line", "spread_home_line", "spread_away_line", "total_line"}


def export(url: str, out: Path = OUT) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    with psycopg.connect(url) as conn:
        conn.execute("set time zone 'UTC'")
        for name, sql in QUERIES.items():
            cur = conn.execute(sql)
            df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
            for c in DECIMALS & set(df.columns):
                df[c] = df[c].astype(float)
            tmp = out / f"{name}.tmp"
            df.to_parquet(tmp, index=False)
            tmp.replace(out / f"{name}.parquet")      # never leave a half-written table
            counts[name] = len(df)
    return counts


if __name__ == "__main__":
    print(export(load_settings().database_url))
