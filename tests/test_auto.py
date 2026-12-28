from datetime import datetime, timedelta
import psycopg
import pytest

from test_database import isolated_database
from nba_research import auto, cli, config

T = datetime(2026,12,16,18,tzinfo=auto.ET)
M = auto.MIN
D = timedelta(days=1)


@pytest.mark.parametrize("gap,expected",[(19,False),(20,True),(75,True),(76,False)])
def test_window(gap,expected):
    assert ("pick" in auto.decide(T,[T+gap*M],auto.History())[0]) == expected


def test_slots_and_groups():
    assert auto.decide(T,[],auto.History(collected=T-300*M))[0] == ["collect"]
    for spacing,age,count,expected in [(89,60,1,False),(90,59,1,False),
                                       (90,60,3,True),(90,60,4,False),(90,60,0,True)]:
        tips = [T+(30-spacing)*M,T+30*M]
        h = auto.History((T-age*M,)*count)
        assert ("pick" in auto.decide(T,tips,h)[0]) == expected
    assert auto.decide(T,[T+M],auto.History(),True)[0] == ["pick","grade"]
    assert "pick" not in auto.decide(T,[T],auto.History(),True)[0]


def test_grade():
    h = auto.History(pending={T.date():T})
    assert not auto.decide(T+179*M,[],h)[1]
    assert auto.decide(T+180*M,[],h)[1] == [T.date()]
    h.graded = T+181*M
    assert not auto.decide(T+14*60*M,[],h)[1]
    assert auto.decide(T+15*60*M,[],h)[1] == [T.date()]


def game(c,i,t):
    c.execute("insert into nba.games(game_id,season,game_date,home_team_id,visitor_team_id) values(%s,2026,%s,1,2)",
              (i,t.date()))
    c.execute("""insert into nba.game_state_log(game_id,scheduled_tip_utc,status_state,first_seen_at,last_seen_at)
                 values(%s,%s,'scheduled',now(),now())""",(i,t))


def test_week(isolated_database):
    cli.migrate(isolated_database)
    with psycopg.connect(isolated_database) as c:
        h = auto.History()
        for i in range(7):
            start = T.replace(hour=0)+i*D
            tips = [start+m*M for m in (1140,1140,1170,1170,1200,1200,1290,1290)]
            for j,t in enumerate(tips):
                game(c,i*10+j,t)
            h.picks = ()
            calls = 0
            for minute in range(5,1440,15):
                now = start+minute*M
                actions,days = auto.decide(now,tips,h)
                due = c.execute("select nba.dispatch_due(%s)",(now,)).fetchone()[0]
                assert due == auto.dispatch_due(now,tips,h) == bool(actions), now
                if not due:
                    continue
                assert auto.decide(now,*auto.snapshot(c,now)) == (actions,days)
                calls += 1
                c.execute("insert into nba.auto_runs(started_at,action,status) values(%s,%s,'ok')",
                          (now,"+".join(actions)))
                if "pick" in actions:
                    h.picks += (now,)
                    h.pending[start.date()] = max(tips)
                    rid = c.execute("""insert into nba.pick_runs(slate_date,as_of,config,version,replay,counts,changes,alternatives)
                        values(%s,%s,'{}','test',false,'{}','{}','{}') returning id""",(start.date(),now)).fetchone()[0]
                    c.execute("insert into nba.picks(run_id,displayed,detail) values(%s,true,'{}')",(rid,))
                if "collect" in actions or "pick" in actions:
                    h.collected = now
                if days:
                    h.graded = now
            assert calls == (4 if not i else 6)


def test_lock_reserve(isolated_database,monkeypatch):
    cli.migrate(isolated_database)
    monkeypatch.setattr(config,"load_settings",lambda: config.Settings(None,isolated_database,reserve=1000))
    monkeypatch.setattr(auto.collector,"run_collection",lambda *a,**kw: pytest.fail("unexpected API call"))
    with psycopg.connect(isolated_database,autocommit=True) as c:
        assert auto.lock(c)
        assert auto.run()["status"] == "skipped"
        c.execute("select pg_advisory_unlock_all()")
        c.execute("insert into nba.ingestion_runs(trigger) values('test')")
        c.execute("""insert into nba.api_calls(run_id,endpoint,params,fetched_at,provider,requests_remaining)
                     values(1,'events','{}',now(),'odds_api',1014)""")
        monkeypatch.setattr(auto,"snapshot",lambda conn,t: ([t+30*M],auto.History(collected=t)))
        result = auto.run()
        assert result["status"] == "skipped" and "reserve" in result["reason"]
        assert c.execute("select count(*) from nba.auto_runs").fetchone()[0] == 2

def test_runtime_reserve(monkeypatch):
    monkeypatch.setattr(config,"_env",lambda key,default=None: default)
    assert config.load_settings().reserve == 1000


def test_missed_first_window_still_picks():
    from datetime import datetime, timedelta
    from nba_research.auto import History, decide, ET
    first = datetime(2026,12,28,19,0,tzinfo=ET)
    tips = [first, first+timedelta(minutes=30)]
    now = first+timedelta(minutes=-10)
    assert "pick" in decide(now,tips,History())[0]


def test_stats_follow_the_slates_being_graded():
    from datetime import date, datetime
    from types import SimpleNamespace
    from nba_research.history import days
    now = datetime(2026,12,29,1,0,tzinfo=__import__("nba_research.picks.store",fromlist=["ET"]).ET)
    assert list(days("stats-update",[date(2026,12,28),date(2026,12,20)],now))==[date(2026,12,20),date(2026,12,28)]
    assert len(list(days("stats-update",None,now)))==3
    assert len(list(days("stats-update",SimpleNamespace(),now)))==3


def test_force_skips_unplayed_slates():
    from datetime import datetime, timedelta
    from nba_research.auto import History, decide, ET
    tip = datetime(2026,12,28,19,30,tzinfo=ET)
    now = tip-timedelta(hours=5)
    h = History(pending={tip.date(): tip, (tip-timedelta(days=1)).date(): tip-timedelta(days=1)})
    _, days = decide(now,[tip],h,force=True)
    assert days==[(tip-timedelta(days=1)).date()]


def test_afternoon_refresh_does_not_replace_pre_tip_refresh():
    from datetime import datetime, timedelta
    from nba_research.auto import History, decide, ET
    tip = datetime(2026,12,28,19,30,tzinfo=ET)
    afternoon = History(picks=(tip-timedelta(hours=4,minutes=25),))
    assert "pick" in decide(tip-timedelta(minutes=60),[tip],afternoon)[0]
    done = History(picks=(tip-timedelta(minutes=70),))
    assert "pick" not in decide(tip-timedelta(minutes=40),[tip,tip+timedelta(minutes=30)],done)[0]
