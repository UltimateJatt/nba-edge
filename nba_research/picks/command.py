from datetime import datetime, date
import json
from math import isfinite

import psycopg

from .rules import CONFIG
from .store import ET, grade, run


def arguments(sub):
    for name in ("picks","boost","grade"):
        p = sub.add_parser(name)
        p.add_argument("--date",type=date.fromisoformat,required=name=="grade")
        if name=="grade":
            continue
        p.add_argument("--at",type=datetime.fromisoformat)
        p.add_argument("--json",action="store_true")
        if name=="boost":
            p.add_argument("--percent",type=float,required=True)
            p.add_argument("--min-legs",type=int,required=True)
            p.add_argument("--max-bet",type=float,default=CONFIG["boost"])
            for arg in ("min-odds","min-leg-odds","game","quote"):
                p.add_argument("--"+arg,type=int)


def words(items):
    return ", ".join(x.replace("_"," ") for x in items)


def describe(p):
    return (f'{p["name"]}, {p["matchup"]} (game {p["game"]}, {p["tip"][11:16]} ET), '
            f'{p["side"]} {p["line"]:g} {p["market"].replace("_"," + ")} '
            f'{p["odds"]:+d}, estimated {p["chance"]:.1%} ({p["method"]}, unproven)'
            + (" - "+words(p["cautions"]) if p["cautions"] else ""))


def show(data,boost):
    print(f'Run {data["run_id"]} for {data["date"]}, as of {data["as_of"]:%Y-%m-%d %H:%M} ET')
    print(data["notice"])
    if not data["picks"]:
        print("No picks.")
    for p in data["picks"]:
        print(describe(p))
    for reason,n in data["counts"].items():
        print(words([reason]),n)
    if boost and not any(t["kind"]=="boost" for t in data["parlays"]):
        print("No game meets the boost terms.")
    for t in data["parlays"]+data["alternatives"]:
        if t in data["alternatives"]:
            print("Alternative only")
        if t["kind"]!="boost":
            print("Tracking only, don't bet")
        print(f'{t["kind"]} unproven, ${t["stake"]:g} at {t["odds"]:+d}, '
              f'chance {t["chance"]:.1%}, estimated return {t["ev"]:+.1%}, '
              f'payout ${t["payout"]:.2f}',words(t["cautions"]))
        if t["kind"]=="boost":
            print(words([t["status"]]),f'Lowest good quote {t["lowest"]:+d}')
            if t["quote"] is None:
                print("Same-game product price is only a guess.")
        for p in t["legs"]:
            print("  ",describe(p))
    for change in data["changes"]:
        print(words([change["change"]]),describe(change["pick"]),
              words(change.get("reasons",[])),change.get("previous",""))


def show_grade(report):
    for table,rows in report.items():
        n = len(rows)
        print(f"unproven {table} n={n}",end=" ")
        if n:
            wins,chances,nets,stakes = zip(*rows)
            roi = sum(x*y for x,y in zip(nets,stakes))/sum(stakes)
            print(f"hit rate {sum(wins)/n:.1%}, predicted {sum(chances)/n:.1%}, return {roi:+.1%}")
        else:
            print("No settled wins or losses.")


def execute(args,url,parser):
    terms = None
    if args.cmd=="boost":
        if not CONFIG["min_legs"]<=args.min_legs<=6 or not all(isfinite(x) and x>0 for x in
                (args.percent,args.max_bet)):
            parser.error("Use three to six legs and positive percent and maximum bet")
        if any(x is not None and abs(x)<100 for x in (args.min_odds,args.min_leg_odds,args.quote)):
            parser.error("Use American odds")
        if args.quote is not None and args.game is None:
            parser.error("Specify --game for a quote")
        terms = {k:v for k,v in vars(args).items() if k not in ("cmd","date","at","json")}
    with psycopg.connect(url) as conn:
        cur = conn.cursor()
        cur.execute("set transaction isolation level repeatable read")
        if args.cmd=="grade":
            show_grade(grade(cur,args.date))
            return 0
        t = args.at or datetime.now(ET)
        if not t.tzinfo:
            t = t.replace(tzinfo=ET)
        data = run(cur,args.date or t.astimezone(ET).date(),t,args.at is not None,terms)
    data["notice"] = "US FanDuel prices. Confirm in your FanDuel Ontario app."
    if args.json:
        print(json.dumps(data,default=str))
    else:
        show(data,bool(terms))
    return 0
