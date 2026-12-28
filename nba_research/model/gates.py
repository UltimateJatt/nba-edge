"""Fixed gate families, controls and residual checks."""
import numpy as np
import pandas as pd
from .market import KEY, decided
from .metrics import summary,settle,streak,SEED,B


def sides(d,model='blend'):
    win = d.actual>d.line
    over = d.assign(side='over',price=d.high,q=d[model],hit=win)
    under = d.assign(side='under',price=d.low_price,q=1-d[model],hit=~win)
    p = pd.concat([over,under],ignore_index=True)
    p['ev'] = p.price*p.q-1
    p['roi'] = settle(p.hit,p.actual==p.line,p.actual.notna(),p.price)
    p['residual'] = p.hit.astype(float)-p.q
    return p


def result(g,days,run=False):
    if not len(g):
        return dict(n=0)
    row = summary(g.day,roi=g.roi)
    row['per_day'] = len(g)/days
    h = decided(g)
    row['settled'] = len(h)
    if len(h):
        rates = summary(h.day,pred=h.q,hit=h.hit,residual=h.residual)
        row.update({k:rates[k] for k in ['pred','hit','residual']})
        if run:
            ordered = h.sort_values(['day',*KEY])
            row['run'] = streak(ordered.day,ordered.roi)
    return row


def gates(p):
    for t in [55,58,60,65]:
        ok = p.q>=t/100
        yield f'p{t}',p[ok]
        yield f'p{t} EV0',p[ok & (p.ev>=0)]
    for e in [0,2,4]:
        yield f'EV{e}',p[p.ev>=e/100]


def evaluate_gates(rows,d):
    p = sides(decided(d))
    days = p.day.nunique()
    p['count'] = np.where(p.books>=3,'3+','2')
    p['price_band'] = pd.cut(p.price,[0,1.67,2,np.inf],labels=['short','medium','long'])
    p['risk'] = np.select([p.spread.isna(),p.spread.abs()>=9],['unknown','9+'],'below9')
    rng = np.random.default_rng(SEED)
    pools = p.groupby('price').indices
    for name,g in gates(p):
        rows['Gates'][name] = result(g,days,True)
        control = p.iloc[[rng.choice(pools[x]) for x in g.price]]
        rows['Controls'][name] = result(control,days,True)
        for field in ['side','market','count','price_band','month','risk','weak_injury_info']:
            for k,x in g.groupby(field,observed=True):
                rows['Splits'][f'{name}/{field}/{k}'] = result(x,days)
    ev = p[p.ev>=0]
    timing = ev.newest-ev.opened_at
    checks = {'no later book':timing<=pd.Timedelta(0),
              'later book':timing>pd.Timedelta(0),
              'all simultaneous':ev.oldest.eq(ev.opened_at)&ev.newest.eq(ev.opened_at),
              '3+ books':ev.books>=3,'exactly two':ev.books==2,
              'low dispersion':ev.dispersion<=.05,'high dispersion':ev.dispersion>.05}
    for name,mask in checks.items():
        rows['Sensitivity'][name] = result(ev[mask],days)
    base = sides(decided(d),'consensus')
    rows['Sensitivity']['consensus EV0'] = result(base[base.ev>=0],days)
    # Apply cap before settlement, so a void does not promote another row.
    offered = sides(d)
    eligible = offered[(offered.ev>=0)&(offered.market!='threes')&
                       (offered.n>=10)&(offered.mins>=15)&offered.submitted&
                       ~offered.status.isin(['Out','Doubtful','Questionable'])&
                       ~offered.weak_injury_info]
    for level in [0,.6]:
        cap = eligible[eligible.q>=level].sort_values(['ev',*KEY],ascending=[False]+[True]*4)
        cap = cap.drop_duplicates(KEY[:3]).groupby('game_id').head(3)
        rows['Sensitivity'][f'eligible cap p{level}'] = result(cap,days,True)
    rows['Sensitivity']['including voids'] = result(offered[offered.ev>=0],days)
    over = p.side=='over'
    checks = {'star favourite':over & p.star & (p.spread<=-9),
              'scorer assists':~over & (p.market=='assists') & (p.used>=.60) & (p.points>=15),
              'threes':over & (p.market=='threes'),
              'big rebounds':over & (p.market=='rebounds') & (p.role==2),
              'five unders':~over & (p.n>=5) & (p.high_stat<p.line),
              'five overs':over & (p.n>=5) & (p.low>p.line)}
    for name,mask in checks.items():
        rows['Rules'][name] = result(p[mask],days)


def dependence(d):
    # Aggregate sufficient statistics within games, then bootstrap game days.
    d = decided(d).sort_values(KEY).drop_duplicates(KEY[:3])
    blocks = []
    for _,g in d.groupby('game_id'):
        i,j = np.triu_indices(len(g),1)
        r = (g.win.astype(float)-g.blend).to_numpy()
        pid,tid = g.player_id.values,g.team_id.values
        category = np.where(pid[i]==pid[j],0,np.where(tid[i]==tid[j],1,2))
        for k in np.unique(category):
            a,b = r[i[category==k]],r[j[category==k]]
            blocks.append((g.day.iloc[0],k,len(a),a.sum(),b.sum(),a@a,b@b,a@b))
    out = {}
    for k,g in pd.DataFrame(blocks).groupby(1) if blocks else []:
        daily = g.drop(columns=1).groupby(0).sum().to_numpy()
        length = len(daily)
        weights = np.random.default_rng(SEED).multinomial(length,np.full(length,1/length),B)
        n,a,b,aa,bb,ab = np.vstack([daily.sum(0),weights@daily]).T
        denom = np.sqrt(np.maximum(0,(n*aa-a*a)*(n*bb-b*b)))
        corr = (n*ab-a*b)/np.where(denom>0,denom,np.nan)
        if not np.isfinite(corr[0]):
            continue
        for side,sign in [('OO',1),('UU',1),('OU',-1),('UO',-1)]:
            v = sign*corr
            name = ['player','teammate','opponent'][k]
            out[name+'/'+side] = dict(n=int(n[0]),days=length,
                correlation=[v[0],*np.nanpercentile(v[1:],[5,95]).tolist()])
    return out
