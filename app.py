"""Sōsuke — Streamlit app. Run with: python -m streamlit run app.py"""
from __future__ import annotations

import datetime as dt
import html

import streamlit as st

from sosuke import db, fetcher, llm, styles
from sosuke.filters import apply_filters
from sosuke.profile import FIELD_KEYWORDS, Preferences

st.set_page_config(page_title="Sōsuke", layout="wide", initial_sidebar_state="collapsed")
styles.setup()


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

GROUPS = {"home": "Home area", "remote": "Remote", "other": "Relocation"}


# ---------------------------------------------------------------- pages
def feed_page():
    st.caption("Summer 2027 internships matched to your fields, home areas and the relocation rule.")
    c1, c2 = st.columns([1, 5], vertical_alignment="center")
    if c1.button("Check now", type="primary", width="stretch") or db.count(conn) == 0:
        with st.spinner("Checking Greenhouse, Lever and Remotive…"):
            fetched, new = fetcher.refresh(conn, prefs, secrets())
        c2.caption(f"Fetched {fetched} postings, {new} new.")

    jobs = apply_filters(db.load_jobs(conn), prefs)
    pick = st.segmented_control("Show", list(GROUPS), default=list(GROUPS),
                                selection_mode="multi", format_func=GROUPS.get)
    jobs = [j for j in jobs if j.location_group in (pick or [])]
    st.caption(f"{len(jobs)} matching internships out of {db.count(conn)} saved postings")

    for j in jobs:
        e = html.escape
        reloc = ""
        if j.relocation_quote:
            reloc = f'<div class="board-card-reloc">Relocation help ✓ “{e(j.relocation_quote)}”</div>'
        elif j.location_group == "other":
            reloc = '<div class="board-card-dates">Relocation not mentioned</div>'
        st.markdown(
            f'<div class="board-card">'
            f'<div class="board-card-company">{e(j.company)}</div>'
            f'<div class="board-card-role"><a href="{e(j.url)}" target="_blank">{e(j.title)}</a></div>'
            f'<div class="board-card-meta">{GROUPS[j.location_group]} · {e(j.location or "n/a")}'
            f' · {e(j.source)} · {e(j.posted or "date n/a")}</div>{reloc}</div>',
            unsafe_allow_html=True,
        )


def profile_page():
    with st.form("prefs_form"):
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

    st.subheader("Appearance")
    look_now = "Dark" if styles.is_dark() else "Light"
    look = st.segmented_control("Theme", ["Light", "Dark", "Match my Mac"], default=look_now,
                                key="look_pick", help="Saved in this browser.")
    if look and look != look_now and not (look == "Match my Mac" and st.session_state.get("look_sys")):
        st.session_state["look_sys"] = look == "Match my Mac"
        styles.set_appearance("System" if look == "Match my Mac" else look)
    st.caption("Resume upload and profile extraction arrive in the next milestone.")
    st.caption("Adzuna: " + ("key found ✓" if secrets().get("ADZUNA_APP_ID") else "no key (optional)"))


SYSTEM_PROMPT = (
    "You are Sōsuke, a friendly, honest career coach helping a student find Summer 2027 internships "
    "in product management, data/business analysis, program management and fintech, in Denver, "
    "Boulder, Austin, remote, or elsewhere with relocation help. Never invent experience or numbers."
)


def chat_page():
    st.caption("Runs on your computer through Ollama. Job search and document tools come next.")
    models = llm.available_models()
    if not models:
        st.warning("Ollama isn't running. Start it with `ollama serve`.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    m1, m2 = st.columns([3, 1], vertical_alignment="bottom")
    model = m1.selectbox("Model", models, index=models.index(default))
    if m2.button("New chat", width="stretch"):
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


# ---------------------------------------------------------------- layout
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

tab_feed, tab_chat, tab_profile = st.tabs(["Job feed", "Assistant", "Profile"])
with tab_feed:
    feed_page()
with tab_chat:
    chat_page()
with tab_profile:
    profile_page()
