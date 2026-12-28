"""Report rows are shared by JSON and Markdown."""
import json
import numpy as np
import pandas as pd
from .fit import LAYERS,STATS,score
from .metrics import logloss,summary
from .market import decided,alternate_rows,simultaneous,stack,KEY
from .gates import sides,result,evaluate_gates,dependence


def groups(d):
    yield 'all',d
    for weak,g in d.groupby('weak_injury_info'):
        yield 'weak' if weak else 'fresh',g


def errors(out,label,d):
    d = d[d.minutes.notna()]
    for group,g in [*groups(d),('vacated30',d[d.Tvac>=30])]:
        if g.empty:
            continue
        for stat in STATS:
            layers = dict(LAYERS)
            if 'N'+stat in g:
                layers['N'] = 'without vacancies'
            for key,name in layers.items():
                err = g[key+stat]-g[stat]
                ref = 'o'
                change = err.abs()-(g[ref+stat]-g[stat]).abs()
                out[f'{label}/{group}/{stat}/{name}'] = summary(g.day,mae=err.abs(),bias=err,change=change)


def probability(out,cal,label,d):
    d = decided(d)
    if d.empty:
        return
    for group,g in groups(d):
        loss = logloss(g.p,g.win)
        vals = dict(loss=loss,brier=(g.p-g.win)**2,raw=logloss(g.raw,g.win))
        out[label+'/'+group] = summary(g.day,**vals)
    for side in ['over','under']:
        p = d.p if side=='over' else 1-d.p
        y = d.win if side=='over' else ~d.win
        frame = pd.DataFrame(dict(day=d.day,market=d.market,p=p,y=y.astype(float),
                                  loss=logloss(p,y),brier=(p-y)**2,band=np.minimum(19,(20*p).astype(int))))
        for name,g in [('all',frame),*frame.groupby('market')]:
            prefix = f'{label}/{name}/{side}/'
            for band,h in [('all',g),('60+',g[g.p>=.6]),*g.groupby('band')]:
                if len(h):
                    key = band if isinstance(band,str) else str(5*band)+'%'
                    cal[prefix+key] = summary(h.day,pred=h.p,hit=h.y,loss=h.loss,brier=h.brier)


def comparison(g):
    g = decided(g)
    if g.empty:
        return dict(n=0)
    losses = {key:logloss(g[key],g.win) for key in
              ['fair','p','consensus','recal','old','blend']}
    return summary(g.day,**losses,gain=losses['consensus']-losses['blend'],
                   incremental=losses['recal']-losses['blend'],
                   brier=(g.blend-g.win)**2)


def evaluate(f,z,fits,fd,prices,full,seasons):
    rows = {key:{} for key in ['Loss','Gates','Sensitivity','Controls','Rules','Dependence',
                               'Coverage','Errors','Probability','Splits','Calibration']}
    for season in seasons:
        label = str(season)
        print('Evaluating',label,flush=True)
        errors(rows['Errors'],label,f[f.season==season])
        g = z[(z.season==season)&z.actual.notna()]
        grid = pd.concat([g.assign(line=np.floor(g['mean'])+.5+k) for k in [-1,0,1]])
        probability(rows['Probability'],rows['Calibration'],label+'/grid',score(grid[grid.line>=.5],fits))
    full = full[full.season==seasons[-1]]
    if len(full):
        raw = sides(full,'consensus')
        rows['Sensitivity']['full consensus p60'] = result(raw[raw.q>=.6],raw.day.nunique())
    source = fd
    fd = fd[(fd.season==seasons[-1])&fd.consensus.notna()]
    d = fd[fd.trained]
    rows['Coverage']['matched'] = dict(n=len(fd),days=fd.day.nunique(),
        voids=int(fd.actual.isna().sum()),flat=int((fd.sd==0).sum()),trained=len(d),
        start=str(fd.day.min()),end=str(fd.day.max()))
    if d.empty:
        return rows
    for name,g in [('primary',d),('3+ books',d[d.books>=3]),('including fallback',fd),
                   ('weak',d[d.weak_injury_info]),('fresh',d[~d.weak_injury_info]),
                   *d.groupby('month')]:
        rows['Loss'][name] = comparison(g)
    if decided(d).empty:
        return rows
    evaluate_gates(rows,d)
    # Refit on previous months with the same stricter quote cutoff.
    early = simultaneous(prices)
    earlier = source.drop(columns=['consensus','books']).merge(
        early[KEY+['consensus','books']],on=KEY)
    strict,_ = stack(earlier)
    strict = decided(strict[strict.trained & (strict.season==seasons[-1])])
    if len(strict):
        rows['Loss']['opening cutoff'] = comparison(strict)
        p = sides(strict)
        rows['Sensitivity']['rebuild at FD opening'] = result(p[p.ev>=0],p.day.nunique())
    rows['Dependence'] = dependence(d)
    for model in ['consensus','recal','blend']:
        probability(rows['Probability'],rows['Calibration'],model,d.assign(p=d[model],raw=d.consensus))
    alt = alternate_rows(d,prices)
    if len(alt):
        proxy = alt.assign(line=alt.target,p=alt.alternate,win=alt.actual>alt.target,raw=alt.alternate)
        probability(rows['Probability'],rows['Calibration'],'alternate unvalidated',proxy)
        for tag,h in [('above',proxy[alt.target>alt.line]),('below',proxy[alt.target<alt.line])]:
            h = decided(h)
            if len(h):
                rows['Sensitivity']['alternate '+tag] = summary(h.day,pred=h.p,hit=h.win,
                    residual=h.win.astype(float)-h.p)
    return rows


def display(x):
    if isinstance(x,list):
        return '%.5f [%.5f, %.5f]' % tuple(x)
    return str(x)


def write(path,rows,intro):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.with_suffix('.json').write_text(json.dumps(dict(summary=intro,tables=rows),indent=1,allow_nan=False))
    with path.with_suffix('.md').open('w',encoding='utf8',newline='\n') as file:
        print('# Stage 2b\n',intro,file=file)
        for title,table in rows.items():
            print('\n## '+title+'\n',file=file)
            cols = list(dict.fromkeys(k for row in table.values() for k in row))
            print('Sample | '+' | '.join(cols),file=file)
            print(' | '.join(['---']*(len(cols)+1)),file=file)
            for key,row in table.items():
                print(key+' | '+' | '.join(display(row.get(k,'')) for k in cols),file=file)
