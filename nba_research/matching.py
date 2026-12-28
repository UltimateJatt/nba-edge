import re
import unicodedata

from psycopg.types.json import Jsonb
from .normalize import issue


def compact(value):
    text = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in text if c.isalnum()).replace("losangelesclippers", "laclippers")


def parts(name):
    # Remove suffix punctuation before interpreting a comma as Last, First.
    name = re.sub(r",?\s*\b(?:jr|sr|iii|ii|iv)\.?(?=\s*(?:,|$))", "", name.strip(), flags=re.I)
    if "," in name:
        last, first = name.split(",", 1)
    else:
        first, _, last = name.rpartition(" ")
    return compact(first), re.sub("(jr|sr|iii|ii|iv)$", "", compact(last))


def canonical(name):
    return "".join(parts(name))


def resolve(name, roster, teams, aliases=None, official=False):
    pool = {pid: full for pid, (team, full) in roster.items() if team in teams}
    alias = (aliases or {}).get(name)
    if alias in pool:
        return [alias], "alias"
    first, last = parts(name)
    exact = sorted(pid for pid, full in pool.items() if first+last and canonical(full)==first+last)
    if exact:
        return exact, "exact" if len(exact)==1 else None
    same = {}
    for pid, full in pool.items():
        other, surname = parts(full)
        if last and surname==last:
            same[pid] = other
    prefix = sorted(pid for pid, other in same.items()
                    if min(len(first), len(other)) >= 3 and
                    (first.startswith(other) or other.startswith(first)))
    if prefix:
        return prefix, "prefix" if len(prefix)==1 else None
    if official and len(same)==1:
        return list(same), "surname_only"
    return sorted(same) if official else [], None


def candidates(name, roster, teams):
    return resolve(name, roster, teams)[0]


def aliases_for(cur, provider):
    return dict(cur.execute("select name,player_id from nba.player_aliases where provider=%s", (provider,)))


def directory(cur):
    teams = {compact(name): tid for tid, name in cur.execute(
        "select team_id,full_name from nba.teams where is_current")}
    roster = {pid: (tid, name) for pid, tid, name in cur.execute(
        "select player_id,current_team_id,first_name||' '||last_name from nba.players where is_active")}
    return teams, roster


def save_matches(cur, audit, provider, matches, methods):
    rows = []
    for name, ids in matches.items():
        status = "confirmed" if methods[name] else "quarantined"
        if status == "quarantined":
            audit.add([issue("warning", "player_unmatched", provider, name, candidates=ids)])
        if methods[name]=="surname_only":
            audit.add([issue("warning", "surname_only", provider, name, player_id=ids[0])])
        rows.append((provider, name, name, ids[0] if methods[name] else None, status, Jsonb(ids), methods[name]))
    cur.executemany("""insert into nba.player_xref
        (provider,external_id,external_name,player_id,status,candidates,decided_by,decided_at)
        values (%s,%s,%s,%s,%s,%s,%s,now()) on conflict(provider,external_id)
        do update set player_id=excluded.player_id,status=excluded.status,
        candidates=excluded.candidates,decided_by=excluded.decided_by,decided_at=now()""", rows)
