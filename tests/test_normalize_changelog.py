from decimal import Decimal

from nba_research import normalize as N
from nba_research.changelog import diff, scope_by_first


def prop(pid=1, line="16.5", over=-110, under=-110, ts="2026-10-20T20:00:00Z", vendor="fanduel",
         mtype="over_under", ptype="points", gid=10):
    market = {"type": mtype, "over_odds": over, "under_odds": under} if mtype == "over_under" else {"type": mtype, "odds": over}
    return {"game_id": gid, "player_id": pid, "vendor": vendor, "prop_type": ptype,
            "line_value": line, "market": market, "updated_at": ts}


# ---------------------------------------------------------------- normalisation
def test_props_filtered_by_vendor_and_keyed_by_line():
    n = N.normalize_props([prop(), prop(vendor="draftkings"), prop(line="17.5")], {"fanduel"})
    assert set(n.rows) == {(10, 1, "fanduel", "points", "over_under", Decimal("16.5")),
                           (10, 1, "fanduel", "points", "over_under", Decimal("17.5"))}


def test_duplicate_api_record_keeps_newest_and_flags():
    n = N.normalize_props([prop(over=-120, ts="2026-10-20T20:05:00Z"), prop(over=-110, ts="2026-10-20T20:00:00Z")])
    (values,) = n.rows.values()
    assert values["over_odds"] == -120
    assert [i["code"] for i in n.issues] == ["duplicate_record"]


def test_impossible_prices_and_lines_rejected():
    n = N.normalize_props([prop(over=-50), prop(pid=2, line="-1"), prop(pid=3, line="abc"), prop(pid=4, line="250")])
    assert n.rows == {}
    assert sorted(i["code"] for i in n.issues) == ["prop_implausible_line", "prop_implausible_line",
                                                   "prop_impossible_price", "prop_missing_fields"]


def test_integer_line_kept_for_push_handling():
    n = N.normalize_props([prop(line="20")])
    assert list(n.rows)[0][5] == Decimal("20")


def test_milestone_market():
    n = N.normalize_props([prop(mtype="milestone", line="25", over=+250)])
    (v,) = n.rows.values()
    assert v == {"over_odds": None, "under_odds": None, "milestone_odds": 250}


def test_injury_conflicting_status_flagged():
    recs = [{"player": {"id": 7, "team_id": 1}, "status": "Out", "return_date": "2026-10-21", "description": "x"},
            {"player": {"id": 7, "team_id": 1}, "status": "Day-To-Day", "return_date": None, "description": "y"}]
    n = N.normalize_injuries(recs)
    assert "injury_conflicting_status" in [i["code"] for i in n.issues]


def test_game_odds_spread_mismatch_and_bad_total():
    rec = {"game_id": 1, "vendor": "fanduel", "spread_home_value": "1.5", "spread_away_value": "-2.5",
           "spread_home_odds": -110, "spread_away_odds": -110, "moneyline_home_odds": 100, "moneyline_away_odds": -118,
           "total_value": "22.5", "total_over_odds": -110, "total_under_odds": -110, "updated_at": None}
    n = N.normalize_game_odds([rec])
    codes = {i["code"] for i in n.issues}
    assert {"odds_spread_mismatch", "odds_implausible_total"} <= codes
    assert n.rows[(1, "fanduel")]["total_line"] is None


def test_game_postponed_and_tip_parsed():
    g = {"id": 5, "date": "2026-10-20", "season": 2026, "datetime": "2026-10-20T23:00:00.000Z",
         "status": "x", "status_state": "scheduled", "period": 0, "postponed": True,
         "home_team": {"id": 1}, "visitor_team": {"id": 2}, "home_team_score": 0, "visitor_team_score": 0}
    games, state = N.normalize_games([g])
    assert state.rows[(5,)]["postponed"] is True
    assert state.rows[(5,)]["scheduled_tip_utc"].isoformat() == "2026-10-20T23:00:00+00:00"


# ---------------------------------------------------------------- change log
def test_diff_unchanged_changed_new_removed():
    open_rows = {("a",): (1, {"x": Decimal("1.50")}), ("b",): (2, {"x": 2}), ("c",): (3, {"x": 3})}
    observed = {("a",): {"x": Decimal("1.5")}, ("b",): {"x": 5}, ("d",): {"x": 4}}
    d = diff(open_rows, observed)
    assert d.unchanged == [(1, ("a",))]
    assert sorted(d.inserts) == [("b",), ("d",)]
    assert sorted(d.closes) == [(2, "changed"), (3, "removed")]


def test_partial_outage_never_reads_as_removal():
    # game 11's props fetch failed this run: its open rows must stay open.
    open_rows = {(10, 1): (1, {"v": 1}), (11, 1): (2, {"v": 1})}
    d = diff(open_rows, {(10, 1): {"v": 1}}, in_scope=scope_by_first([10]))
    assert d.closes == []


def test_late_scratch_closes_injury_row_and_opens_new():
    open_rows = {(7,): (1, {"status": "Day-To-Day"})}
    d = diff(open_rows, {(7,): {"status": "Out"}})
    assert d.closes == [(1, "changed")] and d.inserts == [(7,)]


def test_duplicate_identical_response_is_idempotent():
    open_rows = {(7,): (1, {"status": "Out"})}
    d1 = diff(open_rows, {(7,): {"status": "Out"}})
    d2 = diff(open_rows, {(7,): {"status": "Out"}})
    assert d1.inserts == d2.inserts == [] and d1.closes == d2.closes == []
