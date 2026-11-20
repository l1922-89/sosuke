"""SQLite storage for jobs (data/sosuke.db, git-ignored)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .models import Job

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "sosuke.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT, title TEXT, company TEXT, location TEXT, url TEXT,
    description TEXT, posted TEXT, remote INTEGER, terms TEXT DEFAULT '',
    first_seen TEXT DEFAULT (datetime('now')),
    last_seen TEXT DEFAULT (datetime('now'))
);
"""

COLS = ["source", "title", "company", "location", "url", "description", "posted", "remote", "terms"]


def connect(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "terms" not in cols:  # databases made before the terms column existed
        conn.execute("ALTER TABLE jobs ADD COLUMN terms TEXT DEFAULT ''")
    return conn


def save_jobs(conn: sqlite3.Connection, jobs: list[Job]) -> int:
    """Insert new jobs and refresh last_seen on known ones. Returns count of new jobs."""
    before = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    conn.executemany(
        f"""INSERT INTO jobs (id, {', '.join(COLS)}) VALUES (?, {', '.join('?' * len(COLS))})
            ON CONFLICT(id) DO UPDATE SET last_seen = datetime('now'), url = excluded.url,
            description = CASE WHEN excluded.description != '' THEN excluded.description
                               ELSE jobs.description END,
            terms = CASE WHEN excluded.terms != '' THEN excluded.terms ELSE jobs.terms END""",
        [(j.id, *[getattr(j, c) for c in COLS]) for j in jobs],
    )
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] - before


def load_jobs(conn: sqlite3.Connection) -> list[Job]:
    rows = conn.execute(
        f"SELECT {', '.join(COLS)}, first_seen FROM jobs ORDER BY first_seen DESC, posted DESC").fetchall()
    return [Job(**{**dict(r), "remote": bool(r["remote"])}) for r in rows]


def count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
