"""Adzuna (free key in .streamlit/secrets.toml). https://developer.adzuna.com/"""
from __future__ import annotations

from ..models import Job
from ._http import get_json

URL = "https://api.adzuna.com/v1/api/jobs/us/search/1"


def parse(data: dict) -> list[Job]:
    jobs = []
    for j in (data or {}).get("results", []):
        location = (j.get("location") or {}).get("display_name", "")
        jobs.append(Job(
            source="adzuna",
            title=j.get("title", "").strip(),
            company=(j.get("company") or {}).get("display_name", ""),
            location=location,
            url=j.get("redirect_url", ""),
            description=j.get("description", ""),  # Adzuna only returns a snippet
            posted=(j.get("created") or "")[:10],
            remote="remote" in (location + j.get("title", "")).lower(),
        ))
    return jobs


def fetch(app_id: str, app_key: str, what: str = "intern", where: str = "", per_page: int = 50) -> list[Job]:
    if not (app_id and app_key):
        return []
    params = {"app_id": app_id, "app_key": app_key, "what": what, "results_per_page": per_page,
              "content-type": "application/json"}
    if where:
        params["where"] = where
    return parse(get_json(URL, params=params))
