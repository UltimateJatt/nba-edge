import os
from contextlib import contextmanager
from functools import partial

import psycopg
import streamlit as st


def secret(name):
    try:
        return st.secrets.get(name) or os.getenv(name)
    except FileNotFoundError:
        return os.getenv(name)


@st.cache_resource
def factory(url):
    if not url:
        raise ValueError
    return partial(psycopg.connect, url, prepare_threshold=None, connect_timeout=10)


@contextmanager
def transaction(write=False):
    with factory(secret("DATABASE_URL"))() as conn:
        with conn.cursor() as cur:
            if not write:
                cur.execute("set transaction isolation level repeatable read")
            yield cur
        if write:
            conn.commit()


def read(fn, *args):
    with transaction() as cur:
        return fn(cur, *args)


def search(cur, query):
    return dict(cur.execute("""select player_id,first_name||' '||last_name
        from nba.players where strpos(lower(first_name||' '||last_name),lower(%s))>0
        order by is_active desc nulls last,last_name,first_name limit 30""", (query,)))
