"""Sōsuke — Streamlit app. Run with: python -m streamlit run app.py"""
from __future__ import annotations

import dataclasses
import datetime as dt
import html
import time

import json

import streamlit as st
import streamlit.components.v1 as components

from sosuke import db, llm, matcher, resume, scheduler, styles, ui_docs, ui_myjobs
from sosuke.filters import apply_filters
from sosuke.profile import FIELD_KEYWORDS, Preferences

st.set_page_config(page_title="Sōsuke", layout="wide", initial_sidebar_state="collapsed")
styles.setup()


@st.cache_resource
def get_conn():
    return db.connect()


@st.cache_resource
def background_checks():
    """Start the every-15-minutes job check once per server, not once per rerun."""
    return scheduler.start(secrets())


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
def _when(posted: str) -> tuple[str, bool]:
    """("3h ago", is_fresh) from an ISO date or datetime; fresh = posted in the last 24 hours."""
    if not posted:
        return "date n/a", False
    try:
        t = dt.datetime.fromisoformat(posted.replace("Z", "+00:00"))
    except ValueError:
        return posted[:10], False
    if t.tzinfo is None:
        if len(posted) <= 10:  # date only
            days = (dt.date.today() - t.date()).days
            return ("today" if days <= 0 else f"{days}d ago"), days <= 0
        t = t.replace(tzinfo=dt.timezone.utc)
    mins = int((dt.datetime.now(dt.timezone.utc) - t).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 1)}m ago", True
    if mins < 1440:
        return f"{mins // 60}h ago", True
    return f"{mins // 1440}d ago", False


BANDS = ["Strong fit", "Good fit", "Fair fit", "Stretch"]
WITHIN = {"Any time": None, "Past 24 hours": 1, "Past week": 7, "Past month": 30}
SORTS = ["Match", "Newest", "Location", "Company"]
SORT_HELP = {"Match": "Best fit for you first", "Newest": "Most recently posted first",
             "Location": "Home areas, then remote, then relocation", "Company": "A to Z"}
GROUP_ORDER = {"home": 0, "remote": 1, "other": 2}
FEED_KEYS = ["f_search", "f_groups", "f_bands", "f_within", "f_fields", "f_sources", "f_reloc",
             "f_show_applied", "f_show_hidden", "f_min", "f_sort"]


def _age_days(posted: str) -> float | None:
    if not posted:
        return None
    try:
        t = dt.datetime.fromisoformat(posted.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return (dt.datetime.now(dt.timezone.utc) - t).total_seconds() / 86400


def _card_html(j, m=None, status: str = "") -> str:
    e = html.escape
    when, fresh = _when(j.posted)
    tags = ('<span class="new-tag">New</span>' if fresh else "") + (
        f'<span class="status-tag">{e(status)}</span>' if status else "")
    pill = f'<span class="fit-pill fit-{m.band.split()[0].lower()}">{m.score} · {e(m.band)}</span>' if m else ""
    reloc = ""
    if j.relocation_quote:
        reloc = f'<div class="board-card-reloc">Relocation help ✓ “{e(j.relocation_quote)}”</div>'
    elif j.location_group == "other":
        reloc = '<div class="board-card-dates">Relocation not mentioned</div>'
    fit = f'<div class="fit-reason">{e(m.reason)}</div>' if m else ""
    return (
        f'<div class="board-card-company">{e(j.company)} {tags}</div>'
        f'<div class="job-title-row"><a class="job-title" href="{e(j.url)}" target="_blank">{e(j.title)}</a>{pill}</div>'
        f'<div class="board-card-meta">{GROUPS[j.location_group]} · {e(j.location or "n/a")}'
        f' · {e(when)} · via {e(j.source)}</div>{reloc}{fit}'
    )


def _open_tab(label: str) -> None:
    """Switch to another tab (Streamlit can't do this itself, so click it in the page)."""
    components.html(
        f"<!-- {time.time()} --><script>const tabs=window.parent.document.querySelectorAll('[role=tab]');"
        f"tabs.forEach(t=>{{if(t.textContent.trim()==={json.dumps(label)})t.click();}});"
        "window.parent.scrollTo({top: 0});</script>", height=0)


def _job_actions(j, status: str) -> None:
    c = st.columns([1.1, 1, 1, 1.25, 1.25, 0.9])
    # A real link (so the browser opens it) that also presses a hidden button, so
    # Sōsuke knows you opened this application and can ask about it later.
    c[0].markdown(f'<a class="apply-btn apply-full" data-apply-id="{j.id}" href="{html.escape(j.apply_url)}" '
                  'target="_blank" rel="noopener">Apply ↗</a>', unsafe_allow_html=True)
    with c[0].container(key=f"op_{j.id}"):
        if st.button("opened", key=f"opened_{j.id}"):
            db.mark_opened(conn, j.id)
    saved = status == "Saved"
    if c[1].button("Saved ✓" if saved else "Save", key=f"sv_{j.id}", width="stretch",
                   help="Keep it on your Saved tab" if not saved else "Remove from Saved"):
        db.set_status(conn, j.id, None if saved else "Saved")
        st.rerun(scope="fragment")
    applied = status in {"Applied", "Interview", "Offer"}
    if c[2].button("Applied ✓" if applied else "Applied", key=f"ap_{j.id}", width="stretch",
                   disabled=applied, help="Mark it applied; set a follow-up date on your Saved and Applied tabs"):
        db.set_status(conn, j.id, "Applied", remind_on=(dt.date.today() + dt.timedelta(days=7)).isoformat())
        db.clear_opened(conn, j.id)
        st.toast("Moved to Applied. Follow-up set for a week from today.")
        st.rerun(scope="fragment")
    for col, label in ((c[3], "Tailor resume"), (c[4], "Cover letter")):
        if col.button(label, key=f"{label[:2]}_{j.id}", width="stretch"):
            # Point both document tabs at this job, redraw the whole page, then switch tabs.
            st.session_state["rt_job"] = st.session_state["cl_job"] = st.session_state["doc_job"] = j.id
            st.session_state["goto_tab"] = "Resume" if label == "Tailor resume" else "Cover letter"
            st.rerun(scope="app")
    hidden = status == "Hidden"
    if c[5].button("Unhide" if hidden else "Hide", key=f"hd_{j.id}", width="stretch", type="tertiary"):
        db.set_status(conn, j.id, None if hidden else "Hidden")
        st.rerun(scope="fragment")


def feed_page(jobs, scores):
    st.caption("Summer 2027 internships from big companies and small ones. Sōsuke checks for new postings "
               "every 15 minutes while the app is open.")
    status = background_checks()
    c1, c2, _ = st.columns([1, 1, 4])
    if c1.button("Check now", type="primary", width="stretch"):
        with st.spinner("Checking every source…"):
            scheduler.check_once(status, secrets())
        st.rerun()
    if c2.button("Reset filters", width="stretch"):
        for k in FEED_KEYS:
            st.session_state.pop(k, None)
        st.rerun()
    if not scores:
        st.info("Upload your resume on the Profile tab to see your fit score next to every job.")
    live_feed(status)


@st.fragment(run_every="60s")
def live_feed(status):
    """Redraws every minute from the database, so new postings appear without a click."""
    if status.running and db.count(conn) == 0:
        st.info("First check in progress: gathering postings from every source (about 30 seconds)…")
        return
    checked = "checking now…" if status.running else "not yet checked"
    if status.last_check and not status.running:
        mins = int((time.time() - status.last_check) // 60)
        checked = f"last checked {'just now' if mins < 1 else f'{mins} min ago'} · {status.last_new} new"

    jobs = apply_filters(db.load_jobs(conn), prefs)
    scores = matcher.score_jobs(jobs, resume.load_text(), prefs)
    tracked = {k: v["status"] for k, v in db.statuses(conn).items()}

    with st.container(border=True):
        query = st.text_input("Search", key="f_search", placeholder="Company, title or skill, e.g. fintech, SQL")
        r1 = st.columns([1.3, 1.3], vertical_alignment="bottom")
        within = r1[0].segmented_control("Posted", list(WITHIN), default="Any time", key="f_within") or "Any time"
        order = r1[1].segmented_control("Sort by", SORTS, default="Match" if scores else "Newest", key="f_sort",
                                        help=" · ".join(f"{k}: {v}" for k, v in SORT_HELP.items())) or "Newest"
        r2 = st.columns([1.6, 2.2], vertical_alignment="bottom")
        groups = r2[0].segmented_control("Location", list(GROUPS), default=list(GROUPS), key="f_groups",
                                         selection_mode="multi", format_func=GROUPS.get)
        bands = r2[1].segmented_control("Fit", BANDS, default=BANDS, key="f_bands", selection_mode="multi",
                                        disabled=not scores)
        r3 = st.columns([2, 1.6, 1.4], vertical_alignment="bottom")
        fields = r3[0].multiselect("Field of work", prefs.fields, key="f_fields", placeholder="All my fields")
        sources = r3[1].multiselect("Source", sorted({j.source for j in jobs}), key="f_sources",
                                    placeholder="All sources")
        min_score = r3[2].slider("Minimum fit score", 0, 100, prefs.min_score, step=5, key="f_min",
                                 disabled=not scores)
        r4 = st.columns(3)
        reloc_only = r4[0].toggle("Relocation help only", key="f_reloc")
        show_applied = r4[1].toggle("Show jobs I applied to", key="f_show_applied")
        show_hidden = r4[2].toggle("Show hidden jobs", key="f_show_hidden")

    q = query.strip().lower()
    field_prefs = dataclasses.replace(prefs, fields=fields)
    days = WITHIN[within]
    out = []
    for j in jobs:
        st_ = tracked.get(j.id, "")
        m = scores.get(j.id)
        if j.location_group not in (groups or []):
            continue
        if q and q not in f"{j.title} {j.company} {j.description}".lower():
            continue
        if days is not None:
            age = _age_days(j.posted)
            if age is None or age > days:
                continue
        if m and (m.band not in (bands or []) or m.score < min_score):
            continue
        if fields and matcher.role_fit(j.title, field_prefs) < 1.0:
            continue
        if sources and j.source not in sources:
            continue
        if reloc_only and not j.relocation_quote:
            continue
        if (st_ == "Hidden") != show_hidden:  # hidden jobs show only when asked for
            continue
        if not show_applied and st_ in {"Applied", "Interview", "Offer"}:  # they live on the Applied tab
            continue
        out.append(j)

    def fit(j):
        return scores[j.id].score if j.id in scores else 0

    if order == "Match" and scores:
        out.sort(key=lambda j: (fit(j), j.posted or ""), reverse=True)
    elif order == "Location":
        out.sort(key=lambda j: (GROUP_ORDER[j.location_group], j.location.lower(), -fit(j)))
    elif order == "Company":
        out.sort(key=lambda j: (j.company.lower(), j.title.lower()))
    else:
        out.sort(key=lambda j: j.posted or "", reverse=True)

    st.caption(f"{len(out)} internships match your filters · {len(jobs)} fit your preferences · "
               f"{db.count(conn)} saved postings · {checked}")
    limit = st.session_state.get("feed_limit", 40)
    for j in out[:limit]:
        with st.container(border=True):
            st.markdown(_card_html(j, scores.get(j.id), tracked.get(j.id, "")), unsafe_allow_html=True)
            _job_actions(j, tracked.get(j.id, ""))
    if len(out) > limit and st.button(f"Show more ({len(out) - limit} left)", key="feed_more"):
        st.session_state["feed_limit"] = limit + 40
        st.rerun(scope="fragment")


def profile_page():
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


# ---------------------------------------------------------------- "did you apply?"
_WATCH_JS = """<script>
const P = window.parent, D = P.document;
// Replace any listeners from an earlier copy of this frame.
if (P.__sosukeClick) D.removeEventListener('click', P.__sosukeClick, true);
if (P.__sosukeVis) D.removeEventListener('visibilitychange', P.__sosukeVis);
P.__sosukeClick = (e) => {
  const a = e.target.closest && e.target.closest('a[data-apply-id]');
  if (!a) return;
  const b = D.querySelector('.st-key-op_' + a.dataset.applyId + ' button');
  if (b) setTimeout(() => b.click(), 50);   // record it; the link itself opens normally
};
P.__sosukeVis = () => {
  if (D.visibilityState !== 'visible') return;
  const b = D.querySelector('.st-key-return_ping button');
  if (b) b.click();                          // came back to Sōsuke: ask about applications
};
D.addEventListener('click', P.__sosukeClick, true);
D.addEventListener('visibilitychange', P.__sosukeVis);
</script>"""


def _watch_page() -> None:
    """Notice Apply clicks and returns to this browser tab (hidden helpers, see _WATCH_JS)."""
    components.html(_WATCH_JS, height=0)
    with st.container(key="return_ping"):
        if st.button("back", key="return_ping_btn"):
            st.session_state.pop("apply_snooze", None)  # "Not yet" lasts until you leave and come back


@st.dialog("Did you apply?")
def _apply_dialog(job) -> None:
    st.markdown(f"You opened the application for **{job.title}** at **{job.company}**.")
    st.caption("Yes moves it to your Applied tab with a follow-up date a week from today.")
    c1, c2, c3 = st.columns(3)
    if c1.button("Yes, I applied", type="primary", width="stretch"):
        db.set_status(conn, job.id, "Applied", remind_on=(dt.date.today() + dt.timedelta(days=7)).isoformat())
        db.clear_opened(conn, job.id)
        st.toast(f"Moved {job.company} to Applied.")
        st.rerun()
    if c2.button("Not yet", width="stretch"):
        st.session_state.setdefault("apply_snooze", set()).add(job.id)
        st.rerun()
    if c3.button("No", width="stretch", help="Stop asking about this one"):
        db.clear_opened(conn, job.id)
        st.rerun()


def _ask_if_applied() -> None:
    snoozed = st.session_state.get("apply_snooze", set())
    tracked = db.statuses(conn)
    for job_id in db.opened(conn):
        if tracked.get(job_id, {}).get("status") in ui_myjobs.APPLIED:
            db.clear_opened(conn, job_id)  # already marked applied another way
            continue
        if job_id in snoozed:
            continue
        job = db.get_job(conn, job_id)
        if job:
            _apply_dialog(job)
            return  # one question at a time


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

all_jobs = apply_filters(db.load_jobs(conn), prefs)
all_scores = matcher.score_jobs(all_jobs, resume.load_text(), prefs)

_watch_page()
_ask_if_applied()

n_applied = sum(1 for v in db.statuses(conn).values() if v["status"] in ui_myjobs.APPLIED)
tab_feed, tab_mine, tab_applied, tab_resume, tab_letter, tab_chat, tab_profile = st.tabs(
    ["Job feed", "Saved", f"Applied ({n_applied})" if n_applied else "Applied", "Resume", "Cover letter",
     "Assistant", "Profile"])
with tab_feed:
    feed_page(all_jobs, all_scores)
with tab_mine:
    ui_myjobs.render(conn, all_scores, ui_myjobs.SAVED, "sv")
with tab_applied:
    ui_myjobs.render(conn, all_scores, ui_myjobs.APPLIED, "ap")
with tab_resume:
    ui_docs.resume_tab(conn, all_jobs, all_scores)
with tab_letter:
    ui_docs.letter_tab(conn, all_jobs, all_scores, prefs.name)
with tab_chat:
    chat_page()
with tab_profile:
    profile_page()
if goto := st.session_state.pop("goto_tab", None):
    _open_tab(goto)
