import hmac
import time

import streamlit as st
from werkzeug.exceptions import BadRequest, Conflict

from nba_research.ui import pages
from nba_research.ui.db import secret


def login():
    code = secret("APP_PASSCODE")
    if not code or not code.strip():
        st.error("The passcode is not set.")
        st.stop()
    state = st.session_state
    if state.get("authenticated"):
        return
    with st.form("login", clear_on_submit=True):
        value = st.text_input("Passcode", type="password")
        submit = st.form_submit_button("Sign in")
    if time.time() < state.get("blocked_until", 0):
        st.warning("Too many attempts. Wait 60 seconds.")
    elif submit:
        if hmac.compare_digest(value.encode(), code.encode()):
            state.authenticated = True
            st.rerun()
        state.failures = state.get("failures", 0) + 1
        if state.failures >= 5:
            state.blocked_until = time.time() + 60
            state.failures = 0
            st.warning("Too many attempts. Wait 60 seconds.")
        else:
            st.error("Wrong passcode.")
    st.stop()


st.set_page_config(page_title="NBA Picks", layout="centered", initial_sidebar_state="collapsed")
st.markdown("""<style>
.block-container {max-width:920px;padding:3rem 1.1rem 6rem}
button, input, [role=radio], [data-baseweb=select] {min-height:44px}
[data-testid=stHorizontalBlock] {flex-wrap:wrap}
[data-testid=stVerticalBlockBorderWrapper] {background:#1a1d27;border-radius:12px}
[data-testid=stCaptionContainer] {color:#b2b8ce}
</style>""", unsafe_allow_html=True)
st.title("NBA Picks")
try:
    login()
    routes = dict(Tonight=pages.tonight, Parlays=pages.parlays, Injuries=pages.injuries,
                  Players=pages.players, Results=pages.results, Status=pages.status)
    page = st.radio("Page", list(routes), horizontal=True, label_visibility="collapsed")
    st.header(page)
    st.caption("All estimates are unproven. Times in ET.")
    if page != "Injuries":
        st.caption("US FanDuel prices. Confirm in your FanDuel Ontario app.")
    if message := st.session_state.pop("notice", None):
        st.info(message)
    routes[page]()
except BadRequest:
    st.error("Check your entries. American odds must be +100 or higher or -100 or lower.")
except Conflict as exc:
    st.warning(exc.description)
except Exception:
    st.error("Unable to load this page. Check the connection and database setup.")
