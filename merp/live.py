"""Keeps open pages current: every few seconds ask 'did anything change?' and re-render if so."""
import time

import streamlit as st

from . import db

POLL_SECONDS = 5
IDLE_SECONDS = 6      # never re-render while the person has just clicked or typed something


def current_version() -> int:
    return int(db.read_scalar("SELECT version FROM app_state WHERE id = 1") or 0)


def hold(seconds: float = 120) -> None:
    """Pause auto-refresh for a while (used while a confirmation dialog is open)."""
    st.session_state["_hold_until"] = time.time() + seconds


def release() -> None:
    st.session_state["_hold_until"] = 0


@st.fragment(run_every=POLL_SECONDS)
def watch(seen_version: int) -> None:
    ss = st.session_state
    try:
        latest = current_version()
    except Exception:
        return          # a hiccup in the connection must never break the page; try again next tick
    now = time.time()
    if latest != seen_version and now > ss.get("_hold_until", 0) and now - ss.get("_last_run", 0) >= IDLE_SECONDS:
        st.rerun()
