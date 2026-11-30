"""macOS notifications when strong new matches show up.

After each background check, jobs first seen since the last alert that score at or above
your alert threshold (Strong fit, 80, by default) produce one notification. The alert
time is saved in the database, so the app and the launchd check never alert twice.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import sys

from . import db, enrich, resume
from .profile import Preferences

log = logging.getLogger("sosuke.alerts")
DEFAULT_MIN = 80


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # same format as first_seen


def new_strong_matches(conn, prefs: Preferences, resume_text: str, since: str, min_score: int) -> list[tuple]:
    """[(job, match)] first seen after `since` that score at least `min_score`, best first."""
    jobs, scores = enrich.jobs_and_scores(conn, prefs, resume_text)
    tracked = db.statuses(conn)
    hits = [(j, scores[j.id]) for j in jobs
            if j.id in scores and scores[j.id].score >= min_score and (j.first_seen or "") > since
            and j.id not in tracked]
    return sorted(hits, key=lambda x: -x[1].score)


def message(hits: list[tuple]) -> tuple[str, str]:
    j, m = hits[0]
    title = f"{len(hits)} strong new match{'es' if len(hits) > 1 else ''}" if len(hits) > 1 else "Strong new match"
    body = f"{j.company}: {j.title} ({m.score})"
    if len(hits) > 1:
        body += f", and {len(hits) - 1} more"
    return title, body


def notify(title: str, body: str, runner=subprocess.run) -> bool:
    """Show a macOS notification. Returns False off macOS or if osascript fails."""
    if sys.platform != "darwin":
        return False
    script = f"display notification {json.dumps(body)} with title \"Sōsuke\" subtitle {json.dumps(title)}"
    try:
        runner(["osascript", "-e", script], check=True, capture_output=True, timeout=10)
        return True
    except Exception as e:  # noqa: BLE001
        log.info("notification failed: %s", e)
        return False


def check(conn, prefs: Preferences | None = None, resume_text: str | None = None, runner=subprocess.run) -> int:
    """Alert about strong new matches since the last check. Returns how many were found."""
    prefs = prefs or Preferences.load()
    if db.get_setting(conn, "alerts_on", "1") != "1":
        return 0
    resume_text = resume.load_text() if resume_text is None else resume_text
    since = db.get_setting(conn, "alerts_since", "")
    now = _now()
    db.set_setting(conn, "alerts_since", now)
    if not since or not resume_text.strip():
        return 0  # first run: start watching from now, don't announce the whole backlog
    min_score = int(db.get_setting(conn, "alerts_min", str(DEFAULT_MIN)) or DEFAULT_MIN)
    hits = new_strong_matches(conn, prefs, resume_text, since, min_score)
    if hits:
        notify(*message(hits), runner=runner)
    return len(hits)
