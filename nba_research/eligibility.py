"""As-of gates. Only an observed roster can establish membership."""
from datetime import timedelta

BLOCKED = {"Out","Doubtful","Questionable"}


def evaluate(now, player, team, sides, roster_at, report_at, submitted, official, bdl,
             tip, state, postponed, uncertain=False, *, bdl_seen=None,
             opponent_submitted=True, unmatched_g_league=False):
    reasons, cautions = [], []
    if not team or team not in sides:
        reasons.append("wrong_team")
    if not roster_at or not timedelta() <= now-roster_at <= timedelta(hours=24):
        reasons.append("stale_roster")
    if not report_at:
        reasons.append("missing_report")
    elif not timedelta() <= now-report_at <= timedelta(minutes=90):
        reasons.append("stale_report")
    if not submitted:
        reasons.append("not_submitted")
    if uncertain:
        reasons.append("incomplete_report")
    if not opponent_submitted:
        cautions.append("opponent_not_submitted")
    if unmatched_g_league:
        cautions.append("unmatched_g_league")
    def bdl_blocks(pid):
        status = bdl.get(pid)
        seen = (bdl_seen or {}).get(pid)
        return status=="Out" or (status in BLOCKED and
            (pid not in official or not report_at or not seen or report_at < seen <= now))

    status = official.get(player)
    if player in official and status not in ("Available","Probable"):
        reasons.append("official_"+status.lower() if status in BLOCKED else "unknown_status")
    if status=="Probable":
        cautions.append("probable")
    if bdl_blocks(player):
        reasons.append("bdl_"+bdl[player].lower())
    elif bdl.get(player)=="Day-To-Day" and submitted and not status:
        cautions.append("day_to_day")
    if postponed:
        reasons.append("postponed")
    if state!="scheduled" or not tip or tip<=now:
        reasons.append("started_or_unknown")
    unavailable = {pid for pid,s in official.items() if s in BLOCKED}
    unavailable.update(pid for pid in bdl if bdl_blocks(pid))
    return dict(eligible=not reasons,reasons=reasons,cautions=cautions,
                unavailable_teammates=sorted(unavailable-{player}))


def context(cur, game, now, historical=False):
    """Everything the gate needs for one game, read once for all its players."""
    interval = " first_seen_at<=%s and (closed_at is null or closed_at>%s)"
    game_row = cur.execute("""select game_date,home_team_id,visitor_team_id,
        scheduled_tip_utc,status_state,postponed from nba.games join nba.game_state_log
        using(game_id) where game_id=%s and """+interval,(game,now,now)).fetchone()
    day,home,away,tip,state,postponed = game_row or (None,)*6
    roster_at = cur.execute("select max(observed_at) from nba.roster_checks where observed_at<=%s",
                            (now,)).fetchone()[0]
    roster = dict(cur.execute("select player_id,team_id from nba.player_team_log where"+interval,(now,now)))
    injuries = list(cur.execute("""select player_id,status,
            case when last_seen_at<=%s then last_seen_at else coalesce(
                (select max(observed_at) from nba.injury_confirmations
                 where injury_id=i.id and observed_at<=%s),first_seen_at) end
            from nba.injury_log i where"""+interval,(now,now,now,now)))
    report = cur.execute("select id,report_at from nba.latest_report(%s,%s)",
                         (now,historical)).fetchone()
    rid,stamp = report or (None,None)
    rows = cur.execute("""select team_id,submitted,player_name,player_id,status,reason
        from nba.report_teams left join nba.report_entries using(report_id,game_date,team_name)
        where report_id=%s and game_date=%s and team_id in (%s,%s)""",(rid,day,home,away)).fetchall()
    return home,away,tip,state,postponed,roster_at,roster,injuries,stamp,rows


def load(cur, player, game, now, historical=False, shared=None):
    home,away,tip,state,postponed,roster_at,roster,injuries,stamp,rows = (
        shared or context(cur,game,now,historical))
    team = roster.get(player)
    bdl, seen = {}, {}
    for pid, status, observed in injuries:
        if roster.get(pid)==team:
            bdl[pid], seen[pid] = status, observed
    submitted = {tid for tid,ok,*_ in rows if ok}
    opponent = away if team==home else home
    official = {}
    uncertain = g_league = False
    for tid, _, name, pid, status, reason in rows:
        if tid!=team or name is None:
            continue
        if pid is None and (reason or "").startswith("G League"):
            g_league = True
        elif pid is None or pid in official or roster.get(pid)!=team:
            uncertain = True
        else:
            official[pid] = status
    return evaluate(now,player,team,(home,away),roster_at,stamp,team in submitted,
                    official,bdl,tip,state,postponed,uncertain,bdl_seen=seen,
                    opponent_submitted=opponent in submitted,unmatched_g_league=g_league)
