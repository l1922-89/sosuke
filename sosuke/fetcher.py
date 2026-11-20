"""Pull postings from every configured source, de-duplicate, and save."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import db
from .models import Job
from .profile import Preferences
from .sources import adzuna, greenhouse, lever, remotive, simplify


def fetch_all(prefs: Preferences, secrets: dict | None = None) -> list[Job]:
    secrets = secrets or {}
    tasks = [(greenhouse.fetch, b) for b in prefs.greenhouse_boards]
    tasks += [(lever.fetch, c) for c in prefs.lever_companies]
    tasks.append((remotive.fetch, "intern"))
    tasks.append((lambda _: simplify.fetch(), None))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda t: t[0](t[1]), tasks))
    jobs = [j for batch in results for j in batch]
    app_id, app_key = secrets.get("ADZUNA_APP_ID", ""), secrets.get("ADZUNA_APP_KEY", "")
    if app_id and app_key:
        for area in prefs.home_areas:
            jobs += adzuna.fetch(app_id, app_key, what="intern", where=area)
    return dedupe(jobs)


def dedupe(jobs: list[Job]) -> list[Job]:
    seen: dict[str, Job] = {}
    for j in jobs:
        seen.setdefault(j.id, j)
    return list(seen.values())


def refresh(conn, prefs: Preferences, secrets: dict | None = None) -> tuple[int, int]:
    """Fetch and store. Returns (fetched, new)."""
    jobs = fetch_all(prefs, secrets)
    return len(jobs), db.save_jobs(conn, jobs)
