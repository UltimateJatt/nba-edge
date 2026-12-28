"""Percentile intervals resample entire observed dates."""
import numpy as np
import pandas as pd

SEED = 217
B = 400


def bootstrap(days,values):
    x = pd.DataFrame(values)
    x['count'] = 1
    daily = x.groupby(np.asarray(days)).sum().to_numpy()
    rng = np.random.default_rng(SEED)
    weights = rng.multinomial(len(daily),np.full(len(daily),1/len(daily)),B)
    sums = weights @ daily
    return sums[:,:-1]/sums[:,[-1]]


def summary(days,**values):
    samples = bootstrap(days,values)
    return dict(n=len(days),days=len(set(days)),**{
        k:[float(np.mean(v)),*np.percentile(samples[:,i],[5,95]).tolist()]
        for i,(k,v) in enumerate(values.items())})


def logloss(p,y):
    p = np.clip(p,1e-6,1-1e-6)
    return -np.where(y,np.log(p),np.log1p(-p))


def decimal(odds):
    return 1+np.where(odds>0,odds/100,-100/odds)


def devig(over,under):
    return under/(over+under)


def settle(win,push,played,price):
    return np.where(push | ~np.asarray(played,dtype=bool),0,np.where(win,price-1,-1))


def streak(days,profit):
    def longest(x):
        stops = np.flatnonzero(x>0)
        return np.diff(np.r_[-1,stops,len(x)]).max()-1
    blocks = [g.values for _,g in pd.Series(np.asarray(profit),index=days).groupby(level=0)]
    rng = np.random.default_rng(SEED)
    runs = [longest(np.concatenate([blocks[i] for i in draw]))
            for draw in rng.integers(len(blocks),size=(B,len(blocks)))]
    return [int(longest(np.asarray(profit))),*np.percentile(runs,[5,95]).tolist()]
