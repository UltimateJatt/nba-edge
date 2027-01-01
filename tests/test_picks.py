from math import exp
import pytest
from nba_research.picks import rules as r

GAME = dict(game=1,home=1,away=2)
PLAYER = dict(team=1,eligible=True,reasons=[],cautions=["probable"],played=10,minutes=15,points=22)
ALT = {"fanduel":(-200,None),**{v:(-300,None) for v in "abc"}}
MAIN = {"fanduel":(-200,160),**{v:(-200,200) for v in "abc"}}
A = (1,"points",20,"alternate")
M = (*A[:3],"over_under")


def choose(prices=None,spread=None,**player):
    return r.select(GAME,{1:PLAYER|player},spread,prices or {A:ALT})


def legs(n,d=1.5):
    return [dict(game=i,player_id=i,ev=-i/100,chance=.7,decimal=d,market="points",
                 line=20,side="Over") for i in range(n)]


def test_prices():
    p = choose({M:MAIN,A:ALT})[0][0]
    assert p["method"]=="alternate"
    assert p["chance"]==pytest.approx(1/(1+3**(-.948)*exp(.237)))
    assert p["cautions"]==["probable","no_spread"]
    main = choose({M:MAIN})[0][0]
    assert main["chance"]==pytest.approx(2/3)
    assert "untested_market" in main["cautions"]
    assert not choose({M:ALT})[0]
    assert not choose({A:dict(ALT,c=(None,None)),M:dict(MAIN,c=(-200,None))})[0]
    assert choose({A:dict(ALT,c=(None,None)),(1,"points",21,"alternate"):ALT})[0][0]["line"]==21
    for market in r.MARKETS:
        p = choose({(1,market,20,"alternate"):ALT})[0][0]
        assert ("untested_market" in p["cautions"])==(market not in r.TESTED)
    assert not choose({(1,"threes",2,"alternate"):ALT})[0]
    assert not choose({A:{v:(None,-200) for v in ALT}})[0]


def test_gates():
    for a,ok in [(-301,False),(-300,True),(-150,True),(-149,False)]:
        books = {v:(-500,None) for v in ALT}
        assert bool(choose({A:dict(books,fanduel=(a,None))})[0])==ok
    assert "low_return" in choose({A:dict(ALT,a=(500,None))})[2]
    assert not choose(played=9)[0]
    assert not choose(minutes=14.99)[0]
    assert not choose(eligible=False,reasons=["official_out"])[0]
    assert not choose(spread=-9)[0]
    assert choose(spread=-8.99)[0] and choose(spread=9)[0]
    assert not choose(spread=9,team=2)[0]
    under = {v:pair[::-1] for v,pair in MAIN.items()}
    assert choose({M:under},spread=-9)[0][0]["side"]=="Under"
    assert r.select(GAME,{1:PLAYER,2:dict(PLAYER,points=23)},-9,{A:ALT})[0]


def test_rank_and_pool():
    prices = {(i,"points",line,"alternate"):ALT for i in range(5,0,-1) for line in (21,20)}
    picks,pool,counts,_ = r.select(GAME,dict.fromkeys(range(1,6),PLAYER),0,prices)
    assert [(p["player_id"],p["line"]) for p in picks]==[(1,20),(2,20),(3,20)]
    assert counts["same_player"]==3
    assert len(r.boosts(pool,20,5,10)[0]["legs"])==5


@pytest.mark.parametrize("n,sizes",[(0,[]),(2,[]),(3,[3]),(4,[3,4]),(5,[3,4,5]),
                                     (6,[3,4,5,6]),(7,[3,4,5,6])])
def test_parlays(n,sizes):
    rows = legs(n)
    tickets = r.parlays(rows[::-1]+rows)
    assert [len(t["legs"]) for t in tickets]==sizes
    if n>=4:
        assert tickets[1]["legs"]==(rows[3:7] if n>=7 else rows[:4])
    if n>=6:
        assert [t["stake"] for t in tickets]==[5,4,3,2]
        assert sum(t["stake"] for t in tickets)+r.CONFIG["boost"]==20
        assert tickets[-1]["chance"]==pytest.approx(.7**6)
        assert tickets[-1]["payout"]==2*1.5**6


def test_lotto():
    t = r.parlays(legs(10,4/3))[-1]
    assert len(t["legs"])==8 and t["cautions"]==["below_1000"]
    assert len(r.parlays(legs(7,1.66))[-1]["legs"])==5
    assert len(r.parlays(legs(7,2))[-1]["legs"])==4


def test_quote():
    rows = [dict(p,game=1) for p in legs(4)]
    def build(**kw):
        return r.boosts(rows,50,3,4,**kw)
    assert not build(min_leg_odds=-199)
    assert not build(min_odds=238)
    t = build(min_leg_odds=-200)[0]
    assert t["status"]=="needs_quote" and t["stake"]==4
    assert t["decimal"]==1+1.5*(1.5**3-1)
    assert build(quote=t["lowest"])[0]["status"]=="good"
    assert build(quote=t["lowest"]-1)[0]["status"]=="skip"
    assert build(quote=200)[0]["decimal"]==4
    assert not build(quote=200,min_odds=201)
    other = [dict(p,game=2,chance=.8) for p in rows]
    options = r.boosts(rows+other,20,3,10)
    assert len(options)==2 and options[0]["legs"]==other[:3] and options[0]["stake"]==6


def test_grade():
    p = dict(legs(1)[0],market="points_rebounds_assists")
    assert r.grade(p,None) is None
    assert r.grade(p,{})=="void"
    assert r.grade(p,{0:(0,{})})=="void"
    for pts,result in [(14,"push"),(15,"win"),(13,"loss")]:
        assert r.grade(p,{0:(30,dict(pts=pts,reb=4,ast=2))})==result
    t = r.parlays(legs(3))[0]
    assert r.settle(t,["void","push","win"])==("win",.5)
    assert r.settle(t,["void","push","push"])==("void",0)
    assert r.settle(t,["win","loss","win"])==("loss",-1)
    assert r.settle(t,["win",None,"win"])==(None,None)


def test_cap_and_unused_stakes():
    options = [dict(stake=6),dict(stake=6)]
    assert sum(t["stake"] for t in r.slate(legs(8),options))==20
    assert sum(t["stake"] for t in r.slate(legs(3),options))==11
    with pytest.raises(ValueError):
        r.slate(legs(8),[dict(stake=7)])


def test_exact_return_boundary(monkeypatch):
    monkeypatch.setitem(r.CONFIG,"floor",-.05)
    monkeypatch.setattr(r,"estimate",lambda *_: .95/1.5)
    assert choose()[0]
    monkeypatch.setattr(r,"estimate",lambda *_: .949999/1.5)
    assert choose()[2]["low_return"]==1


def test_price_bar_is_a_label(monkeypatch):
    monkeypatch.setattr(r,"estimate",lambda *_: .95/1.5)
    assert "below_price_bar" not in choose()[0][0]["cautions"]
    monkeypatch.setattr(r,"estimate",lambda *_: .94/1.5)
    assert "below_price_bar" in choose()[0][0]["cautions"]


def test_order():
    p = legs(1)[0]
    ordered = [dict(p,chance=.8),dict(p,ev=.01),dict(p,market="assists"),
               p,dict(p,line=21),dict(p,player_id=2)]
    assert sorted(ordered[::-1],key=r.rank)==ordered


def test_minimum_boost_legs_and_reduced_ticket():
    rows = [dict(p,game=1) for p in legs(3)]
    with pytest.raises(ValueError):
        r.boosts(rows,20,2,10)
    assert not r.boosts(rows,20,4,10)
    t = r.boosts(rows,20,3,10,quote=300)[0]
    assert r.settle(t,["push","win","win"])==("win",1.5)
    assert r.settle(t,["win"]*3)==("win",pytest.approx(3.6))


def test_minimum_chance(monkeypatch):
    from nba_research.picks import rules
    p = choose()[0][0]
    monkeypatch.setitem(rules.CONFIG,"chance",p["chance"])
    assert choose()[0]
    monkeypatch.setitem(rules.CONFIG,"chance",p["chance"]+1e-9)
    assert choose()[2]["low_chance"]==1


def test_boost_legs_skip_only_the_return_floor(monkeypatch):
    from nba_research.picks import rules
    monkeypatch.setitem(rules.CONFIG,"floor",.5)
    picks,pool,counts,rejected = choose()
    assert not picks and len(pool)==1 and counts["low_return"]==1 and rejected
    monkeypatch.setitem(rules.CONFIG,"chance",.99)
    assert not choose()[1]


def box(*points):
    return [dict(pts=x,reb=5,ast=3) for x in points]


def test_last_ten_record_and_labels():
    base = choose()[0][0]
    assert base["trend"] is None
    hot = choose(recent=box(*[25]*9,10))[0][0]
    assert hot["trend"]==dict(hits=9,games=10,average=23.5,label="hot")
    assert hot["chance"]==base["chance"] and "cold_last_10" not in hot["cautions"]
    cold = choose(recent=box(25,25,*[10]*8))[0][0]
    assert cold["trend"]["label"]=="cold" and cold["trend"]["hits"]==2
    assert cold["chance"]==pytest.approx(base["chance"]-.015)
    assert "cold_last_10" in cold["cautions"]
    assert choose(recent=box(*[25]*3,*[10]*7))[0][0]["trend"]["label"] is None
    assert choose(recent=box(*[10]*9))[0][0]["trend"] is None
    pra = r.record(dict(recent=box(*[13]*10)),"points_rebounds_assists",20.5,"Over")
    assert pra["hits"]==10
    under = r.record(dict(recent=box(*[10]*10)),"points",20.5,"Under")
    assert under["hits"]==10 and under["label"] is None


def test_cold_cut_can_drop_a_pick(monkeypatch):
    monkeypatch.setattr(r,"estimate",lambda *_: .61)
    assert choose(recent=box(*[25]*10))[0]
    assert choose(recent=box(*[10]*10))[2]["low_chance"]==1


def test_price_breaks_near_ties():
    p = legs(1)[0]
    assert sorted([dict(p,chance=.702,ev=-.08),dict(p,chance=.698,ev=-.02)],key=r.rank)[0]["ev"]==-.02
    assert sorted([dict(p,chance=.72,ev=-.08),dict(p,chance=.70,ev=-.02)],key=r.rank)[0]["chance"]==.72


def test_best_pick_per_game():
    a = dict(game=1,player_id=1,market="points",line=10,side="Over",chance=.66,ev=.01)
    b = dict(a,player_id=2,chance=.69)
    c = dict(a,player_id=3,game=2,chance=.62)
    top = r.best([a,b,c])
    assert top[1] is b and top[2] is c
    assert [t["legs"] for t in r.parlays([])] == []


def test_swing_labels():
    steady = [dict(pts=20,reb=5,ast=5,pf=2,minutes=30) for _ in range(15)]
    v = r.swing(dict(recent=steady),"points")
    assert v["label"]=="steady" and v["cv"]==0 and v["minutes_sd"]==0 and v["fouls"]==2.4
    wild = [dict(pts=p,minutes=m) for p,m in zip([2,30]*8,[20,36]*8)][:15]
    v = r.swing(dict(recent=wild),"points")
    assert v["label"]=="swingy" and v["minutes_sd"]>5.3
    v = r.swing(dict(recent=steady[:12]),"points")
    assert v=={"minutes_sd":0}
    assert r.swing(dict(recent=steady[:5]),"points") is None
