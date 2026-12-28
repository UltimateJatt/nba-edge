"""As-of two-sided markets and out-of-month stacking."""
import json
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from .history import STATS, expand
from .metrics import decimal, devig
from .fit import score

KEY = ['game_id','player_id','market','line']


def quotes(data,games):
    def early(name):
        frame = data[name].merge(games[['game_id','cut','home_team_id','game_date','season']])
        return frame.loc[frame.opened_at<=frame.cut].rename(columns={'game_date':'day'})

    spread = early('opening_game_odds').groupby('game_id').spread_home_line.median()
    d = early('opening_props').rename(columns={'prop_type':'market'})
    d = d[(d.market_type=='over_under') & d.market.isin(STATS[1:]) & (d.line>=.5)
          & (d.over_odds.abs()>0) & (d.under_odds.abs()>0)].copy()
    d['high'] = decimal(d.over_odds)
    d['low_price'] = decimal(d.under_odds)
    d['fair'] = devig(d.high,d.low_price)
    d['spread'] = d.game_id.map(spread)
    return d.sort_values('opened_at').drop_duplicates(KEY+['vendor'])


def consensus(d,book='fanduel'):
    other = d[d.vendor!=book].groupby(KEY,as_index=False).agg(
        consensus=('fair','mean'),books=('vendor','nunique'),
        minimum=('fair','min'),maximum=('fair','max'),
        oldest=('opened_at','min'),newest=('opened_at','max'))
    other['dispersion'] = other.maximum-other.minimum
    result = d[d.vendor==book].merge(other,on=KEY,how='left')
    result.loc[~(result.books>=2),'consensus'] = np.nan
    return result


def standalone(data,fd):
    # Score consensus even where no prior roster history exists.
    rows = []
    for b in data['box_stats'].itertuples():
        if b.minutes>0:
            stats = json.loads(b.stats)
            x = expand([b.minutes,*[stats[k] or 0 for k in ('pts','reb','ast','fg3m')]])
            rows.append((b.game_id,b.player_id,*x[1:]))
    wide = pd.DataFrame(rows,columns=KEY[:2]+STATS[1:])
    labels = wide.melt(KEY[:2],var_name='market',value_name='actual')
    return decided(fd[fd.books>=2].merge(labels,on=KEY[:3]))


def decided(d):
    return d[d.actual.notna() & (d.actual!=d.line)]


def stack(frame):
    d = frame.copy()
    d['logit'] = np.log(d.consensus/(1-d.consensus))
    width = np.sqrt(.5*d.sd**2+d.gm.clip(lower=.5))
    for name in ['gm','baseline']:
        d[name+'_gap'] = ((d[name]-d.line)/width).clip(-3,3)
    valid = (d.sd>0)&d.consensus.notna()&d.gm.notna()
    trainable = decided(d[valid])
    d['trained'] = False
    specs = {'recal':['logit'],'blend':['logit','gm_gap'],'old':['logit','baseline_gap']}
    for col in specs:
        d[col] = d.consensus
    models = {}
    for m in sorted(d.month.unique()):
        train = trainable[trainable.month<m]
        use = valid & (d.month==m)
        y = train.actual>train.line
        if train.month.nunique()<2 or y.nunique()<2 or not use.any():
            continue
        d.loc[use,'trained'] = True
        for col,features in specs.items():
            model = LogisticRegression(alpha=.01).fit(train[features],y)
            models[col] = model
            d.loc[use,col] = model.predict_proba(d.loc[use,features])[:,1]
    d['fair_over'] = 1/d.blend
    d['fair_under'] = 1/(1-d.blend)
    d['ev_over'] = d.blend*d.high-1
    d['ev_under'] = (1-d.blend)*d.low_price-1
    return d,models


def openings(fd,z,fits):
    z = z.copy()
    z['star'] = z.points==z.groupby(['game_id','team_id']).points.transform('max')
    joined = z.merge(fd,on=KEY[:3]+['day','season'])
    joined['spread'] *= np.where(joined.team_id==joined.home_team_id,1,-1)
    return stack(score(joined,fits))


def alternate(main,chance,width,line):
    """Unvalidated conditional over probability at a second count line.

    Translate the logistic count distribution's center until its conditional
    over at main equals chance. Integer lines refund equality. Vectorized.
    """
    from .distribution import probabilities
    lo,hi = main-30*width,main+30*width
    for _ in range(48):
        center = (lo+hi)/2
        over,under,_ = probabilities(center,width,main)
        below = over/(over+under)<chance
        lo,hi = np.where(below,center,lo),np.where(below,hi,center)
    over,under,_ = probabilities((lo+hi)/2,width,line)
    return over/(over+under)


def alternate_rows(d,prices):
    # Anchor once per player market. Never select the anchor by outcome.
    anchors = d[d.blend.notna()].sort_values(['books','line'],ascending=[False,True])
    anchors = anchors.drop_duplicates(KEY[:3])
    other = prices[KEY].drop_duplicates().rename(columns={'line':'target'})
    pairs = anchors.merge(other,on=KEY[:3])
    pairs = pairs[pairs.target!=pairs.line].copy()
    pairs['alternate'] = alternate(pairs.line,pairs.blend,pairs.width,pairs.target)
    pairs['validation'] = 'unvalidated'
    return pairs


def simultaneous(prices):
    # Rebuild consensus at the target opening using only then-posted prices.
    # Injury features are still T-60, so this is a timing diagnostic only.
    target = prices.loc[prices.vendor=='fanduel',KEY+['opened_at']]
    joined = prices.merge(target.rename(columns={'opened_at':'target_at'}),on=KEY)
    return consensus(joined[joined.opened_at<=joined.target_at])


def one_sided(main,props,games):
    """FanDuel milestone N+ means over N-.5. Preserve half-point thresholds."""
    d = props[props.vendor=='fanduel'].rename(columns={'prop_type':'market'})
    d = d.merge(games[['game_id','cut']])
    d = d[(d.opened_at<=d.cut)&(
        ((d.market_type=='milestone')&d.milestone_odds.notna()) |
        ((d.market_type=='over_under')&d.over_odds.notna()&d.under_odds.isna()))].copy()
    milestone = d.market_type=='milestone'
    d['alternate_price'] = decimal(d.milestone_odds.where(milestone,d.over_odds))
    d.loc[milestone,'line'] = np.ceil(d.loc[milestone,'line'])-.5
    anchors = main[main.blend.notna()].sort_values(['books','line'],ascending=[False,True])
    anchors = anchors.drop_duplicates(KEY[:3])
    targets = d.loc[d.line>=.5,KEY+['alternate_price','opened_at']].rename(
        columns={'line':'target','opened_at':'target_at'})
    out = anchors.merge(targets,on=KEY[:3])
    out['alternate'] = alternate(out.line,out.blend,out.width,out.target)
    out['alternate_fair'] = 1/out.alternate
    out['alternate_ev'] = out.alternate*out.alternate_price-1
    out['validation'] = 'unvalidated'
    return out
