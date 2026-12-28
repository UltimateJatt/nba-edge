from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from decimal import Decimal

import pytest
import requests

from nba_research import reports, odds, history, eligibility, official
from nba_research.bdl_client import BDLClient, BDLError, CallRecord
from nba_research.feeds import Feeds, EVENTS
from nba_research.matching import candidates
from nba_research.config import Settings

NOW = datetime(2026,12,16,22,30,tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def test_names():
    roster = {1:(1,"Andr\u00e9 O'Neal Jr."),2:(2,"Fred O'Neal"),3:(3,"Andre Oneal")}
    assert candidates("ONealJr.,Andre",roster,[1,2]) == [1]
    assert candidates("O'Neal",roster,[1,2]) == []
    roster[1] = (4,"Andre Oneal")
    assert not candidates("Andre Oneal",roster,[1,2])
    for suffix in ("Jr","Sr","II","III","IV"):
        assert candidates("Andre Oneal "+suffix,roster,[3,4])==[1,3]


def event(i=1):
    return dict(id=str(i),home_team="H",away_team="A",commence_time=(NOW+i*HOUR).isoformat())


def game(i=1):
    return dict(home_team_id=1,visitor_team_id=2,scheduled_tip_utc=NOW+i*HOUR,
                status_state="scheduled",postponed=False)


def test_event():
    teams = {"h":1,"a":2}
    assert odds.match_event(event(7),{1:game()},teams)==1
    assert odds.match_event(event(8),{1:game()},teams) is None
    assert odds.match_event(event(),{1:game()},dict(h=2,a=1)) is None
    assert odds.match_event(event(),{1:game(),2:game()},teams) is None


def payload():
    return {"bookmakers":[dict(key=b,markets=[dict(key=k,last_update=NOW.isoformat(),
        outcomes=[dict(name=s,description="A Player",point=20,price=-110) for s in ("Over","Under")])
        for k in ("player_points","player_points_alternate")]) for b in ("fanduel","betmgm")]}


def test_lines():
    books = Settings(None,None).bookmakers
    n,m = odds.normalize(payload(),1,{1:(1,"A Player")},[1,2],books)
    assert len(n.rows)==4 and len(odds.MARKETS)==15
    assert "player_threes_alternate" not in odds.MARKETS
    for k,v in n.rows.items():
        assert k[-1]==("US-proxy" if k[2]=="fanduel" else "US")
        assert k[-2]==20 and v["over_odds"]==v["under_odds"]==-110
        assert n.source_ts[k]==NOW
    n,m = odds.normalize(payload(),1,{},[1,2],books)
    assert not n.rows and m=={"A Player":[]}


@pytest.mark.parametrize("remaining,maximum,count",[(514,300,0),(None,300,0),(515,300,1),(900,29,1)])
def test_budget(monkeypatch,remaining,maximum,count):
    from nba_research import collector
    issues, writes = [], []
    monkeypatch.setattr(odds,"aliases_for",lambda *a:{})
    monkeypatch.setattr(odds,"directory",lambda c:({"h":1,"a":2},{}))
    monkeypatch.setattr(odds,"save_matches",lambda *a:None)
    monkeypatch.setattr(collector,"apply_log",lambda *a:writes.extend(a[-1]))
    rec = SimpleNamespace(requests_remaining=remaining,requests_last=15,fetched_at=NOW)
    def get(path,*args):
        if path==EVENTS:
            return rec,[event(),event(15)]
        return SimpleNamespace(requests_remaining=remaining-15,requests_last=15,fetched_at=NOW),payload()
    audit = SimpleNamespace(add=issues.extend,run_id=1)
    odds.collect(None,SimpleNamespace(get=get),audit,NOW,Settings(None,None,maximum=maximum),
                 {1:game(),2:game(15)})
    assert len(writes)==count and issues[-1]["detail"]["skipped"]==[1,2][count:]
    with pytest.raises(ValueError):
        odds.collect(None,None,None,NOW,Settings(None,None,bookmakers=["a"]*11),{})


@pytest.mark.parametrize("echo",[True,False])
@pytest.mark.parametrize("paid",[True,False])
def test_no_key(echo,paid):
    secret = "private-token"
    calls = []
    def get(url,**kw):
        assert secret not in url+str(kw["params"])
        assert secret in kw["headers"].values()
        if echo:
            return SimpleNamespace(content=secret.encode(),headers={},status_code=200)
        raise requests.ConnectionError(secret)
    session = SimpleNamespace(get=get)
    client = Feeds(secret,calls.append,session) if paid else BDLClient(
        secret,on_call=calls.append,session=session,max_attempts=1)
    with pytest.raises(BDLError) as err:
        client.get(EVENTS)
    assert calls and secret not in repr(calls)+str(err.value)+repr(client)


def test_headers_and_missing(monkeypatch):
    calls, delays = [], []
    monkeypatch.setattr("nba_research.feeds.time.sleep",delays.append)
    def get(url,**kwargs):
        return SimpleNamespace(status_code=403 if url.endswith(".pdf") else 200,content=b"[]",
            headers={"X-Requests-Remaining":"700","x-requests-used":"30","x-requests-last":"0"})
    feed = Feeds("token",calls.append,SimpleNamespace(get=get),True)
    r,_ = feed.get(EVENTS)
    assert (r.requests_remaining,r.requests_used,r.requests_last)==(700,30,0)
    issues = []
    assert not official.collect(None,feed,SimpleNamespace(add=issues.extend),NOW)["complete"]
    assert len(calls)==14 and min(delays)>=0.5 and all(not c.error for c in calls)
    assert issues[0]["severity"]=="critical"


def test_urls():
    assert next(reports.urls(NOW)).endswith("2026-12-16_05_30PM.pdf")
    t = NOW.replace(year=2025,minute=0)
    assert len(list(reports.urls(t)))==2
    assert next(reports.urls(t.replace(day=1))).endswith("05PM.pdf")
    assert len(list(reports.recent(NOW)))==13


def test_pages():
    def line(y,*values):
        return [dict(x0=i*100+30,top=y,text=v) for i,v in enumerate(values) if v]
    header = line(10,*"GameDate GameTime Matchup Team PlayerName CurrentStatus Reason".split())
    one = header+line(40,"01/02/2026","7","A@B","Alpha","Last,First","Out","Knee")
    two = line(10,*[""]*6,"sprain")+line(32,*[""]*6,"Left")+line(39,*[""]*4,"Other,A","Probable")
    two += line(46,*[""]*6,"ankle")+line(70,"","","","Beta","","","NOT YET SUBMITTED")
    a,b,c = reports.parse_pages([one,two])
    assert a["reason"]=="Knee sprain" and b["reason"]=="Left ankle"
    assert b["team"]=="Alpha" and not c["name"] and c["matchup"]=="A@B"


@pytest.mark.parametrize("value,expected",[(None,0),("",0),("0",0),("29",29),("29:31",29+Decimal(31)/60)])
def test_history(value,expected):
    r = dict(game={"id":2},team={"id":3},player={"id":5,"team_id":7},min=value,period=0,starter=True)
    assert history.normalize([r],"box_stats")[2,5][:2]==(3,expected)
    assert history.normalize([r],"lineups")[2,5]==(3,True)
    assert not history.normalize([dict(r,period=1)],"advanced_stats")


@pytest.mark.parametrize("change", [dict(team=3),dict(roster_at=NOW-25*HOUR),dict(report_at=None),
    dict(report_at=NOW-2*HOUR),dict(submitted=False),dict(bdl={1:"Out"}),dict(state="final"),
    dict(postponed=True),dict(tip=NOW),dict(uncertain=True),
    *[dict(official={1:s}) for s in ("Out","Doubtful","Questionable","Unknown")]])
def test_gates(change):
    base = dict(now=NOW,player=1,team=1,sides=(1,2),roster_at=NOW-24*HOUR,report_at=NOW-1.5*HOUR,
                submitted=True,official={2:"Out"},bdl={1:"Day-To-Day"},tip=NOW+HOUR,state="scheduled",postponed=False)
    good = eligibility.evaluate(**base)
    assert good["eligible"] and good["cautions"] and good["unavailable_teammates"]==[2]
    assert eligibility.evaluate(**(base|dict(official={1:"Probable"})))["cautions"]==["probable"]
    assert not eligibility.evaluate(**(base|change))["eligible"]
 
def test_partial_odds(monkeypatch):
    from nba_research import collector
    issues, writes = [], []
    monkeypatch.setattr(odds,"aliases_for",lambda *a:{})
    monkeypatch.setattr(odds,"directory",lambda c:({"h":1,"a":2},{}))
    monkeypatch.setattr(odds,"save_matches",lambda *a:None)
    def apply(cur,spec,norm,run_id,at,scope,games):
        assert spec.fixed == (("source","odds_api"),)
        assert scope((1,2,"fanduel")) and not scope((1,2,"other"))
        writes.extend(games)
    monkeypatch.setattr(collector,"apply_log",apply)
    rec = SimpleNamespace(requests_remaining=900,requests_last=15,fetched_at=NOW)
    def get(path,*args):
        if path==EVENTS:
            return rec,[event(),event(15)]
        if path.endswith("/15/odds"):
            raise requests.Timeout()
        return rec,{"bookmakers":[]}
    audit = SimpleNamespace(add=issues.extend,run_id=1)
    odds.collect(None,SimpleNamespace(get=get),audit,NOW,Settings(None,None),
                 {1:game(),2:game(15)})
    assert writes==[1] and issues[0]["code"]=="odds_fetch_failed"


def test_report_validation(monkeypatch):
    issues = []
    audit = SimpleNamespace(add=issues.extend)
    def execute(sql,*args):
        if "injury_log" in sql:
            return []
        if "from nba.games" in sql:
            return [(1,2)]
        return SimpleNamespace(fetchone=lambda:None)
    cur = SimpleNamespace(execute=execute,executemany=lambda *args:None)
    monkeypatch.setattr(official,"aliases_for",lambda *a:{})
    monkeypatch.setattr(official,"directory",lambda c:({"alpha":1},{}))
    rec = CallRecord("pdf",[],NOW,200,10,1,b"x")
    row = dict(date="12/16/2026",team="Alpha",name="A",status="Maybe",reason="",
               matchup="A@B",time="07:00")
    for rows in ([],[row]):
        assert not official.store(cur,audit,rec,NOW,rows,False)["complete"]
    assert {i["code"] for i in issues}=={"report_incomplete","unknown_status","player_unmatched"}


def test_date_checkpoint(monkeypatch):
    from nba_research import collector
    done, issues, paths = [], [], []
    day = NOW.date()-timedelta(days=1)
    def execute(sql,*params):
        if sql.startswith("insert"):
            done.append(day)
        return SimpleNamespace(fetchone=lambda:bool(done))
    cur = SimpleNamespace(execute=execute)
    audit = SimpleNamespace(run_id=1,add=issues.extend,issues=issues)
    g = game() | dict(home_score=102,visitor_score=100,season=2025)
    def schedule(cur,client,rid,now,audit,ctx,dates):
        ctx["games"]={1:g}
    monkeypatch.setattr(collector,"_games",schedule)
    def upsert(cur,client,table,path,games):
        paths.append(path)
        if len(paths)==2:
            raise RuntimeError()
    monkeypatch.setattr(history,"upsert",upsert)
    args = (cur,None,None,audit,NOW,day,"backfill",None)
    assert not history.load(*args)["complete"] and not done
    g["status_state"]="final"
    with pytest.raises(RuntimeError):
        history.load(*args)
    assert not done
    assert history.load(*args)["complete"] and done
    assert history.load(*args)["skipped"]
    assert paths[-1]=="/v1/lineups"
    assert len(list(history.days("stats-update",None,NOW)))==3


def test_pdf_bytes():
    # Minimal one-page PDF with shifted columns, created entirely in memory.
    def line(y,values):
        return "".join(f"BT /F 9 Tf {25+105*i} {y} Td ({v}) Tj ET\n" for i,v in enumerate(values))
    stream = line(530,["Injury Report: 12/16/26 05:30 PM"])
    stream += line(500,"GameDate GameTime Matchup Team PlayerName CurrentStatus Reason".split())
    stream += line(470,["12/16/2026","7","A@B","Alpha","Jones, Sam","Out","Rest"])
    objects = ["<</Type /Catalog /Pages 2 0 R>>",
               "<</Type /Pages /Kids [3 0 R] /Count 1>>",
               "<</Type /Page /Parent 2 0 R /MediaBox [0 0 800 600] /Contents 4 0 R "
               "/Resources <</Font <</F 5 0 R>>>>>>",
               f"<</Length {len(stream)}>>\nstream\n{stream}endstream",
               "<</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>"]
    pdf = "%PDF-1.4\n"
    offsets = []
    for i,obj in enumerate(objects,1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n{obj}\nendobj\n"
    start = len(pdf)
    pdf += "xref\n0 6\n0000000000 65535 f \n"+"".join(f"{o:010d} 00000 n \n" for o in offsets)
    pdf += f"trailer\n<</Root 1 0 R /Size 6>>\nstartxref\n{start}\n%%EOF"
    stamp,rows = reports.parse(pdf.encode())
    assert stamp==NOW and rows[0]["reason"]=="Rest" and rows[0]["name"]=="Jones, Sam"
