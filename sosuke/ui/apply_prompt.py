"""The "Did you apply?" question after you click Apply and come back to Sōsuke."""
from __future__ import annotations

import streamlit as st

from .. import db
from .common import follow_up_date, get_conn, run_js
from .tracked import APPLIED

WATCH_JS = """<script>
const P = window.parent, D = P.document;
// Replace any listeners from an earlier copy of this frame.
if (P.__sosukeClick) D.removeEventListener('click', P.__sosukeClick, true);
if (P.__sosukeVis) D.removeEventListener('visibilitychange', P.__sosukeVis);
P.__sosukeClick = (e) => {
  const a = e.target.closest && e.target.closest('a[data-apply-id]');
  if (!a) return;
  // Feed cards use key op_<id>; chat cards op_<id>_<n>. Either records the click.
  const b = D.querySelector('[class*="st-key-op_' + a.dataset.applyId + '"] button');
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


def watch_page() -> None:
    """Notice Apply clicks and returns to this browser tab (hidden helpers, see WATCH_JS)."""
    run_js(WATCH_JS, "watch")
    with st.container(key="return_ping"):
        if st.button("back", key="return_ping_btn"):
            st.session_state.pop("apply_snooze", None)  # "Not yet" lasts until you leave and come back


@st.dialog("Did you apply?")
def _apply_dialog(job) -> None:
    conn = get_conn()
    st.markdown(f"You opened the application for **{job.title}** at **{job.company}**.")
    st.caption("Yes moves it to your Applied tab with a follow-up date a week from today.")
    c1, c2, c3 = st.columns(3)
    if c1.button("Yes, I applied", type="primary", width="stretch"):
        db.set_status(conn, job.id, "Applied", remind_on=follow_up_date())
        db.clear_opened(conn, job.id)
        st.toast(f"Moved {job.company} to Applied.")
        st.rerun()
    if c2.button("Not yet", width="stretch"):
        st.session_state.setdefault("apply_snooze", set()).add(job.id)
        st.rerun()
    if c3.button("No", width="stretch", help="Stop asking about this one"):
        db.clear_opened(conn, job.id)
        st.rerun()


def ask_if_applied() -> None:
    conn = get_conn()
    snoozed = st.session_state.get("apply_snooze", set())
    tracked = db.statuses(conn)
    for job_id in db.opened(conn):
        if tracked.get(job_id, {}).get("status") in APPLIED:
            db.clear_opened(conn, job_id)  # already marked applied another way
            continue
        if job_id in snoozed:
            continue
        job = db.get_job(conn, job_id)
        if job:
            _apply_dialog(job)
            return  # one question at a time

