"""Scope results at read time, including when projecting a historical slate."""
from datetime import date
import pandas as pd
from ..snapshot import OUT, QUERIES, DECIMALS

TABLES = ('games','game_state','box_stats','lineups','injury_reports',
          'report_entries','report_teams','opening_props','opening_game_odds')


def _load(read, end, project):
    games = read('games', [('game_date','<=',end)])
    ids = games.game_id.tolist()
    prior = games.loc[games.game_date < end,'game_id'].tolist() if project else ids
    data = dict(games=games)
    for name in TABLES[1:]:
        if name.startswith('report'):
            filters = [('game_date','<=',end)]
        elif name == 'injury_reports':
            filters = []
        else:
            filters = [('game_id','in', prior if name in ('box_stats','lineups') else ids)]
        cols = ['game_id','scheduled_tip_utc','status_state'] if name=='game_state' else None
        data[name] = read(name,filters,cols)
    return data


def snapshot(path=OUT, end=date(2026,6,30), project=False):
    def read(name,filters,columns=None):
        return pd.read_parquet(path / (name+'.parquet'),filters=filters or None,columns=columns)
    return _load(read,end,project)


def postgres(url,end,project=False):
    import psycopg
    with psycopg.connect(url) as conn:
        def read(name,filters,columns=None):
            sql = 'select '+(','.join(columns or ['*']))+' from ('+QUERIES[name]+') t'
            args = ()
            if filters:
                key,op,val = filters[0]
                sql += ' where '+key+(' = any(%s)' if op=='in' else ' <= %s')
                args = (val,)
            cur = conn.execute(sql,args)
            df = pd.DataFrame(cur.fetchall(),columns=[x.name for x in cur.description])
            for key in DECIMALS.intersection(df):
                df[key] = df[key].astype(float)
            return df
        return _load(read,end,project)
