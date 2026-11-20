"""Remotive remote jobs (no key). https://remotive.com/api/remote-jobs"""
from __future__ import annotations

from ..models import Job, strip_html
from ._http import get_json

URL = "https://remotive.com/api/remote-jobs"


def parse(data: dict) -> list[Job]:
    jobs = []
    for j in (data or {}).get("jobs", []):
        jobs.append(Job(
            source="remotive",
            title=j.get("title", "").strip(),
            company=j.get("company_name", ""),
            location="Remote - " + (j.get("candidate_required_location") or "Anywhere"),
            url=j.get("url", ""),
            description=strip_html(j.get("description", "")),
            posted=(j.get("publication_date") or "")[:19],
            remote=True,
        ))
    return jobs


def fetch(search: str = "intern") -> list[Job]:
    return parse(get_json(URL, params={"search": search}))
