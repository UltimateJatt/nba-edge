"""Opt-in integration test on a local server with CREATEDB permission."""
from uuid import uuid4
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import json
import os
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

import psycopg
import pytest

from nba_research import cli, collector, reports, eligibility
from nba_research.config import Settings
from nba_research.bdl_client import BDLClient
from nba_research.feeds import Feeds


def local_server(url):
    params = conninfo_to_dict(url)
    if (params.get("host") not in ("localhost","127.0.0.1") or "service" in params
            or params.get("hostaddr","127.0.0.1")!="127.0.0.1"):
        raise ValueError("TEST_DATABASE_URL must point to local PostgreSQL")
    return make_conninfo(url,hostaddr="127.0.0.1")


@pytest.fixture
def isolated_database():
    if "TEST_DATABASE_URL" not in list(os.environ):
        pytest.skip("needs local PostgreSQL")
    server = local_server(os.environ["TEST_DATABASE_URL"])
    name = "nba_test_" + uuid4().hex
    with psycopg.connect(server,autocommit=True) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(server,dbname=name)
        finally:
            admin.execute(sql.SQL("drop database {}").format(sql.Identifier(name)))


@pytest.mark.parametrize("url",["host=example.org", "host=localhost hostaddr=192.0.2.1",
                                "host=127.0.0.1,example.org", "dbname=test"])
def test_remote_refused(url):
    with pytest.raises(ValueError):
        local_server(url)


def test_collection(monkeypatch,isolated_database):
    url = isolated_database
    assert conninfo_to_dict(url)["dbname"].startswith("nba_test_")
    assert cli.migrate(url)
    assert not cli.migrate(url)
    now = datetime(2026,12,16,22,30,tzinfo=timezone.utc)
    teams = [dict(id=i,full_name=name,conference="East",abbreviation=name)
             for i,name in enumerate(["Alpha","Beta"],1)]
    game = dict(id=8,season=2026,home_team=teams[0],visitor_team=teams[1],
                date="2026-12-16",datetime="2026-12-17T01:00:00Z",status_state="scheduled",period=0)
    players = [dict(id=i,first_name="Test",last_name=str(i),team_id=1) for i in range(1,301)]
    prop = dict(game_id=8,player_id=1,vendor="fanduel",prop_type="points",line_value="20",
                market=dict(type="over_under",over_odds=-110,under_odds=-110))
    stat = dict(player=players[0],game=game,team=teams[1],min="29:30",period=0,starter=True)
    data = {"teams":teams,"games":[game],"active":players,"player_props":[prop],
            "player_injuries":[],"odds":[],"stats":[stat],"advanced":[stat],"lineups":[stat]}
    event = dict(id="abc",home_team="Alpha",away_team="Beta",commence_time=game["datetime"])
    books = [dict(key="fanduel",markets=[dict(key="player_points",outcomes=[
        dict(name="Over",description="Test 1",point=20,price=-115)])])]
    failures = set()

    def get(path,**kwargs):
        key = path.split("/")[-1]
        status = 500 if key in failures else 200
        if path.endswith(".pdf"):
            body = b"synthetic"
        else:
            if "the-odds-api" in path:
                payload = [event] if key=="events" else dict(id="abc",bookmakers=books)
                if key=="odds" and "paid" in failures:
                    status = 500
            else:
                payload = dict(data=data[key])
            body = json.dumps(payload).encode()
        return SimpleNamespace(status_code=status,content=body,headers={"x-requests-remaining":"900"})

    row = dict(date="12/16/2026",time="08:00",matchup="B@A",team="Alpha",name="1, Test",
               status="Probable",reason="Rest")
    monkeypatch.setattr(reports,"parse",lambda body:(now,[row,dict(row,team="Beta",name=None)]))
    original = Feeds.get
    def fixed_time(self,*args):
        rec,payload = original(self,*args)
        rec.fetched_at = now
        return rec,payload
    monkeypatch.setattr(Feeds,"get",fixed_time)
    session = SimpleNamespace(get=get)
    settings = Settings("fake-bdl-key",url,odds_key="fake-odds-key")
    monkeypatch.setattr("nba_research.feeds.requests.Session",lambda:session)

    def run(command="collect",at=now):
        return collector.run_collection(settings,"test",at,
            BDLClient(settings.bdl_api_key,session=session,max_attempts=1),
            command=command,with_odds=command=="collect",
            options=SimpleNamespace(seasons=[2026]))

    with psycopg.connect(url,autocommit=True) as conn:
        def count(table):
            return conn.execute("select count(*) from nba."+table).fetchone()[0]
        for _ in range(2):
            assert run()["status"]=="ok"
            assert count("current_prop_odds")==2
            assert count("injury_reports")==count("report_entries")==1
            assert count("report_teams")==2
        monkeypatch.setattr(cli,"load_settings",lambda:settings)
        assert cli.main(["alias","nba","Doe, Sam","1"])==0
        assert conn.execute("select player_id from nba.player_aliases").fetchone()==(1,)
        assert cli.main(["rematch-injuries"])==0
        assert conn.execute("select player_id,match_method from nba.report_entries").fetchone()==(1,"exact")
        fetched = conn.execute("select fetched_at from nba.injury_reports").fetchone()[0]
        assert not conn.execute("select * from nba.latest_report(%s)",(min(now,fetched)-timedelta(seconds=1),)).fetchall()
        assert eligibility.load(conn.cursor(),1,8,now)["eligible"]
        books.clear()
        failures.add("paid")
        assert run()["status"]=="partial"
        assert count("current_prop_odds")==2
        failures.clear()
        assert run()["status"]=="ok"
        assert conn.execute("select source from nba.current_prop_odds").fetchall()==[("bdl",)]
        game.update(status_state="final",period=5,home_team_score=115,visitor_team_score=110)
        later = now+timedelta(days=1)
        failures.add("advanced")
        assert run("stats-update",later)["status"]=="partial"
        assert count("backfill_done")==0
        failures.clear()
        # Restrict the fake schedule to its single date.
        monkeypatch.setattr("nba_research.history.days",lambda *a:[now.date()])
        for _ in range(2):
            assert run("stats-update",later)["status"]=="ok"
            assert count("box_stats")==count("advanced_stats")==count("lineups")==1
        assert conn.execute("select team_id,minutes from nba.box_stats").fetchone()==(2,29.5)
        assert conn.execute("select overtime_periods from nba.game_state_log where closed_at is null").fetchone()==(1,)

def test_stage3(isolated_database,monkeypatch,capsys):
    url = isolated_database
    cli.migrate(url)
    monkeypatch.setattr(cli,"load_settings",lambda:Settings("fake",url))
    now = datetime.now(timezone.utc)-timedelta(minutes=1)
    from zoneinfo import ZoneInfo
    day = now.astimezone(ZoneInfo("America/New_York")).date()
    with psycopg.connect(url,autocommit=True) as db:
        db.execute("""insert into nba.ingestion_runs(trigger) values('test');
            insert into nba.teams(team_id,abbreviation,full_name,is_current)
            values(1,'A','Alpha',true),(2,'B','Beta',true);
            insert into nba.players(player_id,first_name,last_name)
            select i,'Test',i::text from generate_series(1,4) i""")
        db.execute("""insert into nba.games(game_id,season,game_date,home_team_id,visitor_team_id)
            select i,2026,%s-i,1,2 from generate_series(0,10) i""",(day,))
        db.execute("""insert into nba.box_stats(game_id,player_id,team_id,minutes,observed_at,stats)
            select i,j,1,15,%s,'{"pts":22}' from generate_series(1,10) i,generate_series(1,4) j""",(now,))
        db.execute("""insert into nba.game_state_log(game_id,scheduled_tip_utc,status_state,
            first_seen_at,last_seen_at) values(0,%s,'scheduled',%s,%s)""",
            (now+timedelta(hours=3),now,now))
        db.execute("insert into nba.roster_checks values(%s)",(now,))
        db.execute("""insert into nba.player_team_log(player_id,team_id,first_seen_at,last_seen_at)
            select i,1,%s,%s from generate_series(1,4) i""",(now,now))
        db.execute("""insert into nba.injury_reports(report_at,fetched_at,url,sha256,backfilled,complete)
            values(%s,%s,'test','test',false,true)""",(now,now))
        db.execute("""insert into nba.report_teams values(1,%s,'Alpha',1,'B@A','8',true)""",(day,))
        future = now+timedelta(hours=1)
        for t in (now,future):
            db.execute("""insert into nba.api_calls(run_id,endpoint,params,fetched_at,http_status,provider)
                values(1,'/events/abc/odds','[["bookmakers","fanduel,a,b,c"]]',%s,200,'odds_api')""",(t,))
        db.execute("""insert into nba.prop_odds_log(game_id,player_id,vendor,source,prop_type,
            market_type,line,over_odds,first_seen_run_id,first_seen_at,last_seen_at)
            select 0,i,v,'odds_api','points','alternate',20,
              case when v='fanduel' then -200 else -300 end,1,
              case when i=4 then %s else %s end,%s
            from generate_series(1,4) i,unnest(array['fanduel','a','b','c']) v""",(future,now,future))
        def invoke(name,*args):
            assert cli.main([name,"--date",day.isoformat(),*args])==0
            return capsys.readouterr().out
        def replay(seconds):
            return json.loads(invoke("picks","--json","--at",
                                    (now+timedelta(seconds=seconds)).isoformat()))
        first = replay(1200)
        assert [p["player_id"] for p in first["picks"]]==[1,2,3]
        assert "game_limit" not in first["counts"]
        assert not replay(1201)["picks"]
        assert replay(3600)["counts"]["game_limit"]==1
        assert "Test 1" in invoke("picks")
        db.execute("update nba.prop_odds_log set over_odds=-201 where vendor='fanduel'")
        assert "price moved" in invoke("picks")
        db.execute("update nba.prop_odds_log set over_odds=-200 where vendor='fanduel'")
        assert "needs quote" in invoke("boost","--percent","30","--min-legs","3")
        assert "n=0" in invoke("grade")
        db.execute("update nba.box_stats set minutes=1 where player_id=1")
        assert replay(0)["picks"]==first["picks"]
        assert "dropped" in invoke("picks")
        db.execute("update nba.box_stats set minutes=15 where player_id=1")
        assert "good" in invoke("boost","--percent","30","--min-legs","3","--game","0","--quote","300")
        db.execute("update nba.game_state_log set status_state='final' where game_id=0")
        db.execute("""insert into nba.box_stats(game_id,player_id,team_id,minutes,stats)
            values(0,1,1,30,'{"pts":25}'),(0,2,1,30,'{"pts":20}')""")
        for _ in range(2):
            assert "hit rate 100.0%" in invoke("grade")
            assert db.execute("select count(*) from nba.pick_results where result='win'").fetchone()[0]>0
