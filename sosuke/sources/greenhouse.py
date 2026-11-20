"""Greenhouse public job boards (no key). https://developers.greenhouse.io/job-board.html"""
from __future__ import annotations

from ..models import Job, strip_html
from ._http import get_json

URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"


def parse(board: str, data: dict) -> list[Job]:
    jobs = []
    for j in (data or {}).get("jobs", []):
        location = (j.get("location") or {}).get("name", "")
        jobs.append(Job(
            source="greenhouse",
            title=j.get("title", "").strip(),
            company=j.get("company_name") or board.title(),
            location=location,
            url=j.get("absolute_url", ""),
            description=strip_html(j.get("content", "")),
            posted=(j.get("updated_at") or "")[:10],
            remote="remote" in location.lower(),
        ))
    return jobs


def fetch(board: str) -> list[Job]:
    return parse(board, get_json(URL.format(board=board), params={"content": "true"}))
