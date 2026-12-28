"""Forecast both teams before admitting any results for the day."""
from collections import defaultdict
import json
import numpy as np
import pandas as pd

STATS = ['minutes','points','rebounds','assists','threes','points_rebounds_assists',
         'points_rebounds','points_assists','rebounds_assists']
PARTS = [[0],[1],[2],[3],[4],[1,2,3],[1,2],[1,3],[2,3]]
PRIORS = np.array([[.45,.11,.17,.065],[.45,.17,.09,.055],[.45,.29,.07,.025]])


def expand(x):
    m,p,r,a,t = x
    return np.array([m,p,r,a,t,p+r+a,p+r,p+a,r+a])


def profile(hist,season,day):
    x = np.array([h[2] for h in hist])
    recent = x[-10:].mean(0)
    current = x[-sum(h[0]==season for h in hist):].mean(0)
    career = x.sum(0)
    role = 2 if career[2]>.24*career[0] else int(career[3]<.13*career[0])
    w = .91**np.arange(min(len(x),40))[::-1]
    weighted = w @ x[-40:]
    prior = (career[1:5]+200*PRIORS[role])/(career[0]+200)
    rates = (weighted[1:5]+100*prior)/(weighted[0]+100)
    rest = (day-hist[-1][1]).days
    starts = np.mean([h[3] for h in hist[-5:]])
    return current,recent,role,rates,starts,rest,x[-10:].std(0),x[-5:].min(0),x[-5:].max(0),np.mean([h[4] for h in hist[-10:]])


def forecasts(d):
    games = d['games'].merge(d['game_state'],how='left').sort_values(['game_date','game_id'])
    games['cut'] = games.scheduled_tip_utc-pd.Timedelta(hours=1)
    reports = d['injury_reports'].sort_values('report_at')
    entries,submitted = {},set()
    for e in d['report_entries'].itertuples():
        entries[e.report_id,e.game_date,e.player_id] = e.status
    for e in d['report_teams'].itertuples():
        if e.submitted:
            submitted.add((e.report_id,e.game_date,e.team_id))
    boxes = defaultdict(list)
    for b in d['box_stats'].merge(d['lineups'],how='left').itertuples():
        boxes[b.game_id].append(b)
    hist,rosters,teamlog = defaultdict(list),defaultdict(dict),defaultdict(list)
    team = {}
    rows,labels = [],[]
    for day,slate in games.groupby('game_date'):
        recent_day = day-pd.Timedelta(days=14)
        if day.day<=7 and day.weekday()==0:
            print('Forecasting',day,flush=True)
        for g in slate.itertuples():
            if pd.isna(g.cut):
                continue
            i = reports.report_at.searchsorted(g.cut,side='right')-1
            rid = reports.id.iloc[i] if i>=0 else None
            weak = i<0 or g.cut-reports.report_at.iloc[i]>pd.Timedelta(hours=6) or (
                reports.report_at.iloc[i].tz_convert('America/Toronto').date()<day)
            for tid,opp in [(g.home_team_id,g.visitor_team_id),(g.visitor_team_id,g.home_team_id)]:
                roster = []
                for pid,last in rosters[tid].items():
                    if team[pid]!=tid or not hist[pid] or len(teamlog[tid])-last>5:
                        continue
                    status = entries.get((rid,day,pid),'Unlisted')
                    prob = {'Out':0,'Doubtful':.005,'Questionable':.53,'Probable':.92}.get(status,.95)
                    prob *= min(1,.38+.14*sum(h[1]>=recent_day for h in hist[pid])) if len(teamlog[tid]) and teamlog[tid][-1][0]==g.season else 1
                    roster.append((pid,status,prob,*profile(hist[pid],g.season,day)))
                if not roster:
                    continue
                previous = [h[3] for h in teamlog[tid][-10:] if h[0]==g.season]
                # Shrink matchup toward league means. Pace proxy is FGA + .44 FTA + TO - OREB.
                logs = teamlog[opp][-30:]
                pace = (sum(h[1] for h in logs+teamlog[tid][-30:])+2000)/(20+len(logs)+min(30,len(teamlog[tid])))
                allowance = (sum((h[2] for h in logs),np.zeros(4))/[114,44,26,13]+30)/(30+len(logs))
                factor = .5*allowance+.5*pace/100
                for pid,status,q,s,l,role,r,start,rest,sd,low,high,used in roster:
                    blend = (s+l)/2
                    roll = sum(a.get(pid,0) for a in previous)/len(previous) if len(previous)>=3 else 0
                    match = expand([blend[0],*(blend[0]*r*factor)])
                    rows.append((day,g.season,g.game_id,tid,pid,weak,(rid,day,tid) in submitted,
                                 status,len(hist[pid]),role,start,min(rest,30),roll,q,used,*s,*l,*blend,
                                 *match,*sd,*low,*high))
        for g in slate.itertuples():
            if g.status_state!='final':
                continue
            rotation = defaultdict(dict)
            totals = defaultdict(lambda:np.zeros(5))
            for b in boxes[g.game_id]:
                pid,tid = b.player_id,b.team_id
                team[pid] = tid
                rosters[tid][pid] = len(teamlog[tid])+1
                if not b.minutes>0:
                    continue
                rotation[tid][pid] = b.minutes
                z = json.loads(b.stats)
                x = expand([b.minutes,*[z[k] or 0 for k in ('pts','reb','ast','fg3m')]])
                totals[tid] += [z['fga']+.44*z['fta']+z['turnover']-z['oreb'],*x[1:5]]
                started = b.minutes>=28 if pd.isna(b.starter) else b.starter
                used = (z['fga']+.44*z['fta']+z['turnover'])/b.minutes
                hist[pid].append((g.season,day,x,started,used))
                labels.append((g.game_id,pid,*x))
            for tid,opp in [(g.home_team_id,g.visitor_team_id),(g.visitor_team_id,g.home_team_id)]:
                teamlog[tid].append((g.season,totals[tid][0],totals[opp][1:],rotation[tid]))
    cols = 'day season game_id team_id player_id weak_injury_info submitted status n role start rest roll play used'.split()
    df = pd.DataFrame(rows,columns=cols+[a+b for a in 'slbodiu' for b in STATS])
    keys = ['game_id','player_id']
    return df.merge(pd.DataFrame(labels,columns=keys+STATS),how='left',on=keys),games
