from collections import Counter, defaultdict
from math import ceil, exp, log, prod
from statistics import mean, stdev

CONFIG = dict(version="3.3", chance=.6, freshness=20, books=3, slope=.948, intercept=-.237,
              low=1.3333, high=1.6667, floor=-.12, bar=-.05, games=10, minutes=15, spread=9,
              limit=3, stakes=[5,4,3], lotto=2, target=11, minimum=4, maximum=8,
              boost=6, cap=20, min_legs=3, trend=10, cold=2, hot=9, cut=.015, step=.01,
              swing=15, steady=.38, swingy=.50, minutes_games=10)
STATS = {"points":"pts", "rebounds":"reb", "assists":"ast"}
TESTED = {*STATS, "points_rebounds_assists"}
MARKETS = TESTED | {"points_rebounds","points_assists","rebounds_assists"}


def decimal(a):
    return 1 + (a/100 if a>0 else -100/a)


def american(d):
    return (d-1)*100 if d>=2 else -100/(d-1)


def estimate(books, alt, side):
    values = []
    for vendor, pair in books.items():
        if vendor=="fanduel" or not pair[side]:
            continue
        p = 1/decimal(pair[side])
        if alt:
            values.append(p)
        elif pair[1-side]:
            values.append(p/(p+1/decimal(pair[1-side])))
    if len(values)<CONFIG["books"]:
        return None
    p = mean(values)
    if alt:
        p = 1/(1+exp(-CONFIG["slope"]*log(p/(1-p))-CONFIG["intercept"]))
    return p


def record(player, market, line, side):
    # Last-10 games against this line. Only a cold over had an effect in both seasons.
    games = player.get("recent") or []
    if len(games) < CONFIG["trend"]:
        return None
    values = [sum(float(g.get(STATS[k]) or 0) for k in market.split("_")) for g in games[:CONFIG["trend"]]]
    hits = sum(v>line if side=="Over" else v<line for v in values)
    label = None
    if side=="Over":
        label = "cold" if hits<=CONFIG["cold"] else "hot" if hits>=CONFIG["hot"] else None
    return dict(hits=hits, games=len(values), average=round(mean(values),1), label=label)


def total(game, market):
    return sum(float(game.get(STATS[k]) or 0) for k in market.split("_"))


def swing(player, market):
    # How much the stat moves game to game (last 15 played), plus foul rate and minutes steadiness.
    # Display and tracking only: steady players looked better on alternates, but it is unproven.
    games = player.get("recent") or []
    result = {}
    window = games[:CONFIG["minutes_games"]]
    if len(window)==CONFIG["minutes_games"]:
        result["minutes_sd"] = round(stdev(float(g.get("minutes") or 0) for g in window),1)
    games = games[:CONFIG["swing"]]
    if len(games)<CONFIG["swing"]:
        return result or None
    values = [total(g,market) for g in games]
    average = mean(values)
    cv = stdev(values)/average if average else None
    minutes = sum(float(g.get("minutes") or 0) for g in games)
    result.update(cv=None if cv is None else round(cv,3),
                  fouls=round(36*sum(float(g.get("pf") or 0) for g in games)/minutes,2) if minutes else None,
                  label=None if cv is None else "steady" if cv<=CONFIG["steady"] else "swingy" if cv>CONFIG["swingy"] else None)
    return result


def key(p):
    return tuple(p[k] for k in ("game","player_id","market","line","side"))


def rank(p):
    # Picks aim to hit: most likely first (to the nearest point), then the price
    # closest to the other books, since FanDuel's dearer overs hit less often.
    return (-round(p["chance"]/CONFIG["step"]),-p["ev"],p["player_id"],p["market"],p["line"],p["side"],p["game"])


def value(p):
    # Boosts are real money, so their legs go by estimated return first.
    return (-p["ev"],-p["chance"],p["player_id"],p["market"],p["line"],p["side"],p["game"])


def select(game, players, spread, prices):
    counts, rejected, accepted, boostable = Counter(), {}, {}, {}
    leaders = {}
    for p in players.values():
        if p["eligible"] and p["played"]:
            team = p["team"]
            leaders[team] = max(leaders.get(team,0),p["points"])
    for (pid,market,line,kind), books in sorted(prices.items()):
        if "fanduel" not in books:
            continue
        alt = kind=="alternate"
        player = players[pid]
        for i,side in enumerate(("Over","Under")):
            odds = books["fanduel"][i]
            if not odds or (alt and i):
                continue
            d = decimal(odds)
            chance = estimate(books,alt,i)
            trend = record(player,market,line,side) if market in MARKETS else None
            variation = swing(player,market) if market in MARKETS else None
            if chance is not None and trend and trend["label"]=="cold":
                chance -= CONFIG["cut"]
            identity = (game["game"],pid,market,line,side)
            reasons = player["reasons"].copy()
            if not player["eligible"] and not reasons:
                reasons.append("ineligible")
            if market not in MARKETS:
                reasons.append("unsupported_market")
            if not alt and not all(books["fanduel"]):
                reasons.append("one_sided_main")
            if not CONFIG["low"]<=d<=CONFIG["high"]:
                reasons.append("price_out_of_range")
            if chance is None:
                reasons.append("too_few_books")
            else:
                if chance < CONFIG["chance"]:
                    reasons.append("low_chance")
                if chance*d < 1+CONFIG["floor"]:
                    reasons.append("low_return")
            if player["played"]<CONFIG["games"]:
                reasons.append("too_few_games")
            if player["minutes"]<CONFIG["minutes"]:
                reasons.append("low_minutes")
            if spread is not None and abs(spread)>=CONFIG["spread"] and not i:
                favorite = game["home"] if spread<0 else game["away"]
                if player["team"]==favorite and player["points"]==leaders.get(favorite):
                    reasons.append("blowout_top_scorer")
            if identity in accepted:
                reasons.append("duplicate_method")
            if reasons:
                counts.update(reasons)
                rejected.setdefault(identity,reasons)
                if reasons!=["low_return"]:
                    continue
            cautions = player["cautions"].copy()
            if spread is None:
                cautions.append("no_spread")
            if not alt or market not in TESTED:
                cautions.append("untested_market")
            if chance*d < 1+CONFIG["bar"]:
                cautions.append("below_price_bar")
            if trend and trend["label"]=="cold":
                cautions.append("cold_last_10")
            # A boost can cover the markup, so its legs skip only the return floor.
            target = boostable if reasons else accepted
            target[identity] = dict(game | player, player_id=pid, market=market, line=line,
                side=side, method="alternate" if alt else "main", odds=odds, decimal=d,
                chance=chance, ev=chance*d-1, cautions=cautions, label="unproven",
                spread=spread, books=books, trend=trend, swing=variation)
    pool = sorted(accepted.values(),key=rank)
    picks = distinct(pool,CONFIG["limit"])
    for p in pool:
        if p not in picks:
            reason = "same_player" if any(q["player_id"]==p["player_id"] for q in picks) else "game_limit"
            rejected[key(p)] = [reason]
            counts[reason] += 1
    return picks,sorted((boostable|accepted).values(),key=rank),counts,rejected


def distinct(pool,n):
    chosen = {}
    for p in pool:
        chosen.setdefault(p["player_id"],p)
        if len(chosen)==n:
            break
    return list(chosen.values())


def slate(picks,options):
    tickets = parlays(picks) + options[:1]
    if sum(t["stake"] for t in tickets)>CONFIG["cap"]:
        raise ValueError("Slate exceeds stake cap")
    return tickets


def ticket(kind,legs,stake,percent=0,quote=None):
    chance = prod(p["chance"] for p in legs)
    raw = prod(p["decimal"] for p in legs)
    base = decimal(quote) if quote is not None else raw
    d = 1+(base-1)*(1+percent/100)
    return dict(kind=kind,legs=legs,stake=stake,product=raw,base=base,decimal=d,
                odds=round(american(d)),chance=chance,ev=chance*d-1,payout=stake*d,
                status="unquoted" if kind=="boost" else "ready",label="unproven",cautions=[])


def best(picks):
    # The top-ranked pick in each game: the legs to carry into a multi-game parlay.
    top = {}
    for p in sorted(picks,key=rank):
        top.setdefault(p["game"],p)
    return top


def parlays(picks):
    rows = list(best(picks).values())
    result = []
    for n,stake in enumerate(CONFIG["stakes"],3):
        if len(rows)>=n:
            start = 3 if n==4 and len(rows)>=7 else 0
            result.append(ticket(str(n)+"-leg",rows[start:start+n],stake))
    if len(rows)<CONFIG["minimum"]:
        return result
    for n in range(CONFIG["minimum"],min(CONFIG["maximum"],len(rows))+1):
        lotto = ticket("lotto",rows[:n],CONFIG["lotto"])
        if lotto["decimal"]>=CONFIG["target"]:
            break
        lotto["cautions"].append("below_1000")
    if all(t["legs"]!=lotto["legs"] for t in result):
        result.append(lotto)
    return result


def boosts(pool,percent,min_legs,max_bet,min_odds=None,min_leg_odds=None,game=None,quote=None):
    if quote is not None and game is None and len({p["game"] for p in pool})>1:
        raise ValueError("A quote requires a single game")
    if min_legs<CONFIG["min_legs"] or max_bet<=0 or percent<=0:
        raise ValueError("Invalid boost terms")
    groups = defaultdict(list)
    for p in sorted(pool,key=value):
        if game is not None and game!=p["game"]:
            continue
        if min_leg_odds is None or p["decimal"]>=decimal(min_leg_odds):
            groups[p["game"]].append(p)
    result = []
    for rows in groups.values():
        legs = distinct(rows,min_legs)
        if len(legs)<min_legs:
            continue
        t = ticket("boost",legs,min(max_bet,CONFIG["boost"]),percent,quote)
        if min_odds and t["base"]<decimal(min_odds):
            continue
        threshold = 1+(1/t["chance"]-1)/(1+percent/100)
        if min_odds:
            threshold = max(threshold,decimal(min_odds))
        lowest = ceil(american(threshold)-1e-10)
        t.update(lowest=100 if lowest>=-100 and lowest<100 else lowest,
                 status="needs_quote" if quote is None else "good" if t["ev"]>=0 else "skip",
                 percent=percent,quote=quote,min_odds=min_odds,min_leg_odds=min_leg_odds,
                 max_bet=max_bet,min_legs=min_legs)
        result.append(t)
    return sorted(result,key=lambda t:-t["ev"])


def grade(p,box):
    if box is None:
        return None
    minutes,stats = box.get(p["player_id"],(0,{}))
    if not minutes:
        return "void"
    values = [stats.get(STATS[k]) for k in p["market"].split("_")]
    if None in values:
        return None
    total = sum(values)
    if total==p["line"]:
        return "push"
    return "win" if (total>p["line"])==(p["side"]=="Over") else "loss"


def settle(t,results):
    if None in results:
        return None,None
    if "loss" in results:
        return "loss",-1
    wins = [p for p,r in zip(t["legs"],results) if r=="win"]
    if not wins:
        return "void",0
    d = t["decimal"] if len(wins)==len(results) else prod(p["decimal"] for p in wins)
    return "win", (d-1)*(1+t.get("percent",0)/100 if len(wins)<len(results) else 1)
