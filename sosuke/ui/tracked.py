"""Saved and Applied tabs: saved/applied/interview tracking, Calendar and Reminders."""
from __future__ import annotations

import datetime as dt
import html

import streamlit as st

from .. import db, interview, llm, maccalendar, macreminders as mac, resume, tracking
from .common import prefs

ORDER = ["Interview", "Applied", "Saved", "Offer", "Rejected", "Hidden"]
SAVED = ["Saved", "Hidden"]
APPLIED = ["Applied", "Interview", "Offer", "Rejected"]


def _date(v):
    return dt.date.fromisoformat(v) if v else None


def render(conn, scores: dict, statuses: list[str], key: str) -> None:
    """One list of tracked jobs. Saved tab: Saved/Hidden. Applied tab: Applied/Interview/Offer."""
    tracked = {k: v for k, v in db.statuses(conn).items() if v["status"] in statuses}
    if not tracked:
        st.info("Nothing here yet. On the Job feed, use **Save** on any internship."
                if "Saved" in statuses else
                "Nothing here yet. After you click **Apply** on a job, Sōsuke asks if you applied; "
                "say Yes and it lands here.")
    if key == "ap" and tracked:
        _dashboard(conn)
    elif tracked:
        counts = {s: sum(1 for t in tracked.values() if t["status"] == s) for s in statuses}
        st.caption(" · ".join(f"{s}: {n}" for s, n in counts.items() if n) or "")
    _nudges(conn, statuses)

    default = [s for s in statuses if s not in ("Hidden", "Rejected")]
    show = st.segmented_control("Show", statuses, default=default, selection_mode="multi", key=f"{key}_show")
    rows = [(jid, t) for jid, t in tracked.items() if t["status"] in (show or [])]
    rows.sort(key=lambda r: (ORDER.index(r[1]["status"]), r[1].get("remind_on") or "9999"))
    for jid, t in rows:
        job = db.get_job(conn, jid)
        if job is None:
            continue
        m = scores.get(jid)
        with st.container(border=True):
            e = html.escape
            pill = (f'<span class="fit-pill fit-{m.band.split()[0].lower()}">{m.score} · {e(m.band)}</span>'
                    if m else "")
            st.markdown(f'<div class="board-card-company">{e(job.company)}</div>'
                        f'<div class="job-title-row"><a class="job-title" href="{e(job.url)}" target="_blank">'
                        f'{e(job.title)}</a>{pill}</div>'
                        f'<div class="board-card-meta">{e(job.location or "n/a")} · via {e(job.source)}</div>',
                        unsafe_allow_html=True)
            c1, c2, c3 = st.columns([1.2, 1.3, 1], vertical_alignment="bottom")
            status = c1.selectbox("Status", db.STATUSES, db.STATUSES.index(t["status"]), key=f"{key}_st_{jid}")
            label = "Follow up on" if status == "Applied" else "Apply by"
            remind = c2.date_input(label, _date(t.get("remind_on")), key=f"{key}_rem_{jid}", format="MM/DD/YYYY")
            c3.markdown(f'<a class="apply-btn apply-full" href="{e(job.apply_url)}" target="_blank" '
                        'rel="noopener">Apply ↗</a>', unsafe_allow_html=True)
            # Less-used fields fold away; they open on their own once there's something in them.
            details = st.expander("Interview, notes and calendar",
                                  expanded=bool(t.get("interview_on") or t.get("notes")))
            d1, d2 = details.columns([1.3, 1])
            iv_day = d1.date_input("Interview", _date(t.get("interview_on")), key=f"{key}_iv_{jid}",
                                   format="MM/DD/YYYY")
            iv_time = d2.time_input("Time", dt.time.fromisoformat(t["interview_time"]) if t.get("interview_time")
                                    else dt.time(10, 0), key=f"{key}_ivt_{jid}", step=900)
            notes = details.text_input("Notes", t.get("notes") or "", key=f"{key}_n_{jid}",
                                       placeholder="Recruiter name, referral, what they asked…")
            new = dict(remind_on=remind.isoformat() if remind else None,
                       interview_on=iv_day.isoformat() if iv_day else None,
                       interview_time=iv_time.strftime("%H:%M") if iv_day else None, notes=notes)
            old = {k: t.get(k) for k in new}
            if status != t["status"] or new != old:
                db.set_status(conn, jid, status, **new)
                st.toast("Saved")

            for d in db.documents(conn, job_id=jid):
                if d["kind"] == "prep":
                    with st.expander(f"Interview prep · {d['created'][:10]}"):
                        st.markdown(d["body"])
                        st.download_button("Download", d["body"].encode(), f"Interview_prep_{job.company}.md"
                                           .replace(" ", "_"), "text/markdown", key=f"{key}_pdl_{d['id']}")
                    continue
                kind = "Resume" if d["kind"] == "resume" else "Cover letter"
                st.download_button(f"{kind} · saved {d['created'][:10]}", d["body"].encode(),
                                   f"{kind.replace(' ', '_')}_{job.company}.txt".replace(" ", "_"),
                                   "text/plain", key=f"{key}_doc_{d['id']}", type="tertiary")
            b2, b3, b4 = details.columns(3)
            if iv_day and b2.button("Interview → Calendar", key=f"{key}_cal_{jid}", width="stretch"):
                _to_calendar(f"iv-{jid}", f"Interview: {job.company} — {job.title}", iv_day,
                             iv_time.strftime("%H:%M"), job.apply_url)
            if remind and b3.button(f"{label} → Calendar", key=f"{key}_calr_{jid}", width="stretch"):
                _to_calendar(f"rem-{jid}", f"{label}: {job.company} — {job.title}", remind, None, job.apply_url)
            if status in ("Applied", "Interview") and b4.button("Interview prep", key=f"{key}_prep_{jid}",
                                                               width="stretch"):
                _make_prep(conn, job, m)

    if key == "ap":  # Calendar and Reminders live on the Applied tab, folded away until needed
        with st.expander("Reminders and Calendar"):
            _reminders_section(conn)
            _calendar_export(conn)


def _dashboard(conn) -> None:
    sm = tracking.summary(conn)
    c = st.columns(5)
    c[0].metric("Applied", sm.applied, f"{sm.this_week} this week" if sm.this_week else None, delta_color="off")
    c[1].metric("Waiting to hear", sm.waiting)
    c[2].metric("Interviews", sm.interviews)
    c[3].metric("Offers", sm.offers)
    c[4].metric("Response rate", f"{sm.response_rate}%", help="Applications that got any answer: an interview, "
                "an offer or a rejection.")


def _nudges(conn, statuses: list[str]) -> None:
    kinds = {"apply_soon"} if "Saved" in statuses else {"interview", "follow_up", "stale"}
    todo = [n for n in tracking.nudges(conn) if n.kind in kinds]
    if not todo:
        return
    st.markdown("**To do**")
    for n in todo:
        icon = "**Now** ·" if n.urgent else ""
        if n.kind == "follow_up":
            with st.expander(f"{icon} {n.text}".strip()):
                job = db.get_job(conn, n.job_id)
                st.caption("A short follow-up you can copy into email or LinkedIn. Sōsuke never sends anything.")
                st.code(tracking.follow_up_email(job, prefs().name), language=None, wrap_lines=True)
                c1, c2 = st.columns(2)
                if c1.button("I followed up", key=f"fu_done_{n.job_id}", width="stretch",
                             help="Sets the next check-in a week from today"):
                    nxt = (dt.date.today() + dt.timedelta(days=tracking.FOLLOW_UP_DAYS)).isoformat()
                    db.set_status(conn, n.job_id, "Applied", remind_on=nxt)
                    st.rerun()
                if c2.button("They said no", key=f"fu_no_{n.job_id}", width="stretch"):
                    db.set_status(conn, n.job_id, "Rejected", remind_on=None)
                    st.rerun()
        else:
            st.markdown(f"{icon} {n.text}".strip())


def _make_prep(conn, job, match) -> None:
    text = resume.load_text()
    missing = match.missing if match else []
    with st.spinner("Writing your interview prep on this computer (a minute or two)…"):
        try:
            body = interview.write(job, text, missing, llm.DEFAULT_MODEL) if text.strip() else None
        except RuntimeError as e:
            st.caption(f"{e} Made a basic prep sheet instead.")
            body = None
        body = body or interview.basic(job, text, missing)
    db.save_document(conn, "prep", f"{job.company} — {job.title}", body, job.id)
    st.rerun()


def _to_calendar(uid, summary, day, time_str, url):
    if maccalendar.available():
        try:
            maccalendar.add(uid, summary, day, time_str, description=url)
            st.toast("Opened in Calendar. Pick a calendar there to finish adding it.")
        except Exception as e:  # noqa: BLE001 (show any failure to the user)
            st.error(f"Couldn't open Calendar: {e}")
    else:
        st.download_button("Download event (.ics)", maccalendar.event(uid, summary, day, time_str, description=url),
                           file_name=f"{uid}.ics", mime="text/calendar", key=f"dl_{uid}")


def _reminders_section(conn):
    st.markdown("**Reminders app**")
    if not mac.available():
        st.caption("Reminders sync works on macOS only.")
        return
    st.caption("Two-way: Sōsuke's dates become reminders, and ticking off an “Apply:” reminder "
               "marks that job Applied here. The first time, macOS asks to let this app control Reminders.")
    c1, c2 = st.columns([1, 2])
    list_name = c1.text_input("List", db.get_setting(conn, "rem_list", mac.DEFAULT_LIST), key="rem_list")
    saved = set((db.get_setting(conn, "rem_kinds", "apply,fu,st") or "").split(","))
    kinds = c2.multiselect("What to sync", list(mac.KINDS), [k for k in mac.KINDS if k in saved],
                           format_func=mac.KINDS.get, key="rem_kinds")
    if st.button("Sync with Reminders", type="primary", key="rem_sync"):
        db.set_setting(conn, "rem_list", list_name)
        db.set_setting(conn, "rem_kinds", ",".join(kinds))
        with st.spinner("Talking to Reminders…"):
            try:
                r = mac.sync(conn, list_name, set(kinds))
            except mac.RemindersError as e:
                st.error(str(e))
            else:
                st.success(f"Done: {r['created']} added, {r['updated']} updated, "
                           f"{r['pulled']} ticked off on your Mac brought back here.")
                for err in r["errors"]:
                    st.caption(f"Problem: {err}")


def _calendar_export(conn):
    st.markdown("**Calendar**")
    items = mac.desired_items(conn, {"apply", "fu", "st"})
    if not items:
        st.caption("Add an apply-by, follow-up or interview date above and it can go on your calendar.")
        return
    from ..ics import _CRLF
    events = []
    for key, it in items.items():
        day, _, tm = it["due"].partition("T")
        timed = key.startswith("st:")
        events.append(maccalendar.event(key, it["name"], day, tm[:5] if timed else None, description=it["body"]))
    # Merge single-event calendars into one file.
    body = [l for e in events for l in e.split(_CRLF)[4:-2]]
    cal = _CRLF.join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sosuke//Sosuke//EN",
                      "CALSCALE:GREGORIAN", *body, "END:VCALENDAR"]) + _CRLF
    st.caption(f"{len(items)} dates. The buttons on each job add one event; this adds them all at once.")
    st.download_button("Download all dates (.ics)", cal, file_name="sosuke.ics", mime="text/calendar",
                       key="cal_all")
