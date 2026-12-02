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

SCHEMA_TRACKING = """
CREATE TABLE IF NOT EXISTS job_status (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,             -- Saved | Applied | Interview | Offer | Hidden
    remind_on TEXT,                   -- YYYY-MM-DD: "apply by" / follow-up date
    interview_on TEXT,                -- YYYY-MM-DD
    interview_time TEXT,              -- HH:MM
    notes TEXT DEFAULT '',
    updated TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,                      -- NULL = not tied to a job
    kind TEXT NOT NULL,               -- resume | letter
    name TEXT NOT NULL,
    body TEXT NOT NULL,
    created TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS mac_links (
    key TEXT PRIMARY KEY, reminder_id TEXT, title TEXT, due TEXT, state TEXT
);
CREATE TABLE IF NOT EXISTS opened (     -- Apply links you clicked but haven't confirmed
    job_id TEXT PRIMARY KEY, opened TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chats (       -- saved Assistant conversations
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    data TEXT NOT NULL,                   -- JSON: messages, extras, tools
    updated TEXT DEFAULT (datetime('now'))
);
"""

STATUSES = ["Saved", "Applied", "Interview", "Offer", "Rejected", "Hidden"]
SENT = {"Applied", "Interview", "Offer", "Rejected"}  # statuses that mean you applied

COLS = ["source", "title", "company", "location", "url", "description", "posted", "remote", "terms"]


def connect(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)  # wait for a background write
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_TRACKING)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "terms" not in cols:  # databases made before the terms column existed
        conn.execute("ALTER TABLE jobs ADD COLUMN terms TEXT DEFAULT ''")
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(job_status)")}
    if "applied_on" not in tcols:  # the day you applied, for the Applied dashboard
        conn.execute("ALTER TABLE job_status ADD COLUMN applied_on TEXT")
        conn.execute("UPDATE job_status SET applied_on = date(updated) WHERE status IN "
                     "('Applied', 'Interview', 'Offer', 'Rejected')")
        conn.commit()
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


# ---------------------------------------------------------------- tracking
def get_job(conn, job_id: str) -> Job | None:
    r = conn.execute(f"SELECT {', '.join(COLS)}, first_seen FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return Job(**{**dict(r), "remote": bool(r["remote"])}) if r else None


def statuses(conn) -> dict[str, dict]:
    """{job_id: {status, remind_on, interview_on, interview_time, notes}}"""
    return {r["job_id"]: dict(r) for r in conn.execute("SELECT * FROM job_status")}


def set_status(conn, job_id: str, status: str | None, **fields) -> None:
    """Set a job's status (None clears it). Extra fields: remind_on, interview_on, interview_time, notes."""
    if status is None:
        conn.execute("DELETE FROM job_status WHERE job_id = ?", (job_id,))
    else:
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}")
        conn.execute("INSERT INTO job_status (job_id, status) VALUES (?, ?) ON CONFLICT(job_id) "
                     "DO UPDATE SET status = excluded.status, updated = datetime('now')", (job_id, status))
        if status in SENT:
            conn.execute("UPDATE job_status SET applied_on = date('now', 'localtime') "
                         "WHERE job_id = ? AND applied_on IS NULL", (job_id,))
        for k, v in fields.items():
            if k not in {"remind_on", "interview_on", "interview_time", "notes", "applied_on"}:
                raise ValueError(k)
            conn.execute(f"UPDATE job_status SET {k} = ? WHERE job_id = ?", (v, job_id))
    conn.commit()


def save_document(conn, kind: str, name: str, body: str, job_id: str | None = None) -> int:
    if not name.strip() or not body.strip():
        raise ValueError("Give it a name and some text first.")
    cur = conn.execute("INSERT INTO documents (job_id, kind, name, body) VALUES (?, ?, ?, ?)",
                       (job_id, kind, name.strip(), body))
    conn.commit()
    return cur.lastrowid


def documents(conn, kind: str | None = None, job_id: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM documents WHERE 1=1", []
    if kind:
        q += " AND kind = ?"; args.append(kind)
    if job_id:
        q += " AND job_id = ?"; args.append(job_id)
    return [dict(r) for r in conn.execute(q + " ORDER BY created DESC, id DESC", args)]


def delete_document(conn, doc_id: int) -> None:
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    conn.commit()


def get_setting(conn, key: str, default: str = "") -> str:
    r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))
    conn.commit()


# Reminders links (same shape KTProject's macreminders.sync expects)
def load_mac_links(conn) -> dict[str, dict]:
    return {r["key"]: dict(r) for r in conn.execute("SELECT * FROM mac_links")}


def save_mac_link(conn, key, reminder_id, title, due, state) -> None:
    conn.execute("INSERT OR REPLACE INTO mac_links VALUES (?, ?, ?, ?, ?)", (key, reminder_id, title, due, state))
    conn.commit()


def set_mac_link_state(conn, key, state) -> None:
    conn.execute("UPDATE mac_links SET state = ? WHERE key = ?", (state, key))
    conn.commit()


# "Did you apply?" — Apply links clicked, waiting for an answer
def mark_opened(conn, job_id: str) -> None:
    conn.execute("INSERT OR REPLACE INTO opened (job_id) VALUES (?)", (job_id,))
    conn.commit()


def opened(conn) -> list[str]:
    return [r["job_id"] for r in conn.execute("SELECT job_id FROM opened ORDER BY opened")]


def clear_opened(conn, job_id: str) -> None:
    conn.execute("DELETE FROM opened WHERE job_id = ?", (job_id,))
    conn.commit()


# ---- Saved Assistant conversations -------------------------------------------------------------

def save_chat(conn, chat_id: int | None, title: str, data: dict) -> int:
    """Create or update a conversation; returns its id."""
    blob = json.dumps(data, default=str)
    if chat_id:
        conn.execute("UPDATE chats SET data = ?, updated = datetime('now') WHERE id = ?", (blob, chat_id))
    else:
        chat_id = conn.execute("INSERT INTO chats (title, data) VALUES (?, ?)", (title, blob)).lastrowid
    conn.commit()
    return chat_id


def list_chats(conn, limit: int = 50) -> list[dict]:
    rows = conn.execute("SELECT id, title, updated FROM chats ORDER BY updated DESC, id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def load_chat(conn, chat_id: int) -> dict | None:
    r = conn.execute("SELECT data FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return json.loads(r["data"]) if r else None


def rename_chat(conn, chat_id: int, title: str) -> None:
    conn.execute("UPDATE chats SET title = ? WHERE id = ?", (title.strip() or "Untitled", chat_id))
    conn.commit()


def delete_chat(conn, chat_id: int) -> None:
    conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    conn.commit()
