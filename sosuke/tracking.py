"""Applied dashboard numbers and follow-up nudges, from the job_status table."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from . import db

FOLLOW_UP_DAYS = 7     # no reply a week after applying: send a short follow-up
GIVE_UP_DAYS = 30      # a month with no reply: probably closed, consider marking Rejected
APPLY_SOON_DAYS = 3    # saved job with an apply-by date this close


def _d(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


@dataclass
class Summary:
    applied: int          # everything you sent (Applied + Interview + Offer + Rejected)
    waiting: int          # still Applied, no answer yet
    interviews: int       # reached Interview or Offer
    offers: int
    rejected: int
    this_week: int        # applications sent in the last 7 days
    by_week: list[tuple[str, int]]   # (week starting, applications), oldest first, last 8 weeks

    @property
    def response_rate(self) -> int:
        """Percent of applications that got any answer (interview, offer or rejection)."""
        return round(100 * (self.interviews + self.rejected) / self.applied) if self.applied else 0

    @property
    def interview_rate(self) -> int:
        return round(100 * self.interviews / self.applied) if self.applied else 0


def summary(conn, today: dt.date | None = None) -> Summary:
    today = today or dt.date.today()
    rows = [r for r in db.statuses(conn).values() if r["status"] in db.SENT]
    n = lambda *s: sum(r["status"] in s for r in rows)
    days = [_d(r.get("applied_on")) for r in rows]
    monday = today - dt.timedelta(days=today.weekday())
    weeks = [monday - dt.timedelta(weeks=k) for k in range(7, -1, -1)]
    by_week = [(w.isoformat(), sum(1 for d in days if d and w <= d < w + dt.timedelta(days=7))) for w in weeks]
    return Summary(applied=len(rows), waiting=n("Applied"), interviews=n("Interview", "Offer"), offers=n("Offer"),
                   rejected=n("Rejected"), this_week=sum(1 for d in days if d and (today - d).days < 7),
                   by_week=by_week)


@dataclass
class Nudge:
    job_id: str
    kind: str      # "interview" | "follow_up" | "stale" | "apply_soon"
    text: str
    urgent: bool = False


def nudges(conn, today: dt.date | None = None) -> list[Nudge]:
    """What needs doing now, most urgent first."""
    today = today or dt.date.today()
    out = []
    for jid, s in db.statuses(conn).items():
        job = db.get_job(conn, jid)
        if job is None:
            continue
        name = f"{job.company} — {job.title}"
        iv, rem, applied = _d(s.get("interview_on")), _d(s.get("remind_on")), _d(s.get("applied_on"))
        if s["status"] == "Interview" and iv and 0 <= (iv - today).days <= 3:
            when = "today" if iv == today else "tomorrow" if (iv - today).days == 1 else f"on {iv:%a %b} {iv.day}"
            out.append(Nudge(jid, "interview", f"Interview {when}: {name}. Open interview prep.", True))
        elif s["status"] == "Applied" and applied:
            age = (today - applied).days
            if age >= GIVE_UP_DAYS:
                out.append(Nudge(jid, "stale", f"No reply in {age} days from {name}. Mark it Rejected "
                                               "or send one last check-in."))
            elif (rem and rem <= today) or (not rem and age >= FOLLOW_UP_DAYS):
                out.append(Nudge(jid, "follow_up", f"Follow up with {name}: applied {age} days ago.",
                                 bool(rem and rem < today)))
        elif s["status"] == "Saved" and rem and (rem - today).days <= APPLY_SOON_DAYS:
            left = (rem - today).days
            due = "is past" if left < 0 else "is today" if left == 0 else f"is in {left} day{'s' * (left > 1)}"
            out.append(Nudge(jid, "apply_soon", f"Apply-by date {due}: {name}.", left <= 1))
    order = ["interview", "apply_soon", "follow_up", "stale"]
    return sorted(out, key=lambda n: (not n.urgent, order.index(n.kind)))


def follow_up_email(job, name: str = "") -> str:
    """A short, polite follow-up the user can copy. Nothing is sent automatically."""
    sign = name or "[Your name]"
    return (f"Subject: Following up on my {job.title} application\n\n"
            f"Hello,\n\nI applied for the {job.title} role at {job.company} recently and wanted to follow up. "
            "I'm still very interested and would be glad to share anything else that would help. "
            f"Thank you for your time.\n\nBest,\n{sign}")
