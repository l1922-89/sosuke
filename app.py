"""Sōsuke — Streamlit app. Run with: python -m streamlit run app.py

This file only lays out the page; each tab lives in sosuke/ui/.
"""
from __future__ import annotations

import datetime as dt

import streamlit as st

from sosuke import db, matcher, resume, styles
from sosuke.filters import apply_filters
from sosuke.ui import apply_prompt, chat, docs, feed, profile, tracked
from sosuke.ui.common import get_conn, open_tab, prefs

st.set_page_config(page_title="Sōsuke", layout="wide", initial_sidebar_state="collapsed")
styles.setup()
conn = get_conn()

# Header: title, date, light/dark switch
today = dt.date.today()
head, mode = st.columns([6, 1], vertical_alignment="center")
head.markdown(
    '<div class="page-head"><h1>Sōsuke</h1>'
    f'<span class="page-date">{today:%b} {today.day}, {today:%Y}</span></div>',
    unsafe_allow_html=True,
)
dark_now = styles.is_dark()
if mode.button("Light mode" if dark_now else "Dark mode", key="mode_toggle",
               width="stretch", help="Switch between light and dark"):
    styles.set_appearance("Light" if dark_now else "Dark")

# Jobs that fit your preferences, scored once per run (cached between runs)
all_jobs = apply_filters(db.load_jobs(conn), prefs())
all_scores = matcher.score_jobs(all_jobs, resume.load_text(), prefs())

apply_prompt.watch_page()
apply_prompt.ask_if_applied()

n_applied = sum(1 for v in db.statuses(conn).values() if v["status"] in tracked.APPLIED)
tab_feed, tab_saved, tab_applied, tab_resume, tab_letter, tab_chat, tab_profile = st.tabs(
    ["Job feed", "Saved", f"Applied ({n_applied})" if n_applied else "Applied", "Resume", "Cover letter",
     "Assistant", "Profile"])
with tab_feed:
    feed.render(all_scores)
with tab_saved:
    tracked.render(conn, all_scores, tracked.SAVED, "sv")
with tab_applied:
    tracked.render(conn, all_scores, tracked.APPLIED, "ap")
with tab_resume:
    docs.resume_tab(conn, all_jobs, all_scores)
with tab_letter:
    docs.letter_tab(conn, all_jobs, all_scores, prefs().name)
with tab_chat:
    chat.render(all_scores)
with tab_profile:
    profile.render()
if goto := st.session_state.pop("goto_tab", None):
    open_tab(goto)
