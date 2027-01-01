from datetime import datetime,timedelta
from threading import Event
from time import sleep

import psycopg
import pytest

from test_database import isolated_database
from nba_research import cli, config
from nba_research.web import create_app, data
from nba_research.picks import store,rules

T = datetime(2026,12,16,16,tzinfo=store.ET)
ORIGIN = {"Origin":"http://localhost"}


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.setattr(config,"_env",lambda k: None)


def test_security(monkeypatch):
    c = create_app("unused").test_client()
    assert c.get("/api/refresh",base_url="http://other.test").status_code==403
    assert c.post("/api/refresh",json={}).status_code==403
    assert c.post("/api/refresh",headers=ORIGIN).status_code==415
    assert c.post("/api/refresh",headers={"Origin":"https://localhost"},json={}).status_code==403
    monkeypatch.setattr(config,"_env",lambda k:"test-only" if k=="APP_PASSCODE" else None)
    clock = [T]
    c = create_app("unused",lambda:clock[0]).test_client()
    assert c.get("/api/refresh").status_code==401
    def login(value):
        return c.post("/api/login",base_url="https://localhost",headers={"Origin":"https://localhost"},
                      json={"passcode":value})
    for _ in range(5):
        assert login("bad").status_code==401
    assert login("test-only").status_code==429
    clock[0]+=timedelta(minutes=15)
    cookie = login("test-only").headers["Set-Cookie"]
    assert all(word in cookie for word in ("HttpOnly","SameSite=Strict","Secure","Expires"))
    assert c.get("/api/refresh",base_url="https://localhost").status_code==200


def test_lock(isolated_database):
    cli.migrate(isolated_database)
    gate = Event()
    def job(name):
        gate.wait(5)
        return dict(status="partial",failed_steps=["odds"],odds={"fetched":[]})
    c = create_app(isolated_database,lambda:T,job).test_client()
    assert c.post("/api/refresh",json={},headers=ORIGIN).status_code==202
    assert c.post("/api/results",json={},headers=ORIGIN).status_code==409
    gate.set()
    for _ in range(200):
        if c.get("/api/refresh").json["state"]=="failed":
            break
        sleep(.02)
    else:
        pytest.fail("job did not fail")
    assert c.get("/api/slate").json["run_id"] is None


def test_night(isolated_database,monkeypatch):
    url = isolated_database
    cli.migrate(url)
    clock = [T]
    c = create_app(url,lambda:clock[0]).test_client()
    def post(path="boost",**kw):
        return c.post("/api/"+path,json=dict(percent=30,min_legs=3,max_bet=9,game=1,
                      quote=400,run_id=2,**kw),headers=ORIGIN)
    with psycopg.connect(url,autocommit=True) as db:
        cur = db.cursor()
        cur.execute("""insert into nba.games(game_id,season,game_date,home_team_id,visitor_team_id)
            select i,2026,'2026-12-16',1,2 from generate_series(1,3)i""")
        cur.execute("""insert into nba.game_state_log(game_id,scheduled_tip_utc,status_state,
            first_seen_at,last_seen_at) select i,%s,'scheduled',%s,%s from generate_series(1,3)i""",
            (T+timedelta(hours=1),T,T))
        cur.execute("insert into nba.players(player_id,first_name,last_name) values(1,'Test','Player')")
        legs = [dict(player_id=i,game=g,market="points",side="Over",line=10,decimal=1.5,
                     chance=.7,ev=.05,odds=-200,tip=(T+timedelta(hours=1)).isoformat(),
                     confirmed=T.isoformat()) for i,g in enumerate([1,2,3,1,1],1)]
        def run(t,rows):
            monkeypatch.setattr(store,"snapshot",lambda *a:(rows,legs,{},{}))
            store.run(cur,T.date(),t,False)
        run(T,legs[:1])
        run(T+timedelta(minutes=10),legs[:3])
        clock[0]=T+timedelta(minutes=19)
        assert c.get("/api/slate").json["credits"]==45
        assert c.get("/api/injuries").status_code==200
        assert c.get("/api/players?q=Test").json["players"]
        assert c.get("/api/players/1").status_code==200
        assert post().json["options"][0]["stake"]==6
        terms = dict(game=1,percent=30,min_legs=3,max_bet=4)
        for patch in (dict(percent=True),dict(min_legs=7),dict(quote=90),dict(max_bet=-1)):
            assert c.post("/api/boost",headers=ORIGIN,json=terms|patch).status_code==400
        for patch,amount in (({},0),({"quote":100},0),({"quote":400},4)):
            assert c.post("/api/boost",headers=ORIGIN,json=terms|patch).json["options"][0]["stake"]==amount
        assert cur.execute("select count(*) from nba.pick_runs").fetchone()==(2,)
        assert not post("bets",stake=18).json["warning"]
        assert post().json["options"][0]["stake"]==2
        assert post("bets",stake=3).json["warning"]
        assert post().json["options"][0]["stake"]==0
        clock[0]=T+timedelta(minutes=21)
        assert post().status_code==409
        cur.execute("update nba.game_state_log set status_state='final'")
        clock[0]=T+timedelta(minutes=19)
        assert post().status_code==409
        cur.execute("update nba.game_state_log set postponed=true where game_id=3")
        cur.execute("""insert into nba.box_stats(game_id,player_id,team_id,minutes,stats)
            select g,i,1,30,'{"pts":20}' from generate_series(1,2) g,generate_series(1,5) i""")
        run(T+timedelta(hours=2),[])
        store.grade(cur,T.date())
        result = c.get("/api/results").json
        assert result["real"]["staked"]==21
        assert result["paper"]["3-leg"]["staked"]==5
        assert result["paper"]["3-leg"]["profit"]==6.25
        assert result["picks"]["n"]==2
        groups = {g["title"]:{r["label"]:r for r in g["rows"]} for g in result["groups"]}
        assert groups["Bet type"]["Points"]["n"]==2 and groups["Bet type"]["Points"]["units"]==1
        assert groups["Odds range"]["-200 to -249"]["wins"]==2
        assert groups["Best in game"]["Best in game"]["n"]==2
        assert list(groups["Last 10 record"])==["Fewer than 10 games"]
        assert list(groups["Steady or swingy"])==["Fewer than 15 games"]
        assert list(groups["Minutes steadiness"])==["Fewer than 10 games"]
        both = data.cross(result["groups"],result["labelled"],"Best in game","Bet type")
        assert [(r["first"],r["second"],r["n"]) for r in both]==[("Best in game","Points",2)]
        assert data.cross(result["groups"],result["labelled"],"Best in game","Last 10 record")==[]
        assert c.delete("/api/bets/1",headers=ORIGIN,json={}).status_code==200
        assert c.get("/api/results").json["real"]["staked"]==3
        assert cur.execute("select count(*) from nba.bets").fetchone()==(2,)

def test_partial_then_grade(isolated_database):
    url = isolated_database
    cli.migrate(url)
    def job(name):
        if name=="refresh":
            return dict(status="partial",failed_steps=["injuries"],odds={"fetched":[0]})
        return dict(status="ok")
    c = create_app(url,lambda:T,job).test_client()
    for path in ("refresh","results"):
        assert c.post("/api/"+path,json={},headers=ORIGIN).status_code==202
        for _ in range(200):
            state = c.get("/api/refresh").json
            if state["state"]!="running":
                break
            sleep(.02)
        assert state["state"]=="done"
        assert ("Partial" in state["message"])==(path=="refresh")
        assert c.get("/api/slate").json["run_id"]==1


def test_postponement_load(monkeypatch):
    from nba_research import history,collector
    from types import SimpleNamespace
    def games(cur,client,rid,t,audit,ctx,dates):
        game = dict(status_state="final",home_score=100,visitor_score=90,season=2026,postponed=False)
        ctx["games"] = {1:game,2:dict(game,postponed=True,status_state="scheduled")}
    loaded = {}
    monkeypatch.setattr(collector,"_games",games)
    monkeypatch.setattr(history,"upsert",lambda cur,client,table,path,ids:loaded.update({table:list(ids)}))
    audit = SimpleNamespace(run_id=1,issues=[])
    history.load(None,None,None,audit,T,T.date(),"stats-update",None)
    assert loaded==dict(box_stats=[1],advanced_stats=[1],lineups=[1])


def test_tailscale_serve_origin(monkeypatch):
    monkeypatch.setattr(config,"_env",lambda k:"long-enough-code" if k=="APP_PASSCODE" else None)
    app = create_app("postgresql://unused")
    c = app.test_client()
    host = "pc.tail1234.ts.net"
    ok = c.post("/api/login",base_url="http://"+host,headers={"Origin":"https://"+host},json={"passcode":"long-enough-code"})
    assert ok.status_code==200 and "Secure" in ok.headers["Set-Cookie"], ok.get_json()
    for h,o in [("pc.example.com","https://pc.example.com"),(host,"https://evil.ts.net"),(host,"http://"+host+":1")]:
        assert c.post("/api/login",base_url="http://"+h,headers={"Origin":o},json={}).status_code==403
    far = c.post("/api/login",base_url="http://"+host,headers={"Origin":"https://"+host},json={},
                 environ_base={"REMOTE_ADDR":"100.64.0.5"})
    assert far.status_code==403


def test_no_prices_keeps_previous_picks(isolated_database):
    url = isolated_database
    cli.migrate(url)
    job = lambda name: dict(status="ok",odds={"fetched":[]})
    c = create_app(url,lambda:T,job).test_client()
    assert c.post("/api/refresh",json={},headers=ORIGIN).status_code==202
    for _ in range(200):
        state = c.get("/api/refresh").json
        if state["state"]!="running":
            break
        sleep(.02)
    assert state["state"]=="failed" and "Kept the previous picks" in state["message"]


def test_cross_groups():
    from nba_research.web import data
    groups = [dict(title="A",rows=[dict(label="x"),dict(label="y")]),
              dict(title="B",rows=[dict(label="p"),dict(label="q"),dict(label="Fewer than 15 games")])]
    pick = lambda a,b,w: dict(labels=dict(A=a,B=b),win=w,chance=.7,units=.5 if w else -1)
    rows = data.cross(groups,[pick("y","q",True),pick("x","q",False),pick("x","p",True),
                              pick("x","q",True),pick("y","Fewer than 15 games",True)],"A","B")
    assert [(r["first"],r["second"],r["n"],r["wins"]) for r in rows]==[("x","p",1,1),("x","q",2,1),("y","q",1,1)]
    assert rows[1]["units"]==-.5 and rows[1]["hit"]==.5 and rows[1]["few"]


def test_result_groups():
    from nba_research.web import data
    assert [data.band(x) for x in (-120,-150,-199,-200,-299,-300,-450)]==[
        "-149 or longer","-150 to -199","-150 to -199","-200 to -249","-250 to -299","-300 or shorter","-300 or shorter"]
    assert [data.trend(dict(games=10,hits=h)) for h in (10,7,5,3,0)]==data.TRENDS[:5]
    assert data.trend(None)==data.TRENDS[-1]
    assert [data.chance(c) for c in (.70,.695,.66,.60,.55)]==[*data.CHANCES[:1],*data.CHANCES]
