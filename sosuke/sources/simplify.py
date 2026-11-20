"""SimplifyJobs' community-maintained Summer 2027 internship list (no key).

https://github.com/SimplifyJobs/Summer2027-Internships — updated many times a day,
covers thousands of companies (startups and small firms, not just big boards), and
every entry links straight to the company's own application page.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..models import Job
from ._http import get_json

URL = "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"


def _iso(ts) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError, OSError):
        return ""


def parse(data: list) -> list[Job]:
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not j.get("active") or not j.get("is_visible", True):
            continue
        locations = j.get("locations") or []
        location = "; ".join(locations)
        jobs.append(Job(
            source="simplify",
            title=(j.get("title") or "").strip(),
            company=(j.get("company_name") or "").strip(),
            location=location,
            url=j.get("url", ""),
            posted=_iso(j.get("date_posted")),
            remote=any("remote" in l.lower() for l in locations),
            terms=", ".join(j.get("terms") or []),
        ))
    return jobs


def fetch() -> list[Job]:
    return parse(get_json(URL, timeout=40))
