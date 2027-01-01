import math
import re
import time
from datetime import datetime, timedelta

import streamlit as st
from werkzeug.exceptions import BadRequest, Conflict

from ..web import data
from ..picks import rules
from ..picks.store import ET
from .db import read, transaction, search

CAUTIONS = {
    "no_spread": "Game spread unavailable",
    "untested_market": "Limited testing",
    "opponent_not_submitted": "Opponent report missing",
    "below_price_bar": "Below the price bar (FanDuel cut over 5%)",
    "cold_last_10": "Cold: chance lowered 1.5 points",
}


def now():
    return datetime.now(ET)


def et(value):
    if not value:
        return "Unknown time"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(ET).strftime("%b %d, %Y %I:%M %p ET")


def pct(value):
    return "—" if value is None else f"{value:.1%}"


def line(p):
    return f"{p['side']} {p['line']} {p['market'].replace('_', ' + ')}"


def words(value):
    return re.sub(r"^(official|bdl) ", "now ", value.replace("_", " "))


def pick(p, key, top=False):
    st.divider()
    if top:
        st.badge("Best in game", icon=":material/star:", color="orange")
    if st.button(p["name"], key=f"{key}-{p['player_id']}-{p['market']}", type="tertiary"):
        panel(p["player_id"])
    need = f"{math.floor(p['line'])+1}+" if p["side"] == "Over" else f"{math.ceil(p['line'])-1} or fewer"
    st.markdown(f"**{p['odds']:+}** · {line(p)} · needs {need}")
    st.progress(float(p["chance"]), text=f"Estimated chance · {pct(p['chance'])}")
    if t := p.get("trend"):
        st.caption(f"Last {t['games']}: {p['side'].lower()} {t['hits']} of {t['games']} (avg {t['average']})")
        if label := t.get("label"):
            st.badge(label.title(), color="red" if label == "cold" else "green")
    if (v := p.get("swing")) and v.get("cv") is not None:
        st.caption(f"Last 15: game-to-game swing {v['cv']:.0%}")
        if label := v.get("label"):
            st.badge(label.title(), color="blue" if label == "steady" else "violet")
    if p.get("cautions"):
        st.caption(" · ".join(CAUTIONS.get(x, words(x)) for x in p["cautions"]))


def slate(day, stamp):
    d = read(data.slate, day, stamp)
    age = d["age"]
    st.caption("No saved qualifying prices" if age is None else f"Oldest price {int(age)} min old")
    if age is not None and age > 20:
        st.warning("Prices or game times need updating. Refresh on Status.")
    return d


def tonight():
    stamp = now()
    d = slate(st.date_input("Date", stamp.date()), stamp)
    if any(c["change"] != "added" for c in d["changes"]):
        st.subheader("Since the last refresh")
        for c in d["changes"]:
            p = c["pick"]
            label = {"added": "New", "dropped": "Dropped", "price_moved": "Price moved"}[c["change"]]
            old = f"{c['previous']:+} → " if c.get("previous") else ""
            reasons = ", ".join(map(words, c.get("reasons", [])))
            st.write(f"**{label}:** {p['name']} · {line(p)} {old}{p['odds']:+} {reasons}")
    if not d["games"]:
        st.info("No games saved for this date.")
    top = rules.best(d["picks"])
    builder(d["games"], top)
    for g in d["games"]:
        picks = sorted((p for p in d["picks"] if p["game"] == g["game"]), key=rules.rank)
        with st.container(border=True):
            state = "Postponed" if g["postponed"] else "Started" if g["started"] else (
                "1 pick" if len(picks) == 1 else f"{len(picks)} picks")
            st.caption(f"{et(g['tip'])} · {state}")
            st.subheader(g["matchup"])
            if not picks or not g["available"]:
                st.write(g["reason"])
            for p in picks:
                pick(p, g["game"], p is top.get(g["game"]))


def combine(legs):
    """Combined price and estimated chance of a parlay, treating games as independent."""
    d = math.prod(rules.decimal(p["odds"]) for p in legs)
    return round(rules.american(d)), math.prod(p["chance"] for p in legs)


def builder(games, top):
    open_games = [g for g in games if g["game"] in top and g["available"]
                  and not g["started"] and not g["postponed"]]
    if not open_games:
        return
    with st.container(border=True):
        st.subheader("Best pick in each game")
        st.caption("Tick the legs you want in a multi-game parlay.")
        legs = []
        for g in open_games:
            p = top[g["game"]]
            label = f"{p['name']} · {line(p)} · {p['odds']:+} · {pct(p['chance'])}"
            if st.checkbox(label, key=f"best-{g['game']}", help=g["matchup"]):
                legs.append(p)
        if len(legs) >= 2:
            odds, chance = combine(legs)
            st.markdown(f"**{len(legs)} legs · about {odds:+} · estimated chance {pct(chance)}**")
            st.caption("Estimate only. Check the price in FanDuel. Under your rules, "
                       "parlays are tracking only unless a boost quote is GOOD.")


def finish(message):
    st.session_state.notice = message
    st.rerun()


def boost(d):
    st.subheader("Profit boost")
    st.caption(f"${d['spent']:.2f} logged · $20 nightly limit")
    games = {g["game"]: g["matchup"] for g in d["games"] if g["available"]}
    with st.form("boost_form"):
        percent = st.number_input("Boost (%)", .01, value=30., step=.01)
        legs = st.number_input("Minimum legs", 3, 6)
        minimum = st.number_input("Minimum odds", min_value=-1000000, value=None, step=1, format="%d")
        maximum = st.number_input("Maximum bet ($)", .01, value=6., step=.01)
        game = st.selectbox("Game", [None, *games], format_func=lambda k: games.get(k, "All upcoming games"))
        if st.form_submit_button("Rank games", disabled=not d["run_id"]):
            args = dict(run_id=d["run_id"], percent=percent, min_legs=legs, max_bet=maximum)
            if minimum is not None:
                args["min_odds"] = int(minimum)
            if game is not None:
                args["game"] = game
            st.session_state.terms = args
    if not d["run_id"]:
        st.info("Refresh on Status first.")
    args = st.session_state.get("terms")
    if not args or args["run_id"] != d["run_id"]:
        return
    options = read(data.calculate, now(), args, False)["options"]
    st.subheader("Best games for this boost" if options else "No games meet these terms.")
    for t in options:
        first = t["legs"][0]
        key = f"boost-{args}-{first['game']}"
        with st.container(border=True):
            st.caption(et(first["tip"]))
            st.subheader(games[first["game"]])
            for p in t["legs"]:
                pick(p, key)
            st.write(f"Lowest quote that's worth it **{t['lowest']:+}**")
            quote = st.number_input("FanDuel quote before boost", min_value=-1000000, value=None, step=1,
                                    format="%d", key=key)
            if quote is None:
                continue
            terms = dict(args, game=first["game"], quote=int(quote))
            checked = read(data.calculate, now(), terms, False)["options"]
            if not checked:
                st.warning("No match. Refresh and check the legs.")
                continue
            result = checked[0]
            amount = float(result["stake"] or 0)
            if amount:
                st.success(f"GOOD · Quote meets the target. Suggested stake ${amount:.2f}")
            else:
                st.warning("SKIP · " + (result.get("reason") or "Quote below the target. No suggested stake."))
            with st.form(f"log-{terms}"):
                stake = st.number_input("Actual stake ($)", .01, value=amount or None, step=.01)
                if st.form_submit_button("I placed this bet" if amount else "I placed it anyway"):
                    with transaction(write=True) as cur:
                        saved = data.calculate(cur, now(), dict(terms, stake=stake), True)
                    st.session_state.pop("terms", None)
                    finish(saved["warning"] or "Recorded in Results.")


def parlays():
    stamp = now()
    d = slate(stamp.date(), stamp)
    try:
        boost(d)
    except BadRequest:
        st.error("Check the boost, odds and stake.")
    except Conflict as exc:
        st.warning(exc.description)
    st.subheader("Tracking only, don't bet")
    tickets = {t["kind"]: t for t in d["parlays"]}
    for kind in ("3-leg", "4-leg", "5-leg", "lotto"):
        with st.container(border=True):
            st.subheader(kind)
            if t := tickets.get(kind):
                st.write(f"${t['stake']:.2f} pretend stake · {t['odds']:+}")
                if t.get("cautions"):
                    st.warning("Below +1000 target")
                for p in t["legs"]:
                    pick(p, kind)
            else:
                st.caption("No distinct ticket available.")
    bets(read(data.results)["bets"])


def merged(entries):
    severity = dict(zip(["Out", "Doubtful", "Questionable", "Day-To-Day", "Probable", "Available"], range(6)))
    rows, seen = [], {}
    for entry in entries:
        pid = entry["id"]
        if entry["source"] != "NBA" and pid is not None and pid in seen:
            if entry["status"] != seen[pid]["status"]:
                seen[pid]["other"] = entry["status"]
        else:
            row = dict(entry, name=" ".join(reversed(entry["name"].split(", ", 1))))
            rows.append(row)
            seen[pid] = row
    return sorted(rows, key=lambda x: (x["team"], severity.get(x["status"], 9), x["name"]))


def injuries():
    stamp = now()
    d = read(data.injuries, st.date_input("Date", stamp.date()), stamp)
    st.caption("Official report · " + et(d["report"]))
    if not d["report"] or stamp - datetime.fromisoformat(d["report"]) > timedelta(minutes=90):
        st.warning("Report missing or old. Refresh on Status.")
    query = st.text_input("Filter injuries").lower()
    if not d["games"]:
        st.info("No games saved.")
    for g in d["games"]:
        with st.container(border=True):
            st.subheader(g["matchup"])
            if g["missing"]:
                st.warning("No submission found · " + ", ".join(g["missing"]))
            found = False
            for x in merged(g["entries"]):
                if query not in f"{x['team']} {x['name']} {x['status']}".lower():
                    continue
                found = True
                st.caption(x["team"] + (" · BallDontLie only" if x["source"] != "NBA" else ""))
                color = "red" if x["status"] == "Out" else "green" if x["status"] in ("Available", "Probable") else "orange"
                st.write(f"{x['name']} · :{color}[{x['status']}]")
                if x.get("other"):
                    st.caption("BallDontLie says " + x["other"])
                if x["reason"]:
                    st.caption(x["reason"])
            if not found:
                st.caption("No matching entries.")


@st.dialog("Player details")
def panel(pid):
    d = read(data.player, pid, now())
    st.caption("Estimates are unproven.")
    st.subheader(d["name"])
    st.write(", ".join(f"{x['source']} · {x['status']}" for x in d["status"]) or "No injury entry found for tonight.")
    st.subheader("Last 10 played")
    if d["games"]:
        columns = ["Date", "PTS", "REB", "AST", "PRA", "MIN"]
        rows = d["games"] + [[f"{d['season']} avg", *d["avg"]]]
        st.dataframe([dict(zip(columns, row)) for row in rows], hide_index=True)
    else:
        st.caption("No games saved.")
    st.subheader("Tonight · Other books’ view")
    st.caption("These chances aren’t player projections. US FanDuel prices. Confirm in your FanDuel Ontario app.")
    for p in d["lines"]:
        st.write(f"{line(p)} · {p['odds']:+} · {pct(p['chance'])}")
    if not d["lines"]:
        st.caption("No recent lines. Refresh on Status.")


def players():
    query = st.text_input("Find a player", max_chars=80).strip()
    if query:
        matches = read(search, query)
        if not matches:
            st.info("No players found.")
        for pid, name in matches.items():
            if st.button(name, key=f"player-{pid}"):
                panel(pid)


def bets(rows):
    st.subheader("Logged bets")
    if not rows:
        st.caption("No bets logged.")
    for b in rows:
        with st.container(border=True):
            st.write(f"{b['date']} · ${b['stake']:.2f} at {b['odds']:+} · "
                     f"{b['detail']['percent']}% boost · {b['result'] or 'Pending'}")
            for p in b["detail"]["legs"]:
                st.caption(f"{p['name']} · {line(p)}")
            with st.popover("Remove"):
                if st.button("Remove this bet from results?", key=f"remove-{b['id']}"):
                    with transaction(write=True) as cur:
                        cur.execute("""update nba.bets set removed_at=%s where id=%s
                            and removed_at is null""", (now(), b["id"]))
                    finish("Bet removed.")


def record(x):
    if x["n"] or x["staked"]:
        st.write(f"{x['wins']} won · {x['losses']} lost" + (" · too few to judge" if x["few"] else ""))
        st.text(f"Settled stakes ${x['staked']:.2f} · Returned ${x['returned']:.2f}")
        st.text(f"Profit ${x['profit']:.2f} · Pending ${x['pending']:.2f}")
    else:
        st.write("Nothing settled yet" + (f" · ${x['pending']:.2f} pending" if x["pending"] else ""))


def results():
    d = read(data.results)
    st.subheader("Real money")
    record(d["real"])
    bets(d["bets"])
    st.subheader("Paper · Tracking only, don't bet")
    for kind, row in d["paper"].items():
        with st.container(border=True):
            st.markdown(f"**{kind}**")
            record(row)
    if not d["paper"]:
        st.caption("No paper tickets yet.")
    st.subheader("Pick accuracy")
    p = d["picks"]
    st.write(f"{p['n']} settled picks" + (" · too few to judge" if p["few"] else ""))
    st.write(f"Hit rate {pct(p['hit'])} · Average predicted {pct(p['chance'])}")
    if d["groups"] and p["n"]:
        st.caption("Profit is per $1 on each pick as a single bet. Groups under 30 picks are too few to judge.")
    for g in d["groups"]:
        with st.expander(g["title"]):
            st.dataframe([{"Group": r["label"], "Picks": r["n"], "Won": r["wins"],
                           "Hit rate": pct(r["hit"]), "Predicted": pct(r["chance"]),
                           "Profit per $1": f"{r['units']:+.2f}",
                           "Note": "Too few" if r["few"] else ""} for r in g["rows"]],
                         hide_index=True)
    if d["groups"] and p["n"]:
        combine_groups(d)


def combine_groups(d):
    titles = [g["title"] for g in d["groups"]]
    with st.container(border=True):
        st.markdown("**Combine two groups**")
        left, right = st.columns(2)
        a = left.selectbox("First group", titles, index=titles.index("Best in game"), key="combo_a")
        b = right.selectbox("Second group", [t for t in titles if t != a], key="combo_b")
        rows = data.cross(d["groups"], d["labelled"], a, b)
        if not rows:
            st.caption("No settled picks have both labels yet.")
            return
        st.dataframe([{a: r["first"], b: r["second"], "Picks": r["n"], "Won": r["wins"],
                       "Hit rate": pct(r["hit"]), "Predicted": pct(r["chance"]),
                       "Profit per $1": f"{r['units']:+.2f}",
                       "Note": "Too few" if r["few"] else ""} for r in rows], hide_index=True)
        st.caption("When a chosen group needs past games, picks without enough of them are left out. "
                   "With this many combinations, "
                   "a few will look very good or very bad by luck alone, so judge only groups of 30 or more.")


def status():
    with transaction() as cur:
        latest = cur.execute("select max(as_of) from nba.pick_runs where not replay").fetchone()[0]
        credits = cur.execute("""select requests_remaining from nba.api_calls
            where provider='odds_api' and requests_remaining is not null
            order by fetched_at desc,id desc limit 1""").fetchone()
        table, dispatch = cur.execute("""select to_regclass('nba.auto_runs'),
            to_regprocedure('nba.dispatch(boolean)')""").fetchone()
        running = False
        rows = []
        if table:
            running = cur.execute("select exists(select from nba.auto_runs where status='running' and started_at>now()-interval '15 minutes')").fetchone()[0]
            cur.execute("""select started_at, finished_at, trigger, action, reason, status,
                message, credits_remaining, pick_run_id from nba.auto_runs order by started_at desc limit 10""")
            names = [col.name for col in cur.description]
            for row in cur:
                item = dict(zip(names, row))
                for key in ("started_at", "finished_at"):
                    item[key] = et(item[key]) if item[key] else "—"
                for key in ("message", "reason"):
                    if re.search(r"(?i)://|password|passcode|token|api.?key|authorization", item[key] or ""):
                        item[key] = "Details hidden"
                rows.append(item)
    st.write("Latest pick run · " + et(latest))
    st.metric("Odds API credits left", credits[0] if credits else "Unknown")
    if st.button("Refresh now"):
        if running:
            st.warning("A refresh is already running.")
        elif time.time() < st.session_state.get("requested", 0) + 600:
            st.warning("Wait 10 minutes between refresh requests.")
        elif not dispatch:
            st.warning("Refresh setup is not finished.")
        else:
            with transaction(write=True) as cur:
                request = cur.execute("select nba.dispatch(true)").fetchone()[0]
            if request is None:
                st.warning("Refresh setup is not finished.")
            else:
                st.session_state.requested = time.time()
                st.success("Refresh requested.")
    st.subheader("Automatic runs")
    if not table:
        st.info("Automatic runs not set up yet")
    elif rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.caption("No automatic runs yet.")
