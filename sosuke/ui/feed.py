"""Job feed tab: filters, sort, job cards with fit scores and action buttons."""
from __future__ import annotations

import dataclasses
import datetime as dt
import html
import time

import streamlit as st

from .. import db, matcher, resume, scheduler
from ..filters import apply_filters
from .common import GROUPS, background_checks, follow_up_date, get_conn, prefs, secrets
from .tracked import APPLIED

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


def _job_actions(j, status: str) -> None:
    conn = get_conn()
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
    applied = status in APPLIED
    if c[2].button("Applied ✓" if applied else "Applied", key=f"ap_{j.id}", width="stretch",
                   disabled=applied, help="Mark it applied; set a follow-up date on your Saved and Applied tabs"):
        db.set_status(conn, j.id, "Applied", remind_on=follow_up_date())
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


def render(scores) -> None:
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
    conn, prefs_ = get_conn(), prefs()
    if status.running and db.count(conn) == 0:
        st.info("First check in progress: gathering postings from every source (about 30 seconds)…")
        return
    checked = "checking now…" if status.running else "not yet checked"
    if status.last_check and not status.running:
        mins = int((time.time() - status.last_check) // 60)
        checked = f"last checked {'just now' if mins < 1 else f'{mins} min ago'} · {status.last_new} new"

    jobs = apply_filters(db.load_jobs(conn), prefs_)
    scores = matcher.score_jobs(jobs, resume.load_text(), prefs_)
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
        fields = r3[0].multiselect("Field of work", prefs_.fields, key="f_fields", placeholder="All my fields")
        sources = r3[1].multiselect("Source", sorted({j.source for j in jobs}), key="f_sources",
                                    placeholder="All sources")
        min_score = r3[2].slider("Minimum fit score", 0, 100, prefs_.min_score, step=5, key="f_min",
                                 disabled=not scores)
        r4 = st.columns(3)
        reloc_only = r4[0].toggle("Relocation help only", key="f_reloc")
        show_applied = r4[1].toggle("Show jobs I applied to", key="f_show_applied")
        show_hidden = r4[2].toggle("Show hidden jobs", key="f_show_hidden")

    q = query.strip().lower()
    field_prefs = dataclasses.replace(prefs_, fields=fields)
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
        if not show_applied and st_ in APPLIED:  # they live on the Applied tab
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

