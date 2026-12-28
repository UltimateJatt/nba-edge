"""Command line entry points.

    python -m nba_research.cli collect [--trigger cron|manual]
    python -m nba_research.cli migrate            # apply supabase/migrations/*.sql in order
"""
from __future__ import annotations

import argparse
from datetime import date, time
import json
import logging
import sys
from pathlib import Path

import psycopg

from .config import load_settings

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"


def migrate(database_url: str) -> list[str]:
    applied = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("create table if not exists public.schema_migrations "
                     "(name text primary key, applied_at timestamptz not null default now())")
        done = {r[0] for r in conn.execute("select name from public.schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("insert into public.schema_migrations (name) values (%s)", (path.name,))
            applied.append(path.name)
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nba_research")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="run one collection pass")
    c.add_argument("--trigger", default="manual", choices=["cron", "manual", "test"])
    a = sub.add_parser("auto")
    a.add_argument("--force", action="store_true")
    a.add_argument("--trigger", default="manual", choices=["github","cron","manual"])
    a.add_argument("--task", default="auto", choices=["auto","grade","collect"])
    serve = sub.add_parser("serve")
    serve.add_argument("--lan",action="store_true")
    serve.add_argument("--port",type=int,default=8200)
    sub.add_parser("migrate", help="apply database migrations")
    c.add_argument("--odds", action="store_true")
    for name in ("odds","injuries","stats-update","health","backfill-openings"):
        sub.add_parser(name)
    sub.add_parser("rematch-injuries")
    alias = sub.add_parser("alias")
    alias.add_argument("provider", choices=["nba","odds_api"])
    alias.add_argument("name")
    alias.add_argument("player_id", type=int)
    b = sub.add_parser("backfill")
    b.add_argument("--seasons", nargs="+", type=int, required=True)
    r = sub.add_parser("backfill-injuries")
    r.add_argument("--from",dest="start",type=date.fromisoformat,required=True)
    r.add_argument("--to",dest="end",type=date.fromisoformat,required=True)
    r.add_argument("--times",nargs="+",type=time.fromisoformat,required=True)
    test = sub.add_parser("model-test")
    test.add_argument("--final", action="store_true")
    project = sub.add_parser("model-project")
    project.add_argument("--date", type=date.fromisoformat, required=True)
    for command in (test, project):
        command.add_argument("--postgres", action="store_true")
    from .picks import command
    command.arguments(sub)
    args = parser.parse_args(argv)
    if args.cmd in ("model-test", "model-project"):
        from .model.run import run
        return run(getattr(args, "date", None), getattr(args, "final", False),
                   load_settings().database_url if args.postgres else None)
    if args.cmd=="backfill-injuries" and (args.start>args.end or any(
            t.minute%15 or t.second or t.microsecond or t.tzinfo for t in args.times)):
        parser.error("use an ordered date range and Eastern quarter hours")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    if args.cmd=="auto":
        from . import auto
        result = auto.run(args.force, args.trigger, args.task)
        print(json.dumps(result))
        return int(result["status"] == "failed")
    if args.cmd=="health":
        missing = [k for k,v in (("DATABASE_URL",settings.database_url),
                   ("BALLDONTLIE_API_KEY",settings.bdl_api_key),("ODDS_API_KEY",settings.odds_key)) if not v]
        result = {"missing":missing}
        if settings.database_url:
            with psycopg.connect(settings.database_url) as conn:
                result["ages"] = conn.execute("""select provider,
                    case when provider='bdl' then endpoint else provider end,
                    now()-max(fetched_at) from nba.api_calls where http_status=200 and error is null
                    group by 1,2""").fetchall()
                result["official_report_age"] = conn.execute(
                    "select now()-max(report_at) from nba.injury_reports where not backfilled").fetchone()[0]
                result["roster_age"] = conn.execute(
                    "select now()-max(observed_at) from nba.roster_checks").fetchone()[0]
                result["quarantine"] = conn.execute("""select provider,external_name from nba.player_xref
                    where status='quarantined'""").fetchall()
                result["issues"] = conn.execute("""select severity,code,entity_id,detail
                    from nba.validation_issues where run_id=(select max(id) from nba.ingestion_runs)""").fetchall()
        print(json.dumps(result,indent=2,default=str))
        return int(not settings.database_url)
    if not settings.database_url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2

    if args.cmd in ('picks','boost','grade'):
        return command.execute(args,settings.database_url,parser)
    if args.cmd=="serve":
        from waitress import serve
        from .web import create_app
        app = create_app(settings.database_url)
        if args.lan and not app.config["PROTECTED"]:
            parser.error("LAN requires APP_PASSCODE of at least 8 characters")
        if not 1<=args.port<=65535:
            parser.error("Invalid port")
        if sys.platform=="win32":
            import ctypes
            # Keep the PC awake while the app runs (released when it closes).
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000|0x00000001)
        serve(app,host="0.0.0.0" if args.lan else "127.0.0.1",port=args.port)
        return 0
    if args.cmd == "alias":
        with psycopg.connect(settings.database_url) as conn:
            conn.execute("""insert into nba.player_aliases(provider,name,player_id,note)
                values (%s,%s,%s,'Reviewed via CLI') on conflict(provider,name)
                do update set player_id=excluded.player_id,note=excluded.note""",
                (args.provider,args.name,args.player_id))
        return 0
    if args.cmd == "migrate":
        print("applied:", migrate(settings.database_url) or "nothing new")
        return 0
    from .collector import run_collection

    trigger = "backfill" if args.cmd.startswith("backfill") else getattr(args,"trigger","manual")
    stats = run_collection(settings, trigger=trigger, command=args.cmd,
                           with_odds=getattr(args,"odds",False), options=args)
    print(json.dumps(stats, indent=2, default=str))
    return 0 if stats.get("status") in ("ok", "skipped") else 1


if __name__ == "__main__":
    sys.exit(main())
