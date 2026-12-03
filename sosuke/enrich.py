"""Smarter matching: let the local models read each job once and remember what they found.

For every job that fits your preferences, Sōsuke saves (in the job_ai table):
- an embedding from nomic-embed-text, so similarity is about meaning, not shared words;
- the skills the posting actually *requires*, read by the chat model (boilerplate and
  "nice to have" lists no longer count against you);
- a relocation-help sentence, for out-of-area jobs that hint at moving help in words the
  keyword check misses. The model must quote the posting word for word, or it's ignored.

Everything runs on Ollama on this computer. If Ollama or a model is missing, Sōsuke
quietly falls back to keyword matching, so nothing breaks.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import struct
from dataclasses import dataclass, field

from . import db, llm, matcher
from .filters import apply_filters
from .models import Job
from .profile import Preferences
from .skills import find_skills

log = logging.getLogger("sosuke.enrich")
EMBED_MODEL = "nomic-embed-text"
READ_MODEL = llm.DEFAULT_MODEL
MAX_CHARS = 6000  # long postings: the first part holds the requirements

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_ai (
    job_id TEXT PRIMARY KEY,
    text_hash TEXT,          -- description the results came from; re-read when it changes
    vec BLOB,                -- embedding (float32)
    skills TEXT,             -- JSON list of required skills, or NULL when not read yet
    reloc TEXT,              -- relocation sentence quoted from the posting, '' = none, NULL = not checked
    model TEXT
);
"""
_HINT = re.compile(r"relocat|moving (costs?|expenses|assistance|stipend)|housing|lodging|move to", re.I)


@dataclass
class AI:
    vec: list[float] | None = None
    skills: list[str] | None = None
    reloc: str | None = None


@dataclass
class Store:
    """What the models found, keyed by job id, plus the resume's embedding."""
    jobs: dict[str, AI] = field(default_factory=dict)
    resume_vec: list[float] | None = None

    @property
    def relocations(self) -> dict[str, str]:
        return {k: a.reloc for k, a in self.jobs.items() if a.reloc}


# ---------------------------------------------------------------- storage
def _ensure(conn) -> None:
    conn.executescript(SCHEMA)


def _pack(v: list[float]) -> bytes:
    return struct.pack(f"{len(v)}f", *v)


def _unpack(b: bytes | None) -> list[float] | None:
    return list(struct.unpack(f"{len(b) // 4}f", b)) if b else None


def _hash(text: str) -> str:
    return hashlib.sha1((text or "").encode()).hexdigest()[:16]


def _job_text(j: Job) -> str:
    return f"{j.title} at {j.company}\n{(j.description or '').strip()}"[:MAX_CHARS]


def load(conn) -> dict[str, AI]:
    _ensure(conn)
    out = {}
    for r in conn.execute("SELECT job_id, vec, skills, reloc FROM job_ai"):
        out[r["job_id"]] = AI(_unpack(r["vec"]), json.loads(r["skills"]) if r["skills"] else None, r["reloc"])
    return out


def _save(conn, job_id: str, text_hash: str, **cols) -> None:
    _ensure(conn)
    conn.execute("INSERT INTO job_ai (job_id, text_hash) VALUES (?, ?) ON CONFLICT(job_id) DO UPDATE SET "
                 "text_hash = excluded.text_hash, vec = CASE WHEN job_ai.text_hash = excluded.text_hash "
                 "THEN vec END, skills = CASE WHEN job_ai.text_hash = excluded.text_hash THEN skills END",
                 (job_id, text_hash))
    for k, v in cols.items():
        conn.execute(f"UPDATE job_ai SET {k} = ? WHERE job_id = ?", (v, job_id))


# ---------------------------------------------------------------- models
def _installed() -> set[str]:
    try:
        import ollama

        return {m.model.split(":")[0] for m in ollama.list().models} | {m.model for m in ollama.list().models}
    except Exception:
        return set()


def embed(texts: list[str], kind: str = "document") -> list[list[float]] | None:
    """Embeddings for texts, or None when Ollama or the model isn't there.

    nomic-embed-text wants a task prefix: "search_document:" for jobs, "search_query:" for the resume.
    """
    if not texts:
        return []
    try:
        import ollama

        r = ollama.embed(model=EMBED_MODEL, input=[f"search_{kind}: {t}" for t in texts])
        return [list(v) for v in r.embeddings]
    except Exception as e:  # noqa: BLE001
        log.info("embedding unavailable: %s", e)
        return None


def resume_vector(conn, resume_text: str) -> list[float] | None:
    """The resume's embedding, computed once per resume version."""
    if not resume_text.strip():
        return None
    key = f"resume_vec:{_hash(resume_text)}"
    if cached := db.get_setting(conn, key):
        return json.loads(cached)
    vecs = embed([resume_text[:MAX_CHARS]], kind="query")
    if not vecs:
        return None
    db.set_setting(conn, key, json.dumps(vecs[0]))
    return vecs[0]


READ_PROMPT = """Read this internship posting and answer in JSON.

"required_skills": the tools, methods and skills the posting asks the candidate to have
(required or preferred qualifications), using the posting's own words. Only list skills the
posting names. If it names none, return []. Leave out company products, benefits, and duties.
"relocation_quote": if the posting offers relocation help, housing, or moving costs, copy that
sentence exactly as written. Otherwise "".

Posting:
{text}"""

_FORMAT = {"type": "object", "properties": {"required_skills": {"type": "array", "items": {"type": "string"}},
                                            "relocation_quote": {"type": "string"}},
           "required": ["required_skills", "relocation_quote"]}


def read_job(job: Job, model: str = READ_MODEL, chat=None) -> tuple[list[str], str] | None:
    """(required skills in Sōsuke's vocabulary, verified relocation quote) or None on failure."""
    try:
        if chat is None:
            import ollama

            chat = ollama.chat
        kw = {"think": False} if model.startswith("qwen3") else {}
        r = chat(model=model, format=_FORMAT, options={"temperature": 0, "num_ctx": llm.CONTEXT_TOKENS}, keep_alive=llm.KEEP_ALIVE,
                 messages=[{"role": "user", "content": READ_PROMPT.format(text=_job_text(job))}], **kw)
        content = r.message.content if hasattr(r, "message") else r["message"]["content"]
        data = json.loads(content)
    except Exception as e:  # noqa: BLE001
        log.info("could not read %s: %s", job.id, e)
        return None
    # Map free-text skills onto the skill vocabulary so they compare with your resume's, and keep
    # only skills the posting really mentions (small models sometimes fill in plausible ones).
    in_posting = set(find_skills(f"{job.title}\n{job.description}", ignore=job.company))
    skills = [s for s in find_skills("\n".join(str(x) for x in data.get("required_skills") or []),
                                     ignore=job.company) if s in in_posting]
    return skills, verified_quote(data.get("relocation_quote") or "", job.description)


def verified_quote(quote: str, description: str) -> str:
    """Keep the model's relocation sentence only if the posting really says it."""
    q = re.sub(r"\s+", " ", quote).strip().strip('"“”')
    if len(q) < 12 or not _HINT.search(q):
        return ""
    return q[:300] if q.lower() in re.sub(r"\s+", " ", description or "").lower() else ""


# ---------------------------------------------------------------- background run
def candidates(jobs: list[Job], prefs: Preferences) -> tuple[list[Job], list[Job]]:
    """(jobs you see, out-of-area jobs that might offer relocation help in other words)."""
    shown = apply_filters(jobs, prefs)
    if not prefs.relocation_only_elsewhere or prefs.include_relocation_not_mentioned:
        return shown, []
    wider = apply_filters(jobs, dataclasses.replace(prefs, include_relocation_not_mentioned=True))
    ids = {j.id for j in shown}
    return shown, [j for j in wider if j.id not in ids and j.location_group == "other"]


def run(conn, prefs: Preferences, limit: int = 25, chat=None, embed_fn=None) -> dict:
    """Read up to `limit` new or changed jobs with the chat model; embed everything that's new."""
    _ensure(conn)
    have = _installed() if chat is None else {EMBED_MODEL, READ_MODEL}
    jobs = db.load_jobs(conn)
    shown, maybe = candidates(jobs, prefs)
    rows = {r["job_id"]: r for r in conn.execute("SELECT job_id, text_hash, vec, skills, reloc FROM job_ai")}
    done = {"embedded": 0, "read": 0, "relocation_found": 0}

    def stale(j, col):
        r = rows.get(j.id)
        return r is None or r["text_hash"] != _hash(j.description) or r[col] is None

    if embed_fn is None and llm.chat_active():
        return done | {"paused": True}
    if EMBED_MODEL in have or embed_fn:
        todo = [j for j in shown if stale(j, "vec") and len((j.description or "").strip()) > 50][:200]
        vecs = (embed_fn or embed)([_job_text(j) for j in todo]) if todo else []
        for j, v in zip(todo, vecs or []):
            _save(conn, j.id, _hash(j.description), vec=_pack(v))
            done["embedded"] += 1
        conn.commit()
    if READ_MODEL in have:
        todo = [j for j in shown if stale(j, "skills") and len((j.description or "").strip()) > 200]
        todo += [j for j in maybe if stale(j, "reloc") and _HINT.search(j.description or "")]
        for j in todo[:limit]:
            if chat is None and llm.chat_active():  # the user is chatting: let the model answer them
                done["paused"] = True
                break
            got = read_job(j, chat=chat)
            if got is None:
                continue
            skills, quote = got
            _save(conn, j.id, _hash(j.description), skills=json.dumps(skills), reloc=quote)
            conn.commit()  # release the database between model calls, so the app can save meanwhile
            done["read"] += 1
            done["relocation_found"] += bool(quote)
    conn.commit()
    return done


def progress(conn, prefs: Preferences) -> tuple[int, int]:
    """(jobs read by AI, jobs you see) for the Profile tab."""
    _ensure(conn)
    shown = apply_filters(db.load_jobs(conn), prefs)
    read = {r[0] for r in conn.execute("SELECT job_id FROM job_ai WHERE skills IS NOT NULL OR vec IS NOT NULL")}
    return sum(j.id in read for j in shown), len(shown)


# ---------------------------------------------------------------- what the app calls
def jobs_and_scores(conn, prefs: Preferences, resume_text: str) -> tuple[list[Job], dict]:
    """Jobs to show and their fit scores, using whatever the models have found so far."""
    store = Store(load(conn))
    jobs = apply_filters(db.load_jobs(conn), prefs, store.relocations)
    if resume_text.strip() and any(a.vec for a in store.jobs.values()):
        store.resume_vec = resume_vector(conn, resume_text)
    return jobs, matcher.score_jobs(jobs, resume_text, prefs, store)
