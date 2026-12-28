from types import SimpleNamespace

import pytest

from nba_research import openings


def client(game_id):
    row = dict(game_id=game_id, player_id=1, vendor="fanduel", prop_type="points", line_value="20.5",
               market=dict(type="over_under", over_odds=-110, under_odds=-110), opened_at="2026-04-10T20:00:00Z")
    return SimpleNamespace(get_all=lambda path, params: [row] if "player_props" in path else [])


class Cur:
    def __init__(self): self.many, self.one = [], []
    def executemany(self, sql, rows): self.many.append((sql, rows))
    def execute(self, sql, args=()): self.one.append((sql, args))


def test_opening_price_and_time_are_stored():
    cur = Cur()
    assert openings.load(cur, client(8), SimpleNamespace(add=list), 8) == {"props": 1, "books": 0}
    row = cur.many[0][1][0]
    assert row[:5] == (8, 1, "fanduel", "points", "over_under") and row[-1].year == 2026
    assert cur.one[-1][1] == (8, 1)


def test_wrong_game_is_refused():
    with pytest.raises(ValueError):
        openings.load(Cur(), client(9), SimpleNamespace(add=list), 8)
