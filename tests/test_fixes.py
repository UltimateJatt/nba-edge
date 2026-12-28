from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nba_research import collector, eligibility, history, matching, normalize, odds, official

NOW = datetime(2026,12,16,22,tzinfo=timezone.utc)
MIN = timedelta(minutes=1)


def test_resolution():
    roster = {1:(5,"Ernest Udeh, Jr."),2:(5,"Alexandre Sarr"),3:(5,"Nah'Shon Hyland")}
    def match(name, **kw):
        return matching.resolve(name,roster,[5],**kw)
    assert match("Udeh Jr., Ernest")==([1],"exact")
    assert match("Udeh, Jr., Ernest")==([1],"exact")
    assert match("Alex Sarr")==([2],"prefix")
    assert match("Al Sarr")==([],None)
    assert match("Bones Hyland")==([],None)
    assert match("Hyland, Bones",official=True)==([3],"surname_only")
    assert match("Alex Sarr",aliases={"Alex Sarr":1})==([1],"alias")
    roster[1]=(6,"Ernest Udeh, Jr.")
    assert match("Alex Sarr",aliases={"Alex Sarr":1})==([2],"prefix")
    roster[4]=(5,"Alexis Sarr")
    assert match("Alex Sarr",official=True)==([2,4],None)
    audit = Mock()
    matching.save_matches(Mock(),audit,"nba",{"Bones":[3]},{"Bones":"surname_only"})
    assert audit.add.call_args.args[0][0]["code"]=="surname_only"


def gate(rows):
    cur = Mock()
    def result(*values):
        return SimpleNamespace(fetchone=lambda:values)
    cur.execute.side_effect = [result(NOW.date(),5,6,NOW+MIN,"scheduled",False),
                               result(NOW),[(1,5)],[],result(1,NOW),SimpleNamespace(fetchall=lambda:rows)]
    return eligibility.load(cur,1,10,NOW)


def test_team_scope():
    own = (5,True,"Sam",1,"Available",None)
    other = (6,True,"Doe",None,"Out","Injury")
    assert gate([own,other])["eligible"]
    assert "not_submitted" in gate([other])["reasons"]
    for rows in ([own],[own,(6,False,None,None,None,None)]):
        result = gate(rows)
        assert result["eligible"] and "opponent_not_submitted" in result["cautions"]


def test_unmatched():
    result = gate([(5,True,"Sam",None,"Out","G League - Two-Way")])
    assert result["eligible"] and "unmatched_g_league" in result["cautions"]
    assert not gate([(5,True,"Sam",None,"Out","Ankle")])["eligible"]


@pytest.mark.parametrize("status",["Questionable","Doubtful","Available","Out"])
@pytest.mark.parametrize("seen,listed",[(NOW,True),(NOW-2*MIN,True),(NOW-2*MIN,False)])
def test_precedence(status,seen,listed):
    assert not normalize.normalize_injuries([dict(player={"id":1},status=status)]).issues
    result = eligibility.evaluate(NOW,1,5,(5,6),NOW,NOW-MIN,True,
        {1:"Available",2:"Available",3:"Out"} if listed else {},
        {1:status,2:status,3:"Available"},NOW+MIN,"scheduled",False,
        bdl_seen={1:seen,2:seen,3:seen})
    block = status=="Out" or (status!="Available" and (not listed or seen==NOW))
    assert result["eligible"] != block
    assert (2 in result["unavailable_teammates"])==block
    assert (3 in result["unavailable_teammates"])==listed


@pytest.mark.parametrize("games,found,done",[(False,False,True),(True,False,False),(True,True,True)])
def test_report_checkpoint(monkeypatch,games,found,done):
    def schedule(*args):
        args[-2]["games"] = {1:{"status_state":"scheduled"}} if games else {}
    monkeypatch.setattr(collector,"_games",schedule)
    cur = Mock()
    cur.execute.return_value.fetchone.return_value = None
    fetch = Mock(return_value={"complete":found})
    monkeypatch.setattr(official,"collect",fetch)
    history.load(cur,None,None,SimpleNamespace(run_id=1,issues=[],add=Mock()),NOW,
                 (NOW-1440*MIN).date(),"backfill-injuries",SimpleNamespace(times=[time(17)]))
    assert fetch.called==games
    assert (cur.execute.call_count==2)==done


def test_partial_historical(monkeypatch):
    monkeypatch.setattr(official,"directory",lambda c:({"alpha":5},{}))
    monkeypatch.setattr(official,"historical_rosters",lambda *a:({},{}))
    cur = Mock()
    cur.execute.side_effect = [[],[(5,6)],SimpleNamespace(fetchone=lambda:(1,))]
    issues = []
    row = dict(date="12/16/2026",team="Alpha",time="7",matchup="A@B",
               name="Lee, Kim",status="Out",reason="Rest")
    result = official.store(cur,SimpleNamespace(add=issues.extend),Mock(),NOW,[row],True)
    assert result["complete"] and not cur.execute.call_args.args[1][-1]
    assert issues[0]["code"]=="report_incomplete" and issues[0]["severity"]=="warning"


def test_history_identity_and_rematch():
    cur = Mock()
    cur.execute.side_effect = [[],SimpleNamespace(fetchall=lambda:[(9,NOW.date())]),[(1,"Sam Doe"),(2,"Alex Kim")],
                               [(5,1,"Sam Doe")],[(NOW.date(),"Team",5,"Doe, Sam"),
                                                  (NOW.date(),"Team",5,"Kim, Alex")]]
    assert official.rematch(cur,Mock())=={"entries":2}
    assert "where backfilled" in cur.execute.call_args_list[1].args[0]
    assert "date-45" in cur.execute.call_args_list[3].args[0]
    assert [r[:2] for r in cur.executemany.call_args_list[0].args[1]]==[(1,"exact"),(2,"historical_exact")]
    assert official.identify("Kim, Alex",5,{1:(5,"Alex Kim")},{},({},{"alexkim":[1,2]}))==([],None)


def test_names_insert_only():
    client,cur = Mock(),Mock()
    client.get_all.return_value = [dict(player=dict(id=1,first_name="Sam",last_name="Doe"),
                                        game_id=10,team={"id":5},min="12")]
    history.upsert(cur,client,"box_stats","/v1/stats",[10])
    sql, rows = cur.executemany.call_args_list[0].args
    assert "on conflict(player_id) do nothing" in sql and rows==[(1,"Sam","Doe")]


def test_bad_outcomes():
    good = dict(description="Sam Doe",point=10,price=110,name="Over")
    market = dict(key="player_points",outcomes=[dict(good,price=5),dict(good,name="Odd"),
                                               dict(good,point=None),{},good])
    book = dict(key="fanduel",markets=[dict(key="unknown"),market])
    result,_ = odds.normalize(dict(bookmakers=[book]),1,{1:(5,"Sam Doe")},[5,6],["fanduel"])
    assert len(result.rows)==1 and len(result.issues)==5
    assert all(i["severity"]=="warning" for i in result.issues)
    with pytest.raises(ValueError):
        odds.normalize(dict(bookmakers={}),1,{},[],[])


def test_line_endings():
    root = Path(__file__).resolve().parents[1]
    assert (root/".gitattributes").read_text().splitlines()[0]=="* text=auto eol=lf"
    for folder in ("nba_research","tests","docs"):
        for path in (root/folder).iterdir():
            if path.suffix in (".md",".py"):
                assert bytes([13]) not in path.read_bytes()
