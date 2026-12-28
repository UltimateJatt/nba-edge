"""A shared surname must never be enough to call two people the same player."""
from nba_research.official import identify

CURRY = {115: (10, "Stephen Curry")}
HYLAND = {7: (18, "Nah'Shon Hyland")}
SHIN = "Injury/Illness - Right Shin / Tibia Contusion"


def test_seth_curry_is_not_stephen_curry():
    ids, method = identify("Curry, Seth", 10, CURRY, {}, None, "Injury/Illness - Left Knee Soreness",
                           {115: "Injury/Illness - Right Elbow Inflammation (GSW@IND)"})
    assert ids == [115] and method is None          # kept as a candidate only
    assert identify("Curry, Seth", 10, CURRY, {}, None, "Rest", {})[1] is None


def test_nickname_needs_the_same_injury_from_a_second_source():
    assert identify("Hyland, Bones", 18, HYLAND, {}, None, SHIN,
                    {7: SHIN + " (2026-12-16, LAL@MIN)."}) == ([7], "surname_only")
    assert identify("Hyland, Bones", 18, HYLAND, {}, None, "G League - Two-Way",
                    {7: "G League - Two-Way (LAL@MIN)."})[1] is None


def test_historical_reports_never_use_surname_alone():
    history = ({10: CURRY}, {"stephencurry": [115]})
    assert identify("Curry, Seth", 10, {}, {}, history)[1] is None


def test_alias_wins():
    assert identify("Hyland, Bones", 18, HYLAND, {"Hyland, Bones": 7}, None) == ([7], "alias")
