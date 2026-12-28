from datetime import date
import json
import numpy as np
import pandas as pd
import pytest

from nba_research.model.data import snapshot
from nba_research.model.history import forecasts,STATS
from nba_research.model.fit import fit,project,calibrators,score
from nba_research.model.metrics import bootstrap,decimal,devig,settle
from nba_research.model.distribution import probabilities
from nba_research.model.market import openings,consensus,quotes,stack,alternate


def tiny(path):
    days = [date(2025,1,i) for i in range(1,4)]
    tips = pd.to_datetime(['2025-01-0%d 23:00Z'%i for i in range(1,4)])
    stat = json.dumps(dict(pts=12,reb=3,ast=4,fg3m=2,fga=8,fta=1,oreb=1,turnover=0))
    ids = [1,2,3]
    keys = dict(game_id=ids,player_id=7,team_id=1)
    tables = dict(
        games=dict(game_id=ids,game_date=days,season=2024,home_team_id=1,visitor_team_id=2),
        game_state=dict(game_id=ids,status_state='final',scheduled_tip_utc=tips,home_score=90),
        box_stats=dict(**keys,minutes=30,stats=stat),
        lineups=dict(**keys,starter=True),
        injury_reports=dict(id=ids,report_at=tips[1]+pd.to_timedelta([-1,0,2],unit='h')),
        report_entries=dict(report_id=ids,game_date=days[1],player_id=7,status=['Questionable','Out','Out']),
        report_teams=dict(report_id=ids,game_date=days[1],team_id=1,submitted=True),
        opening_props=dict(game_id=[2,2],player_id=7,opened_at=tips[1]+pd.to_timedelta([-1,0],unit='h'),
                           vendor='fanduel',prop_type='points',market_type='over_under',
                           line=10.5,over_odds=[-110,500],under_odds=-110),
        opening_game_odds=dict(game_id=ids,spread_home_line=-10.,opened_at=tips))
    for name,table in tables.items():
        pd.DataFrame(table).to_parquet(path/(name+'.parquet'))
    return days[1]


def test_snapshot_and_asof(tmp_path):
    target = tiny(tmp_path)
    assert snapshot(tmp_path,target,True)['box_stats'].game_id.tolist()==[1]
    d = snapshot(tmp_path)

    def predict():
        f,g = forecasts(d)
        f,_ = fit(f)
        z = project(f)
        fitted = calibrators(z)
        grid = score(z.assign(line=11.5),fitted)
        parts = grid[grid.day==target].set_index('market')
        assert parts.loc['points_rebounds','over']>=parts.loc['points','over']
        assert parts.loc['points_rebounds_assists','over']>=parts.loc['points_rebounds','over']
        assert parts.loc['points','expected_minutes']+parts.loc['points','team_reserve_minutes']==pytest.approx(240)
        h,_ = openings(consensus(quotes(d,g)),z,calibrators(z))
        assert h.status.item()=='Questionable'
        assert not h.weak_injury_info.item()
        assert h.high.item()==pytest.approx(1+100/110)
        assert h.spread.isna().all()
        assert f.opoints_rebounds.iloc[0]==pytest.approx(f.opoints.iloc[0]+f.orebounds.iloc[0])
        return (f[f.day==target].drop(columns=STATS),
                h.drop(columns=['actual','win']))

    before = predict()
    d['game_state'].loc[1:,'home_score'] = 900
    d['box_stats'].loc[1:,'minutes'] = 0
    d['box_stats'].loc[1:,'stats'] = '{}'
    d['lineups'].loc[1:,'starter'] = False
    d['report_entries'].loc[1:,'status'] = 'Available'
    d['report_teams'].loc[1:,'submitted'] = False
    d['opening_props'].loc[1:,'over_odds'] = 900
    for original,changed in zip(before,predict()):
        pd.testing.assert_frame_equal(original,changed)


@pytest.mark.parametrize('errors',[None,np.linspace(-3,3,200)])
def test_probability(errors):
    lines = np.arange(.5,55,.5)
    over,under,push = probabilities(9,3,lines,errors)
    np.testing.assert_allclose(over+under+push,1)
    assert np.min([over,under,push])>=0
    assert (np.diff(over)<=0).all() and (np.diff(under)>=0).all()
    assert (push[::2]==0).all() and push[17]>0
    np.testing.assert_allclose(over[::2][:-1]-over[1::2],push[1::2])


def test_prices():
    a,b = decimal(np.array([-150,120]))
    assert devig(a,b)==pytest.approx(.6/(.6+1/2.2))
    assert devig(a,a)==.5
    np.testing.assert_allclose(settle(np.array([True,False,False,False]),
                               np.array([False,False,True,False]),
                               np.array([True,True,True,False]),2.2),[1.2,-1,0,0])


def test_days():
    x = bootstrap([1,1,2],dict(a=[0,2,4]))
    np.testing.assert_array_equal(x,bootstrap([1,1,2],dict(a=[0,2,4])))
    assert set(x[:,0])=={1,2,4}


def test_stack_uses_only_earlier_months():
    data = pd.DataFrame(dict(month=['01','02','03','04'],actual=[1,0,1,1],line=.5,
                             consensus=[.6,.4,.65,.7],gm=[1.,0.,.8,.9],baseline=.5,sd=1.,high=2.,low_price=2.))
    first,_ = stack(data)
    data.loc[2:,'actual'] = 0
    other,_ = stack(data)
    assert first.trained.tolist()==[False,False,True,True]
    assert first.blend.iloc[:3].equals(other.blend.iloc[:3])
    assert first.blend.iloc[3]!=other.blend.iloc[3]
    assert first.blend.iloc[:2].equals(data.consensus.iloc[:2])


def test_consensus_ignores_target_duplicates_late_and_other_lines(tmp_path):
    tiny(tmp_path)
    data = snapshot(tmp_path)
    _,g = forecasts(data)
    fd = data['opening_props'].iloc[:1]
    late = data['opening_props'].iloc[1:]
    data['opening_props'] = pd.concat([fd,fd.assign(vendor='a'),fd.assign(vendor='a'),
        fd.assign(vendor='b',over_odds=200,under_odds=-200),
        late.assign(vendor='c'),fd.assign(line=11.5,vendor='d')])
    prices = quotes(data,g)
    row = consensus(prices).iloc[0]
    assert row.books==2
    assert row.consensus==pytest.approx((.5+1/3)/2)
    assert row.oldest==row.newest==row.cut
    assert np.isnan(consensus(prices[prices.vendor!='a']).consensus.iloc[0])
    prices.loc[prices.vendor=='fanduel','fair'] = .98
    assert consensus(prices).consensus.item()==row.consensus


@pytest.mark.parametrize('anchor',[5.,5.5])
def test_shifted_alternate(anchor):
    lines = np.arange(.5,21,.5)
    for chance in [.12,.5,.87]:
        p = alternate(anchor,chance,3.,lines)
        assert p[lines==anchor].item()==pytest.approx(chance)
        assert np.all(np.diff(p)<=1e-12)


def test_teammate_features_exclude_self():
    from nba_research.model.fit import features
    f = pd.DataFrame(dict(game_id=1,team_id=1,day=date(2025,1,1),
        status=['Out','Doubtful','Available','Questionable'],role=[1,2,1,1],
        bminutes=30,roll=[25,20,10,30],bpoints=15,bassists=6,brebounds=9))
    x = features(f)
    assert x.Tvac.tolist()==[20,25,45,45]
    assert x.Rvac.tolist()==[0,0,25,25]
    assert x.Tret.tolist()==[20,20,0,20]
    assert x.Rret.tolist()==[20,0,0,20]
    assert x.Tvacpts.iloc[2]==22.5
    assert x.Tvacast.iloc[2]==9
    assert x.Rvacreb.iloc[2]==7.5


def test_rolling_absence_and_corruption(tmp_path):
    tiny(tmp_path)
    d = snapshot(tmp_path)
    days = [date(2025,1,i) for i in range(1,7)]
    def repeat(name):
        return pd.concat([d[name].iloc[:1]]*6,ignore_index=True).assign(game_id=range(1,7))
    d['games'] = repeat('games').assign(game_date=days)
    d['game_state'] = repeat('game_state').assign(
        scheduled_tip_utc=pd.to_datetime(days,utc=True)+pd.Timedelta(hours=23))
    b = repeat('box_stats')
    d['box_stats'] = pd.concat([b.assign(minutes=[30,0,15,0,12,19]),
                                b.assign(player_id=8,minutes=28)],ignore_index=True)
    d['lineups'] = repeat('lineups')
    d['report_entries'] = d['report_entries'].assign(game_date=days[3],status='Out')
    d['injury_reports'] = d['injury_reports'].assign(
        report_at=pd.to_datetime(days[3:],utc=True)+pd.Timedelta(hours=21))
    def target():
        frame,_ = forecasts(d)
        fitted,_ = fit(frame)
        return fitted[fitted.day==days[3]].drop(columns=STATS).reset_index(drop=True)
    before = target()
    assert before.roll.tolist()==[15,28]
    assert before.Tvac.tolist()==[0,15]
    future = d['box_stats'].game_id>=4
    d['box_stats'].loc[future,'minutes'] = 0
    d['box_stats'].loc[future,'player_id'] = 100
    d['lineups'].loc[3:,'starter'] = False
    d['report_entries'].loc[1:,'status'] = 'Available'
    pd.testing.assert_frame_equal(before,target())


def test_early_quote_rebuild_and_milestone(tmp_path):
    from nba_research.model.market import simultaneous,one_sided
    tiny(tmp_path)
    d = snapshot(tmp_path)
    _,games = forecasts(d)
    q = quotes(d,games)
    other = q.assign(vendor='a',opened_at=q.opened_at-pd.Timedelta(minutes=1))
    all_prices = pd.concat([q,other,q.assign(vendor='b'),q.assign(vendor='late')])
    all_prices.loc[all_prices.vendor=='late','opened_at'] += pd.Timedelta(minutes=1)
    assert simultaneous(all_prices).books.item()==2
    main = q.assign(blend=.6,books=2,width=3.)
    props = d['opening_props'].assign(market_type='milestone',line=11.,milestone_odds=-120)
    out = one_sided(main,props,games)
    assert out.target.item()==10.5
    assert out.alternate.item()==pytest.approx(.6)
    assert out.validation.item()=='unvalidated'
    assert out.alternate_ev.item()==pytest.approx(.1)


def test_monthly_tree_targets_are_prior_only(tmp_path,monkeypatch):
    from nba_research.model.fit import FEATURES,PARAMS
    tiny(tmp_path)
    frame,_ = forecasts(snapshot(tmp_path))
    raw = pd.concat([frame.iloc[:1]]*506,ignore_index=True)
    raw['game_id'] = np.arange(len(raw))
    raw['day'] = [date(2024,9,1)]*502+[date(2024,10,1)]*4
    raw['minutes'] = np.arange(len(raw))%40+1.
    raw['roll'] = raw.minutes/2
    monkeypatch.setitem(PARAMS,'max_iter',2)
    monkeypatch.setitem(PARAMS,'min_samples_leaf',10)
    initial,_ = fit(raw)
    raw.loc[502:,STATS] = 999
    corrupted,_ = fit(raw)
    cols = FEATURES+['G'+s for s in STATS]
    pd.testing.assert_frame_equal(initial[cols],corrupted[cols])
    assert not initial.Gminutes.iloc[-4:].equals(initial.ominutes.iloc[-4:])
