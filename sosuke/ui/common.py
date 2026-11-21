"""Shared state for every page: the database connection, your preferences, small helpers."""
from __future__ import annotations

import datetime as dt
import json
import time

import streamlit as st

from .. import db, scheduler
from ..profile import Preferences

GROUPS = {"home": "Home area", "remote": "Remote", "other": "Relocation"}


@st.cache_resource
def get_conn():
    return db.connect()


def secrets() -> dict:
    """st.secrets as a plain dict; empty when no secrets.toml exists."""
    try:
        return dict(st.secrets)
    except Exception:
        return {}


@st.cache_resource
def background_checks():
    """Start the every-15-minutes job check once per server, not once per rerun."""
    return scheduler.start(secrets())


def prefs() -> Preferences:
    if "prefs" not in st.session_state:
        st.session_state.prefs = Preferences.load()
    return st.session_state.prefs


def follow_up_date() -> str:
    """A week from today: the default follow-up after applying."""
    return (dt.date.today() + dt.timedelta(days=7)).isoformat()


def run_js(html: str, key: str) -> None:
    """Run a small script of our own in the page (hidden; see .st-key-js_* in styles)."""
    with st.container(key=f"js_{key}"):
        st.iframe(html, height=1)


def open_tab(label: str) -> None:
    """Switch to another tab (Streamlit can't do this itself, so click it in the page)."""
    run_js(
        f"<!-- {time.time()} --><script>const tabs=window.parent.document.querySelectorAll('[role=tab]');"
        f"tabs.forEach(t=>{{if(t.textContent.trim()==={json.dumps(label)})t.click();}});"
        "window.parent.scrollTo({top: 0});</script>", "open_tab")
