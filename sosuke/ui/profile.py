"""Profile tab: resume upload, skills, preferences, appearance."""
from __future__ import annotations

import streamlit as st

from .. import alerts, db, enrich, launchd, matcher, resume, styles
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
    if current:
        _skill_unlocks(prefs, current)
    _alerts()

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
    keys = secrets()
    st.caption("Adzuna: " + ("key found" if keys.get("ADZUNA_APP_ID") else "no key (optional)")
               + " · USAJOBS: " + ("key found" if keys.get("USAJOBS_API_KEY") and keys.get("USAJOBS_EMAIL")
                                   else "no key (optional)")
               + ". Add keys in .streamlit/secrets.toml; these sources are checked every 2 hours.")


def _smart_matching(prefs) -> None:
    """How far the local models have got reading your jobs (runs in the background check)."""
    read, total = enrich.progress(get_conn(), prefs)
    have = enrich._installed()
    if enrich.EMBED_MODEL not in have:
        st.caption("Smarter matching is off: install the embedding model with `ollama pull nomic-embed-text` "
                   "(about 270 MB, runs on this computer). Until then, fit scores use keyword matching.")
    elif total:
        st.caption(f"Smarter matching: the local AI has read {read} of your {total} jobs. It reads new ones "
                   "within a minute or two, checking the skills each job really requires and any relocation help.")


_UNLOCKS: dict = {}


def _skill_unlocks(prefs, resume_text: str) -> None:
    """Skills you don't have yet that would move the most jobs up a fit band."""
    conn = get_conn()
    jobs, _ = enrich.jobs_and_scores(conn, prefs, resume_text)
    store = enrich.Store(enrich.load(conn))
    # Rescoring every job a dozen times is slow, so it's redone only when its inputs change.
    sig = (hash(resume_text), repr(prefs), tuple(j.id for j in jobs), sum(bool(a.vec) for a in store.jobs.values()),
           sum(bool(a.skills) for a in store.jobs.values()))
    if _UNLOCKS.get("sig") != sig:
        if any(a.vec for a in store.jobs.values()):
            store.resume_vec = enrich.resume_vector(conn, resume_text)
        _UNLOCKS.update(sig=sig, value=[u for u in matcher.skill_unlocks(jobs, resume_text, prefs, store)
                                         if u.jobs_asking])
    unlocks = _UNLOCKS["value"]
    if not unlocks:
        return
    st.subheader("Skills that would unlock more jobs")
    st.caption("Each skill was tried on your profile one at a time, and every job was rescored. "
               "This is a what-if; your resume and skills aren't changed.")
    for u in unlocks:
        moved = (f"moves **{u.better}** job{'s' if u.better != 1 else ''} up a fit level" if u.better
                 else "doesn't change any fit level yet")
        with st.expander(f"{u.skill.title()}: {u.jobs_asking} jobs ask for it, {moved.replace('**', '')}"):
            st.markdown(f"{u.jobs_asking} of your jobs list **{u.skill}**, and adding it {moved}.")
            for ex in u.examples:
                st.markdown(f"- {ex}")


def _alerts() -> None:
    conn = get_conn()
    st.subheader("Alerts")
    on = db.get_setting(conn, "alerts_on", "1") == "1"
    c1, c2, c3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    new_on = c1.toggle("Mac notification for strong new matches", on, key="alerts_on")
    levels = {"Strong fit (80+)": 80, "Good fit (65+)": 65, "Fair fit (50+)": 50}
    cur = int(db.get_setting(conn, "alerts_min", "80") or 80)
    pick = c2.selectbox("Alert me at", list(levels), index=list(levels.values()).index(cur) if cur in
                        levels.values() else 0, key="alerts_min", disabled=not new_on)
    if new_on != on:
        db.set_setting(conn, "alerts_on", "1" if new_on else "0")
    if levels[pick] != cur:
        db.set_setting(conn, "alerts_min", str(levels[pick]))
    if c3.button("Test", width="stretch", help="Send a sample notification"):
        if not alerts.notify("Test alert", "Notifications are working."):
            st.warning("Couldn't show a notification. Check System Settings → Notifications → Script Editor.")

    bg = launchd.is_on()
    want = st.toggle("Check for jobs every hour, even when Sōsuke is closed", bg, key="bg_on",
                     help="Adds a small macOS background task (launchd). Turning this off removes it.")
    if want != bg:
        try:
            launchd.turn_on() if want else launchd.turn_off()
            st.toast("Background checks on." if want else "Background checks off.")
        except Exception as e:  # noqa: BLE001
            st.error(f"Couldn't change background checks: {e}")
    if bg:
        st.caption(f"Runs every {launchd.EVERY_MIN} minutes and at login. Log: data/check.log")
