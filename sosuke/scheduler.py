"""Background checks for new postings while the app is open.

Two loops, so new postings are never stuck behind the slow part:
- fetch: every 2 minutes, read every job source (about 2 seconds) and pages for new jobs that lack a description.
- read:  the local models read new jobs (skills, relocation) whenever there are some, pausing while you chat.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

from . import alerts, db, descriptions, enrich, fetcher
from .profile import Preferences

log = logging.getLogger("sosuke.scheduler")
CHECK_EVERY_MIN = 2   # a full fetch takes ~2 s, so checking often is cheap
READ_EVERY_MIN = 1    # how often the model-reading loop looks for unread jobs


@dataclass
class Status:
    last_check: float = 0.0
    last_new: int = 0
    running: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    read_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def check_once(status: Status, secrets: dict | None = None, read: bool = False) -> None:
    """Fetch every source into its own DB connection (safe off the main thread).

    With read=True (the scheduled check from launchd), the models also read the new jobs afterwards.
    """
    if not status.lock.acquire(blocking=False):
        return  # a check is already running
    try:
        status.running = True
        conn = db.connect()
        prefs = Preferences.load()
        _, new = fetcher.refresh(conn, prefs, secrets)
        status.last_new = new
        status.last_check = time.time()
        # Read posting pages for matching jobs that came without a description .
        shown, maybe = enrich.candidates(db.load_jobs(conn), prefs)
        descriptions.fill(conn, shown, limit=60)
        descriptions.fill(conn, maybe, limit=20)  # out-of-area jobs: look for relocation help
        alerts.check(conn, prefs)  # macOS notification for strong new matches
        conn.close()
    except Exception:  # never let the background loop die
        log.exception("background check failed")
    finally:
        status.running = False
        status.lock.release()
    if read:
        read_once(status)


def read_once(status: Status) -> None:
    """Let the local models read jobs they haven't read yet. Skips if Ollama is off or you're chatting."""
    if not status.read_lock.acquire(blocking=False):
        return
    try:
        conn = db.connect()
        enrich.run(conn, Preferences.load())
        conn.close()
    except Exception:
        log.exception("background read failed")
    finally:
        status.read_lock.release()


def start(secrets: dict | None = None, every_min: float = CHECK_EVERY_MIN) -> Status:
    status = Status()
    if os.environ.get("SOSUKE_NO_BACKGROUND"):  # for demos and test copies: no automatic checks
        return status

    def fetch_loop():
        while True:
            check_once(status, secrets)
            time.sleep(every_min * 60)

    def read_loop():
        while True:
            read_once(status)
            time.sleep(READ_EVERY_MIN * 60)

    threading.Thread(target=fetch_loop, daemon=True, name="sosuke-fetch").start()
    threading.Thread(target=read_loop, daemon=True, name="sosuke-read").start()
    return status
