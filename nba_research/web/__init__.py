import hmac
import secrets
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock, Thread

import psycopg
from flask import Flask, request, session
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import HTTPException

from .. import auto, config
from ..picks import store
from . import data


def tailnet():
    # Tailscale Serve runs on this PC, ends HTTPS and forwards to 127.0.0.1.
    return (request.remote_addr in ("127.0.0.1","::1")
            and re.fullmatch(r"[a-z0-9-]+([.][a-z0-9-]+)*[.]ts[.]net",request.host,re.I) is not None)


class Cookies(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure or tailnet()


def create_app(database_url, clock=lambda: datetime.now(store.ET), jobs=None):
    app = Flask(__name__,static_folder=str(Path(__file__).resolve().parents[2]/"web/dist"),static_url_path="")
    code = config._env("APP_PASSCODE")
    app.config.update(SECRET_KEY=config._env("APP_SECRET") or secrets.token_bytes(32),
        PROTECTED=bool(code and len(code)>=8),SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_HTTPONLY=True,PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_REFRESH_EACH_REQUEST=False,MAX_CONTENT_LENGTH=16384)
    app.session_interface = Cookies()
    failures = []
    lock = Lock()
    state = dict(state="idle",message="",finished=None,credits=None)

    def now():
        return clock().astimezone(store.ET)

    @app.before_request
    def guard():
        if not code and not re.fullmatch(r"(localhost|127[.]0[.]0[.]1)(:[0-9]{1,5})?",request.headers.get("Host",""),re.I):
            return {"error":"Local access only."},403
        if request.method in ("POST","DELETE"):
            origin = request.headers.get("Origin")
            if origin!=request.host_url.rstrip("/") and not (tailnet() and origin=="https://"+request.host):
                return {"error":"Open the app directly."},403
            if not request.is_json:
                return {"error":"JSON required."},415
        if request.path.startswith("/api") and request.endpoint!="login" and code and not session.get("ok"):
            return {"error":"Sign in first."},401
        if request.method in ("POST","DELETE"):
            data.check(type(request.json) is dict)
            if request.endpoint in ("start","remove"):
                data.check(not request.json)

    @app.after_request
    def headers(response):
        response.headers.update({"Content-Security-Policy":"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Cache-Control":"no-store"})
        return response

    @app.errorhandler(Exception)
    def error(exc):
        status = exc.code if isinstance(exc,HTTPException) else 500
        message = {400:"Check your entries.",404:"Nothing found.",500:"Could not load data. Try again."}
        return {"error":exc.description if status==409 else message.get(status,"Request refused.")}, status

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.post("/api/login")
    def login():
        value = request.json.get("passcode")
        data.check(set(request.json)=={"passcode"} and type(value) is str)
        with lock:
            t = now().timestamp()
            failures[:] = [x for x in failures if x>t-900]
            if len(failures)>=5:
                return {"error":"Try again in 15 minutes."},429
            if not code or not hmac.compare_digest(value.encode(),code.encode()):
                failures.append(t)
                return {"error":"Incorrect passcode."},401
            session.clear()
            session.permanent = session["ok"] = True
            return {"ok":True}

    def work(refresh):
        credits = None
        status,message = "failed","Update failed. Try again."
        try:
            settings = None if jobs else replace(config.load_settings(),database_url=database_url)
            with psycopg.connect(database_url,autocommit=True) as conn:
                if not auto.lock(conn):
                    message = "An update is already running."
                    return
                try:
                    days = [] if refresh else [d for d, in conn.execute("select slate_date from nba.pending_slates")]
                    result = auto.update(conn,settings,now,refresh,days,jobs)
                    credits,message = result["credits"],result["message"]
                    if result["status"] in ("ok","partial"):
                        status = "done"
                finally:
                    auto.unlock(conn)
        except (Exception,SystemExit):
            pass
        finally:
            with lock:
                state.update(state=status,message=message,finished=now().isoformat(),credits=credits)

    @app.get("/api/refresh")
    def progress():
        with lock:
            return state.copy()

    @app.post("/api/refresh")
    @app.post("/api/results")
    def start():
        with lock:
            if state["state"]=="running":
                return {"error":"An update is already running."},409
            state.update(state="running",message="Updating...",credits=None)
            Thread(target=work,args=(request.path.endswith("refresh"),),daemon=True).start()
            return state.copy(),202

    @app.get("/api/slate")
    @app.get("/api/injuries")
    @app.get("/api/results")
    @app.get("/api/players")
    @app.get("/api/players/<int:pid>")
    @app.post("/api/boost")
    @app.post("/api/bets")
    def api(pid=None):
        t = now()
        path = request.path.split("/")[2]
        key = "date" if path in ("slate","injuries") else "q" if path=="players" and pid is None else None
        data.check(not request.args or (set(request.args)=={key} and len(request.args.getlist(key))==1))
        with psycopg.connect(database_url) as conn:
            cur = conn.cursor()
            if path!="bets":
                cur.execute("set transaction isolation level repeatable read")
            if key=="date":
                raw = request.args.get("date",str(t.date()))
                try:
                    day = date.fromisoformat(raw)
                except ValueError:
                    return {"error":"Use a valid date."},400
                data.check(str(day)==raw)
                return dict((data.slate if path=="slate" else data.injuries)(cur,day,t),date=str(day))
            if path=="players":
                if pid is not None:
                    return data.player(cur,data.integer(pid),t)
                q = request.args.get("q","").strip()
                data.check(0<len(q)<=80 and q.isprintable())
                return {"players":list(cur.execute("""select player_id,first_name||' '||last_name
                    from nba.players where strpos(lower(first_name||' '||last_name),lower(%s))>0
                    order by is_active desc nulls last,last_name,first_name limit 30""",(q,)))}
            if path=="results":
                return data.results(cur)
            return data.calculate(cur,t,request.json,path=="bets")

    @app.delete("/api/bets/<int:bid>")
    def remove(bid):
        with psycopg.connect(database_url) as conn:
            row = conn.execute("""update nba.bets set removed_at=%s where id=%s
                and removed_at is null returning id""",(now(),data.integer(bid,1))).fetchone()
            return ({"ok":True} if row else ({"error":"Bet not found."},404))

    return app
