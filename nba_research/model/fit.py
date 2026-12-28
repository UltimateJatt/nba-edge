"""Expanding monthly fits. Frozen development choices are shared with projection."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from .history import STATS, PARTS
from .distribution import scale, probabilities

LAYERS = dict(s='season',l='last10',b='average',o='baseline',G='learned')
BASE = 'o'
PARAMS = dict(max_iter=200, learning_rate=.04, max_leaf_nodes=15,
              min_samples_leaf=200, l2_regularization=10, random_state=217)
CORE = ['role','start','rest','used','n','roll'] + [
    a+s for a in 'slbodiu' for s in STATS[:5]]
VAC = ['vac','ret','vacpts','vacast','vacreb']
FEATURES = CORE + [a+c for a in 'TR' for c in VAC] + ['questionable']


def features(f):
    f = f.copy()
    f['month'] = pd.to_datetime(f.day).dt.strftime('%Y-%m')
    out = f.status.isin(['Out','Doubtful'])
    f['questionable'] = (f.status=='Questionable').astype(int)
    f['vac'] = f.roll.where(out,0)
    f['ret'] = (f.bminutes-f.roll).clip(lower=0).where(~out,0)
    for c,s in zip(VAC[2:],['points','assists','rebounds']):
        f[c] = f.vac*f['b'+s]/f.bminutes.clip(lower=1)
    for prefix,extra in [('T',[]),('R',['role'])]:
        totals = f.groupby(['game_id','team_id']+extra)[VAC].transform('sum')
        for c in VAC:
            f[prefix+c] = totals[c]-f[c]
    return f


def fit(f):
    f = features(f)
    models = {}
    for s in STATS:
        f['G'+s] = f['o'+s]
    for month in sorted(f.month.unique()):
        train = (f.month<month)&(f.minutes>0)
        if month<'2024-10' or train.sum()<500:
            continue
        print('Training',month,flush=True)
        test = f.month==month
        for prefix,stats,cols in [('G',STATS,FEATURES),('N',STATS[:2],CORE+['questionable'])]:
            x = f.loc[train,cols]
            future = f.loc[test,cols]
            for s in stats:
                y = (f[s]-f['o'+s])[train]
                model = HistGradientBoostingRegressor(**PARAMS).fit(x,y)
                models[prefix+s] = model
                f.loc[test,prefix+s] = f.loc[test,'o'+s]+model.predict(future)
    return f,models


def subsets(s):
    for part in STATS[1:]:
        if set(part.split('_')) < set(s.split('_')):
            yield part


def project(f,key='G'):
    # Keep direct combo fits for the reviewer's standardized gaps, but
    # publish coherent central estimates for the independent count model.
    f = f.copy()
    for s in STATS:
        f['direct_'+s] = f[key+s]
        f[key+s] = f[key+s].clip(lower=.05)
    f[key+'points'] = np.maximum(f[key+'points'],3*f[key+'threes'])
    for s,parts in zip(STATS[5:],PARTS[5:]):
        f[key+s] = sum(f[key+STATS[j]] for j in parts)
    # Conditional minutes need not sum to 240. Scale the participation
    # weights down if over budget, allocating any shortfall to unobserved roles.
    expected = f[key+'minutes']*f.play
    total = expected.groupby([f.game_id,f.team_id]).transform('sum')
    frames = []
    params = {}
    for s in STATS[1:]:
        params[s] = (f[key+s],scale(f[key+s].clip(lower=.05),f['d'+s],f[key+'minutes'],f.dminutes))
    for s in STATS[1:]:
        z = f[['day','month','season','game_id','team_id','player_id','weak_injury_info',
               'submitted','status','n','role','play','used']].copy()
        z['expected_minutes'] = expected*240/total.clip(lower=240)
        z['team_reserve_minutes'] = (240-total).clip(lower=0)
        z['market'] = s
        z['actual'] = f[s]
        z['mean'] = f[key+s].clip(lower=.05)
        z['gm'] = f['direct_'+s]
        z['sd'] = f['d'+s]
        z['baseline'] = f['o'+s]
        z['mins'] = f[key+'minutes']
        z['points'] = f[key+'points']
        z['low'] = f['i'+s]
        z['high_stat'] = f['u'+s]
        z['width'] = params[s][1]
        for part in subsets(s):
            z['mu_'+part],z['sd_'+part] = params[part]
        frames.append(z)
    return pd.concat(frames,ignore_index=True)


def calibrators(z):
    fits = {}
    for s,g in z.groupby('market'):
        errors = ((g.actual-g['mean'])/g.width).dropna()
        for month in g.month.unique():
            fits[month,s] = np.sort(errors[g.loc[errors.index,'month']<month])
    return fits


def score(z,fits):
    z = z.reset_index(drop=True)
    values = np.empty((len(z),4))
    for key,i in z.groupby(['month','market']).indices.items():
        args = [z[k].values[i] for k in ('mean','width','line')]
        over,under,push = probabilities(*args,fits[key])
        raw,low,_ = probabilities(*args)
        # A nonnegative sum must clear any line cleared by a subset.
        # Enforce this at both edges of the discrete bin.
        top = under+push
        for part in subsets(key[1]):
            sub = [z[k].values[i] for k in ('mu_'+part,'sd_'+part)]
            _,pu,pp = probabilities(*sub,args[2],fits[key[0],part])
            under = np.minimum(under,pu)
            top = np.minimum(top,pu+pp)
        over = 1-top
        push = np.maximum(0,top-under)
        values[i] = np.column_stack([over,under,push,raw/(raw+low)])
    z[['over','under','push','raw']] = values
    z['p'] = z.over/(z.over+z.under)
    z['win'] = z.actual>z.line
    return z.drop(columns=[c for c in z if c.startswith(('mu_','sd_'))])
