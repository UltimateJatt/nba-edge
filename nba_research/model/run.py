"""Stage 2b entry points. Never request holdout labels in a regular test."""
from datetime import date,datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import pickle

os.environ.setdefault('OMP_NUM_THREADS','2')
import numpy as np
import pandas as pd
from .data import postgres,snapshot,OUT
from .history import forecasts
from .fit import fit,project,calibrators,score,PARAMS,FEATURES
from .market import openings,quotes,consensus,standalone,one_sided
from .report import evaluate,write,display

DATA = OUT.parent
SETTINGS = dict(version='2b',features=FEATURES,trees=PARAMS,logistic_C=100,
                lead_minutes=60,seed=217,min_books=2,prior_months=2)


def fingerprint():
    digest = sha256(json.dumps(SETTINGS,sort_keys=True).encode())
    for file in sorted(Path(__file__).parent.glob('*.py')):
        digest.update(file.read_bytes())
    return digest.hexdigest()


def introduction(rows):
    if 'EV0' not in rows['Gates']:
        return 'Insufficient matched opening prices for trained blend comparisons.'
    loss = rows['Loss']['primary']
    hit = rows['Gates']['p60']
    ev = rows['Gates']['EV0']
    lines = [
        f"Primary log loss on {loss['n']} props across {loss['days']} days was "
        f"{display(loss['blend'])} for the blend and {display(loss['consensus'])} for consensus. "
        f"Gain {display(loss['gain'])}.",
        f"At 60%+ ({hit['n']} sides), predicted {display(hit['pred'])} and hit {display(hit['hit'])}."
        if hit['n'] else 'No sides at 60%+.',
        f"At nonnegative blend EV ({ev['n']} sides), opening return per unit {display(ev['roi'])}."
        if ev['n'] else 'No sides cleared nonnegative EV.',
        'Opening US FanDuel prices may have disappeared by one hour before tip. '
        'Even other books available before the cutoff may have posted after FanDuel. '
        'Treat these as exploratory comparisons, not executable returns.',
        f"There are 11 overlapping gates, {len(rows['Splits'])} nonempty gate splits, "
        f"11 price controls, {len(rows['Rules'])} rules and {len(rows['Sensitivity'])} sensitivity rows. "
        "Intervals are pointwise. No adjustment for multiple comparisons.",
        'The full consensus comparison includes players without a prior roster forecast. '
        'The primary blend comparison follows the reviewer sample after two priced months, '
        'requiring positive prior volatility and a forecast. The fallback comparison includes '
        'earlier months and flat histories on matched forecasts. No threshold was optimized.',
        'Alternate estimates are unvalidated for one-sided offerings. The proxy uses a different '
        'two-sided line for the same player and market and the most-supported main line as anchor.']
    for key in ['rebuild at FD opening','no later book','later book','eligible cap p0','eligible cap p0.6']:
        r = rows['Sensitivity'].get(key,{'n':0})
        if r['n']:
            lines.append(f"{key} ({r['n']}) returned {display(r['roi'])}.")
    for name in ['EV2','EV4','p60 EV0']:
        row = rows['Gates'][name]
        if row['n']:
            lines.append(f"{name} ({row['n']}) returned {display(row['roi'])}.")
    for name,row in rows['Rules'].items():
        if row.get('settled') and (row['residual'][1]>0 or row['residual'][2]<0):
            lines.append(f"Residual outside zero for {name} ({row['n']}) {display(row['residual'])}.")
    lines.append('The opening-cutoff diagnostic rebuilds training and evaluation consensus with only other quotes available by the FanDuel open. Injury information remains as of tip minus one hour. This cannot establish executable returns at the opening time.')
    lines.append("""### Reading the tables

Each estimate gives its 90% whole-day percentile interval in brackets (400 resamples, seed 217). Counts and average volume per covered day describe the observed sample. Errors compare against the previous matchup baseline. Vacated30 denotes at least 30 combined unavailable teammate minutes using previous ten team games with zeros. N excludes vacancy and return features. Positive bias means overprediction.

Fair is FanDuel without vig, p is the independent distribution, consensus averages other books' proportional no-vig probabilities at the exact line. Recal uses only consensus log odds. Old adds the previous baseline gap. Blend adds the boosted gap instead. Gain and incremental are reductions in natural log loss vs consensus and recalibration. Brier is for the blend. Probability table raw means uncalibrated for grid and consensus for stacked models. Calibration bands are lower edges. Alternate raw repeats the shifted distribution.

Gates use all decided opening sides as in the prototype, including threes. EV is decimal payout times conditional chance minus one. Controls draw from all decided sides at identical prices with replacement. Runs order decisions by day, game, player, market and line. Sensitivities include refunds and the prior eligibility restrictions with the three-per-game cap applied before settlement. Short prices are through 1.67, medium through 2.00. Spread risk uses the median available opening home spread. Weak reports are older than six hours, absent or before game day.

Rule residuals subtract blend chance. Stars lead projected team points, scorer assists require 15 projected points and .60 used possessions per minute, bigs exceed .24 prior rebounds per minute, streaks use today's threshold. Dependence is Pearson correlation of over/under residual pairs, one lowest decided line per market, sorted by player and market. Sign reversal follows from complementary sides.""")
    return '\n\n'.join(lines)


def finish(data,f,models,games,path,day=None,final=False):
    z = project(f)
    fits = calibrators(z)
    prices = quotes(data,games)
    fd = consensus(prices)
    matches,logistic = openings(fd,z,fits)
    month = f.month.max()
    bundle = dict(settings=SETTINGS,hash=fingerprint(),cutoff_exclusive=month+'-01',
                  trees=models,logistic=logistic,
                  residuals={s:v for (m,s),v in fits.items() if m==month})
    path.parent.mkdir(exist_ok=True,parents=True)
    path.with_suffix('.pkl').write_bytes(pickle.dumps(bundle))
    if day:
        g = z[z.day==day]
        grid = pd.concat([g.assign(line=np.floor(g['mean'])+.5+k) for k in [-1,0,1]])
        result = score(grid[grid.line>=.5],fits)
        result.drop(columns=['actual','win']).to_csv(path.with_suffix('.csv'),index=False)
        main = matches[matches.day==day]
        for suffix,h in [('FanDuel',main),('alternates',one_sided(main,data['opening_props'],games))]:
            if len(h):
                h.drop(columns=['actual','win']).to_csv(path.parent/(path.name+'-'+suffix+'.csv'),index=False)
    else:
        rows = evaluate(f,z,fits,matches,prices,standalone(data,fd),[2026] if final else [2024,2025])
        intro = introduction(rows)
        print(intro.split('Opening US')[0],flush=True)
        write(path,rows,intro)
    print('Wrote',path)
    return 0


def run(day=None,final=False,url=None):
    end = day or (date(2026,12,15) if final else date(2026,6,30))
    if final:
        with (DATA/'final_runs.jsonl').open('a',encoding='ascii',newline='\n') as log:
            log.write(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),
                                      hash=fingerprint(),settings=SETTINGS))+'\n')
    print('Loading through',end,flush=True)
    data = postgres(url,end,bool(day)) if url else snapshot(end=end,project=bool(day))
    f,games = forecasts(data)
    if f.empty or (day and not (f.day==day).any()):
        print('No projectable games')
        return 1
    f,models = fit(f)
    name = str(day) if day else ('stage2-final' if final else 'stage2')
    return finish(data,f,models,games,DATA/'reports'/name,day,final)
