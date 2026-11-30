"""Profile tab: resume upload, skills, preferences, appearance."""
from __future__ import annotations

import streamlit as st

from .. import enrich, resume, styles
from ..profile import FIELD_KEYWORDS
from .common import get_conn, prefs as get_prefs, secrets

def render() -> None:
    prefs = get_prefs()
    st.subheader("Resume")
    st.caption("Stays on this computer (data/resume.txt). Sōsuke only reads what it says and never adds skills.")
    up = st.file_uploader("Upload your resume (PDF, Word or text)", type=["pdf", "docx", "txt"])
    if up is not None and st.session_state.get("resume_name") != (up.name, up.size):
        try:
            text = resume.extract_text(up.name, up.getvalue())
        except ValueError as err:
            st.error(str(err))
        else:
            facts = resume.parse_facts(text)
            resume.save_text(text)
            prefs.skills, prefs.grad_year, prefs.degree_level = facts.skills, facts.grad_year, facts.degree_level
            prefs.save()
            st.session_state.resume_name = (up.name, up.size)
            st.success(f"Read {len(text.split())} words and found {len(facts.skills)} skills.")
    current = resume.load_text()
    if current and not prefs.skills:  # resume saved before skills were extracted
        prefs.skills = resume.parse_facts(current).skills
    if current:
        with st.expander("What Sōsuke read from your resume"):
            st.text(current[:4000])
        with st.form("skills_form"):
            skills = st.text_area("Your skills (edit freely; used for scoring)", ", ".join(prefs.skills))
            g1, g2 = st.columns(2)
            year = g1.number_input("Graduation year", 2024, 2035, prefs.grad_year or 2028)
            levels = ["bachelor", "master", "phd"]
            level = g2.selectbox("Degree you're pursuing", levels, levels.index(prefs.degree_level),
                                 format_func=lambda v: {"bachelor": "Bachelor's", "master": "Master's",
                                                        "phd": "PhD"}[v])
            if st.form_submit_button("Save skills"):
                prefs.skills = [x.strip().lower() for x in skills.split(",") if x.strip()]
                prefs.grad_year, prefs.degree_level = int(year), level
                prefs.save()
                st.success("Saved. Scores update on the Job feed.")

    _smart_matching(prefs)

    st.subheader("Preferences")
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
        excl_co = st.text_area("Skip companies (finance firms are here by default; fintech stays in)",
                               ", ".join(prefs.exclude_companies))
        gh = st.text_input("Greenhouse boards to follow", ", ".join(prefs.greenhouse_boards))
        lv = st.text_input("Lever companies to follow", ", ".join(prefs.lever_companies))
        if st.form_submit_button("Save", type="primary"):
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
            prefs.name, prefs.fields, prefs.season = name, fields, season
            prefs.extra_keywords, prefs.home_areas = split(extra), split(homes)
            prefs.include_remote, prefs.include_relocation_not_mentioned = remote, not_mentioned
            prefs.exclude_keywords, prefs.exclude_companies = split(excl), split(excl_co)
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
    st.caption("Adzuna: " + ("key found ✓" if secrets().get("ADZUNA_APP_ID") else "no key (optional)"))


def _smart_matching(prefs) -> None:
    """How far the local models have got reading your jobs (runs in the background check)."""
    read, total = enrich.progress(get_conn(), prefs)
    have = enrich._installed()
    if enrich.EMBED_MODEL not in have:
        st.caption("Smarter matching is off: install the embedding model with `ollama pull nomic-embed-text` "
                   "(about 270 MB, runs on this computer). Until then, fit scores use keyword matching.")
    elif total:
        st.caption(f"Smarter matching: the local AI has read {read} of your {total} jobs. It reads new ones "
                   "every 15 minutes, checking the skills each job really requires and any relocation help.")
