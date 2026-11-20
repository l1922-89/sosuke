"""Sōsuke — Streamlit app. Run with: python -m streamlit run app.py"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from sosuke import db, fetcher, llm
from sosuke.filters import apply_filters
from sosuke.profile import FIELD_KEYWORDS, Preferences

st.set_page_config(page_title="Sōsuke", page_icon="🧭", layout="wide")


@st.cache_resource
def get_conn():
    return db.connect()


def secrets() -> dict:
    """st.secrets as a plain dict; empty when no secrets.toml exists."""
    try:
        return dict(st.secrets)
    except Exception:
        return {}


if "prefs" not in st.session_state:
    st.session_state.prefs = Preferences.load()
prefs: Preferences = st.session_state.prefs
conn = get_conn()


# ---------------------------------------------------------------- pages
def feed_page():
    st.title("🧭 Sōsuke")
    st.caption("Internships matched to your fields, home areas, and the relocation rule.")
    c1, c2 = st.columns([1, 4])
    if c1.button("Check now", type="primary") or db.count(conn) == 0:
        with st.spinner("Checking Greenhouse, Lever and Remotive…"):
            fetched, new = fetcher.refresh(conn, prefs, secrets())
        c2.success(f"Fetched {fetched} postings, {new} new.")

    jobs = apply_filters(db.load_jobs(conn), prefs)
    groups = {"home": "📍 Home area", "remote": "🏠 Remote", "other": "✈️ Relocation"}
    pick = st.multiselect("Show", list(groups), default=list(groups), format_func=groups.get)
    jobs = [j for j in jobs if j.location_group in pick]
    st.write(f"**{len(jobs)}** matching internships out of {db.count(conn)} saved postings.")

    for j in jobs:
        with st.container(border=True):
            st.markdown(f"**[{j.title}]({j.url})** — {j.company}")
            st.caption(f"{groups[j.location_group]} · {j.location or 'n/a'} · {j.source} · {j.posted or 'date n/a'}")
            if j.relocation_quote:
                st.markdown(f"Relocation help ✓ — _“{j.relocation_quote}”_")
            elif j.location_group == "other":
                st.markdown("Relocation: not mentioned")


def profile_page():
    st.title("Profile & preferences")
    with st.form("prefs"):
        name = st.text_input("Your name", prefs.name)
        fields = st.multiselect("Fields of work", list(FIELD_KEYWORDS), prefs.fields)
        extra = st.text_input("Extra title keywords (comma-separated)", ", ".join(prefs.extra_keywords))
        homes = st.text_input("Home areas", ", ".join(prefs.home_areas))
        season = st.text_input("Target season", prefs.season)
        remote = st.checkbox("Include remote (U.S.)", prefs.include_remote)
        not_mentioned = st.checkbox("Elsewhere: include jobs that don't mention relocation",
                                    prefs.include_relocation_not_mentioned)
        excl = st.text_area("Skip titles containing", ", ".join(prefs.exclude_keywords))
        gh = st.text_input("Greenhouse boards to follow", ", ".join(prefs.greenhouse_boards))
        lv = st.text_input("Lever companies to follow", ", ".join(prefs.lever_companies))
        if st.form_submit_button("Save", type="primary"):
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
            prefs.name, prefs.fields, prefs.season = name, fields, season
            prefs.extra_keywords, prefs.home_areas = split(extra), split(homes)
            prefs.include_remote, prefs.include_relocation_not_mentioned = remote, not_mentioned
            prefs.exclude_keywords = split(excl)
            prefs.greenhouse_boards, prefs.lever_companies = split(gh), split(lv)
            prefs.save()
            st.success("Saved.")
    st.caption("Resume upload and profile extraction arrive in the next milestone.")
    st.caption("Adzuna: " + ("key found ✓" if secrets().get("ADZUNA_APP_ID") else "no key (optional)"))


SYSTEM_PROMPT = (
    "You are Sōsuke, a friendly, honest career coach helping a student find Summer 2027 internships "
    "in product management, data/business analysis, program management and fintech, in Denver, "
    "Boulder, Austin, remote, or elsewhere with relocation help. Never invent experience or numbers."
)


def chat_page():
    st.title("Chat with Sōsuke")
    st.caption("Runs on your computer through Ollama. Job search and document tools come next.")
    models = llm.available_models()
    if not models:
        st.warning("Ollama isn't running. Start it with `ollama serve`.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    model = st.sidebar.selectbox("Model", models, index=models.index(default))
    if st.sidebar.button("New chat"):
        st.session_state.messages = []
    st.session_state.setdefault("messages", [])
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    if prompt := st.chat_input("Ask about internships, your resume, or cover letters"):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            convo = [{"role": "system", "content": SYSTEM_PROMPT}, *st.session_state.messages]
            reply = st.write_stream(llm.stream_chat(convo, model))
        st.session_state.messages.append({"role": "assistant", "content": reply})


st.navigation([
    st.Page(feed_page, title="Job feed", icon="📋", default=True),
    st.Page(chat_page, title="Chat", icon="💬"),
    st.Page(profile_page, title="Profile", icon="👤"),
]).run()
