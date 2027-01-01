from datetime import datetime, timedelta

import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from nba_research import cli
from nba_research.picks import store
from test_database import isolated_database


@pytest.fixture
def app(isolated_database, monkeypatch):
    cli.migrate(isolated_database)
    monkeypatch.setenv("APP_PASSCODE", "test-only")
    monkeypatch.setenv("DATABASE_URL", isolated_database)
    at = AppTest.from_file("../streamlit_app.py", default_timeout=20)
    at.secrets["DATABASE_URL"] = isolated_database
    at.secrets["APP_PASSCODE"] = "test-only"
    return at.run()


def login(app, code="test-only"):
    app.text_input[0].input(code)
    app.button[0].click().run()
    assert not app.exception


def test_login(app):
    assert not app.radio
    login(app, "wrong")
    assert app.error and not app.radio
    for _ in range(4):
        login(app, "wrong")
    login(app)
    assert app.warning and not app.radio


def test_dashboard(app, isolated_database, monkeypatch):
    stamp = datetime.now(store.ET) - timedelta(seconds=1)
    tip = stamp + timedelta(hours=1)
    with psycopg.connect(isolated_database) as db:
        cur = db.cursor()
        cur.execute("""insert into nba.games(game_id,season,game_date,home_team_id,visitor_team_id)
            values(1,2026,%s,1,2),(2,2026,%s,3,4)""", (stamp.date(),stamp.date()))
        cur.execute("""insert into nba.game_state_log(game_id,scheduled_tip_utc,status_state,
            first_seen_at,last_seen_at) values(1,%s,'scheduled',%s,%s),(2,%s,'scheduled',%s,%s)""",
            (tip,stamp,stamp,tip,stamp,stamp))
        legs = [dict(player_id=i, name=f"Player {i}", game=1 if i<4 else 2, market="points", side="Over",
                     line=10, decimal=1.5, chance=.7, ev=.05, odds=-200, tip=tip.isoformat(),
                     trend=dict(games=10,hits=2,average=8,label="cold"),
                     swing=dict(cv=.3,label="steady",fouls=2,minutes_sd=3), cautions=["cold_last_10"],
                     confirmed=stamp.isoformat()) for i in range(1,5)]
        monkeypatch.setattr(store, "snapshot", lambda *a: (legs,legs,{},{}))
        store.run(cur,stamp.date(),stamp,False)
    login(app)
    assert not app.error
    assert sum("Last 10: over 2 of 10" in c.value for c in app.caption) == 4
    assert any("Cold" in c.value for c in app.markdown)
    assert sum("Best in game" in c.value for c in app.markdown) == 2
    assert sum("Steady" in c.value for c in app.markdown) == 4
    assert sum("swing 30%" in c.value for c in app.caption) == 4
    assert len(app.checkbox) == 2
    for box in app.checkbox:
        box.check()
    app.run()
    assert any("2 legs · about +125" in c.value for c in app.markdown)
    for page in ("Parlays","Injuries","Players","Results","Status"):
        app.radio[0].set_value(page).run()
        assert not app.error and not app.exception, page
        if page == "Parlays":
            next(b for b in app.button if b.label == "Rank games").click().run()
            assert any("quote" in n.label for n in app.number_input), [x.value for x in [*app.error,*app.warning,*app.subheader]]
            next(n for n in app.number_input if "quote" in n.label).set_value(400).run()
            assert not app.error and not app.exception
            next(b for b in app.button if b.label.startswith("I placed")).click().run()
            assert not app.error and any("Recorded" in x.value for x in app.info)
            next(b for b in app.button if b.label.startswith("Remove this")).click().run()
            assert any("removed" in x.value for x in app.info)


def test_missing_automation(app, isolated_database):
    with psycopg.connect(isolated_database) as db:
        db.execute("drop function if exists nba.dispatch(boolean)")
        db.execute("drop table if exists nba.auto_runs cascade")
    login(app)
    app.radio[0].set_value("Status").run()
    assert app.info[0].value == "Automatic runs not set up yet"
    app.button[0].click().run()
    assert "setup is not finished" in app.warning[0].value
    with psycopg.connect(isolated_database) as db:
        db.execute("create function nba.dispatch(boolean) returns bigint language sql as 'select 1::bigint'")
    app.button[0].click().run()
    assert app.success[0].value == "Refresh requested."
    app.button[0].click().run()
    assert "10 minutes" in app.warning[0].value


def test_combine_groups(app, monkeypatch):
    from nba_research.web import data
    groups = [dict(title=t, rows=[dict(label=l, n=1, wins=1, hit=1, chance=.7, units=.5, few=True) for l in ls])
              for t, ls in (("Bet type", ["Points", "Assists"]), ("Best in game", ["Best in game", "Other picks"]),
                            ("Steady or swingy", ["Steady", "Swingy"]))]
    pick = lambda b, s, w: dict(labels={"Bet type": "Points", "Best in game": b, "Steady or swingy": s},
                                win=w, chance=.7, units=.5 if w else -1)
    labelled = [pick("Best in game", "Steady", True), pick("Best in game", "Steady", False),
                pick("Other picks", "Swingy", True)]
    monkeypatch.setattr(data, "results", lambda cur: dict(real=data.summary([]), bets=[], paper={},
        picks=dict(n=3, few=True, hit=2/3, chance=.7), groups=groups, labelled=labelled))
    login(app)
    app.radio[0].set_value("Results").run()
    assert not app.exception
    first, second = app.selectbox
    assert first.value == "Best in game" and "Best in game" not in second.options
    second.set_value("Steady or swingy").run()
    table = app.dataframe[-1].value
    assert list(table["Steady or swingy"]) == ["Steady", "Swingy"] and list(table["Picks"]) == [2, 1]
    assert list(table["Hit rate"])[0] == "50.0%"
