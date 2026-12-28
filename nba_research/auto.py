"""Eastern slate scheduler. All clocks and history timestamps are timezone aware."""
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, date, UTC

import psycopg

from . import collector, config, odds
from .picks import store

ET = store.ET
MIN = timedelta(minutes=1)


@dataclass
class History:
    picks: tuple = ()
    collected: datetime | None = None
    graded: datetime | None = None
    pending: dict[date, datetime | None] = field(default_factory=dict)
    blocked: bool = False
    unavailable: tuple = ()
    failed: int = 0


def decide(now, tips, history, force=False):
    """Return actions and grading dates. Tips include earlier games on today's slate."""
    local = now.astimezone(ET)
    slot = local.replace(hour=16 if local.hour >= 16 else 12, minute=0, second=0, microsecond=0)
    morning = slot.replace(hour=9)
    actions = []
    days = []
    last = max(history.picks, default=None)
    future = [t for t in tips if t > now and t not in history.unavailable]
    if future and len(history.picks)+history.failed < 4 and (force or not history.blocked):
        first = min(tips)
        for tip in future:
            if force or (20*MIN <= tip-now <= 75*MIN and (
                    # First group: refresh unless one already ran inside its window
                    # (an afternoon or forced refresh doesn't count).
                    (tip-first < 90*MIN and (not last or last < first-75*MIN)) or
                    (tip-first >= 90*MIN and (not last or now-last >= 60*MIN)))):
                actions.append("pick")
                break
    if not actions and now >= slot and not any(
            t and t >= slot for t in (last, history.collected)):
        actions.append("collect")
    for day, tip in history.pending.items():
        ready = tip.astimezone(UTC)+180*MIN if tip else None
        if (force and (not ready or now >= ready)) or (ready and now >= ready and (not history.graded or history.graded < ready)) or (
                day < local.date() and now >= morning and (not ready or now >= ready)
                and (not history.graded or history.graded < morning)):
            days.append(day)
    if days or force:
        actions.append("grade")
    return actions, sorted(days)


def dispatch_due(now, tips, history):
    return bool(decide(now, tips, history)[0])


def snapshot(conn, now):
    day = now.astimezone(ET).date()
    rows = conn.execute("""select game_date,scheduled_tip_utc,status_state
        from nba.games join nba.game_state_log using(game_id)
        where closed_at is null and not coalesce(postponed,false) and scheduled_tip_utc is not null
        and (game_date=%s or game_date in (select slate_date from nba.pending_slates))""",(day,)).fetchall()
    tips = [t for d,t,_ in rows if d == day]
    pending = {d: max((t for dt,t,_ in rows if dt == d),default=None)
               for d, in conn.execute("select slate_date from nba.pending_slates")}
    attempts = conn.execute("""select as_of,failed from nba.refresh_history
        where slate_date=%s and as_of<=%s""",(day,now)).fetchall()
    picks = tuple(t for t,failed in attempts if not failed)
    collected,graded,blocked = conn.execute("""select
        max(started_at) filter(where status in ('ok','partial') and
            (action like '%%collect%%' or action like '%%pick%%')),
        max(started_at) filter(where status in ('ok','partial') and action like '%%grade%%'),
        count(*) filter(where reason like 'Credit reserve%%' and started_at >= %s)>0
        from nba.auto_runs where started_at<=%s""",
        (datetime.combine(day,datetime.min.time(),ET),now)).fetchone()
    unavailable = tuple(set(tips)-{t for d,t,s in rows if d == day and s == "scheduled"})
    return tips, History(picks,collected,graded,pending,blocked,unavailable,len(attempts)-len(picks))


def lock(conn):
    return conn.execute("select pg_try_advisory_lock(41005)").fetchone()[0]


def unlock(conn):
    conn.execute("select pg_advisory_unlock(41005)")


def update(conn, settings, clock, refresh, days, jobs=None):
    day = clock().date()
    stats = (jobs("refresh" if refresh else "results") if jobs else
             collector.run_collection(settings,command="collect" if refresh else "stats-update",
                                      with_odds=refresh,options=day if refresh else sorted(days) or None))
    result = dict(status=stats["status"],credits=None,message="Update failed. Try again.")
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("set transaction isolation level repeatable read")
        t = clock()
        if refresh:
            row = cur.execute("""select requests_remaining from nba.api_calls
                where provider='odds_api' and run_id=%s and requests_remaining is not null
                order by fetched_at desc,id desc limit 1""",(stats.get("run_id"),)).fetchone()
            result["credits"] = row[0] if row else None
        if stats["status"] not in ("ok","partial"):
            return result
        partial = stats["status"] == "partial"
        if refresh:
            if day != t.date() or "odds" not in stats or "odds" in stats.get("failed_steps",[]):
                return dict(result,status="failed",message="Prices failed. Kept the previous picks.")
            fetched = stats["odds"]["fetched"]
            if not fetched:
                # Nothing new was priced: keep the previous picks rather than publish stale ones.
                if cur.execute("""select from nba.validation_issues
                        where run_id=%s and code='odds_budget_stop'""",(stats.get("run_id"),)).fetchone():
                    return dict(result,status="skipped",message="Credit reserve or run limit reached.")
                return dict(result,status="failed",message="Prices failed. Kept the previous picks.")
            partial |= any(g not in fetched for g, in cur.execute("""select game_id from nba.games
                join nba.game_state_log using(game_id) where game_date=%s and closed_at is null
                and scheduled_tip_utc>%s and status_state='scheduled' and not coalesce(postponed,false)""",(day,t)))
            result["pick_run_id"] = store.run(cur,day,t,False)["run_id"]
        else:
            for d in days:
                store.grade(cur,d)
    return dict(result,status="partial" if partial else "ok",
                message="Partial update. Some data is missing." if partial else "Update complete.")


def run(force=False, trigger="manual", task="auto"):
    settings = config.load_settings()
    clock = lambda: datetime.now(ET)
    with psycopg.connect(settings.database_url,autocommit=True) as conn:
        rid = conn.execute("""insert into nba.auto_runs(trigger,status) values(%s,'running')
                              returning id""",(trigger,)).fetchone()[0]
        actions, reason, statuses, messages = [], "No action due", [], []
        credits = pick_id = None
        acquired = False
        try:
            acquired = lock(conn)
            if not acquired:
                reason = "Another update is running"
            else:
                now = clock()
                tips,h = snapshot(conn,now)
                actions, days = decide(now,tips,h,force)
                if task != "auto":
                    actions, days = [task], sorted(h.pending)
                if actions:
                    reason = "Forced" if force else "Scheduled" if task=="auto" else "Manual task"
                elif h.blocked:
                    reason = "Credit reserve already reached"
                elif len(h.picks)+h.failed>=4:
                    reason = "Four refresh limit reached"
                if "pick" in actions:
                    row = conn.execute("""select requests_remaining from nba.api_calls
                        where provider='odds_api' and requests_remaining is not null
                        and fetched_at>=date_trunc('month',now() at time zone 'UTC') at time zone 'UTC'
                        order by fetched_at desc,id desc limit 1""").fetchone()
                    credits = row[0] if row else None
                    # The collector prices games in tip order and stops at the reserve itself,
                    # so only skip when not even one game is affordable.
                    if credits is not None and credits-len(odds.MARKETS) < settings.reserve:
                        reason = "Credit reserve would be crossed"
                        actions, _ = decide(now,tips,replace(h,blocked=True))
                        if force and "grade" not in actions:
                            actions.append("grade")
                conn.execute("update nba.auto_runs set action=%s,reason=%s where id=%s",
                             ("+".join(actions) or "none",reason,rid))
                for action in actions:
                    if action == "collect":
                        r = collector.run_collection(settings,command="injuries",with_odds=False)
                    else:
                        r = update(conn,settings,clock,action=="pick",days)
                    if action == "pick":
                        credits,pick_id = r["credits"],r.get("pick_run_id")
                        if r["message"].startswith("Credit reserve"):
                            reason = r["message"]
                    statuses.append(r["status"])
                    messages.append(r.get("message",r["status"]))
        except (Exception,SystemExit) as exc:
            reason = "Update failed"
            statuses.append("failed")
            messages.append(type(exc).__name__)
        finally:
            status = next((s for s in ("failed","partial","ok") if s in statuses),"skipped")
            message = " ".join(messages) or reason
            conn.execute("""update nba.auto_runs set finished_at=now(), action=%s, reason=%s,
                status=%s,message=%s,credits_remaining=%s,pick_run_id=%s where id=%s""",
                ("+".join(actions) or "none",reason,status,message,credits,pick_id,rid))
            if acquired:
                unlock(conn)
        return dict(status=status,reason=reason,message=message)
