"""Background checks for new postings while the app is open."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

from . import alerts, db, descriptions, enrich, fetcher
from .profile import Preferences

log = logging.getLogger("sosuke.scheduler")
CHECK_EVERY_MIN = 15  # Simplify's list updates many times an hour; company boards are cheap to read


@dataclass
class Status:
    last_check: float = 0.0
    last_new: int = 0
    running: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def check_once(status: Status, secrets: dict | None = None) -> None:
    """Fetch every source into its own DB connection (safe off the main thread)."""
    if not status.lock.acquire(blocking=False):
        return  # a check is already running
    try:
        status.running = True
        conn = db.connect()
        prefs = Preferences.load()
        _, new = fetcher.refresh(conn, prefs, secrets)
        status.last_new = new
        # Read posting pages for matching jobs that came without a description.
        shown, maybe = enrich.candidates(db.load_jobs(conn), prefs)
        descriptions.fill(conn, shown)
        descriptions.fill(conn, maybe, limit=40)  # out-of-area jobs: look for relocation help
        # Let the local models read new jobs (skills, relocation, meaning). Skips if Ollama is off.
        enrich.run(conn, prefs)
        alerts.check(conn, prefs)  # macOS notification for strong new matches
        conn.close()
        status.last_check = time.time()
    except Exception:  # never let the background loop die
        log.exception("background check failed")
    finally:
        status.running = False
        status.lock.release()


def start(secrets: dict | None = None, every_min: int = CHECK_EVERY_MIN) -> Status:
    status = Status()
    if os.environ.get("SOSUKE_NO_BACKGROUND"):  # for demos and test copies: no automatic checks
        return status

    def loop():
        while True:
            check_once(status, secrets)
            time.sleep(every_min * 60)

    threading.Thread(target=loop, daemon=True, name="sosuke-fetch").start()
    return status
