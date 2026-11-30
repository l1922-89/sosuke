"""USAJOBS: federal internships (Pathways program and others). Free key: https://developer.usajobs.gov/

The API asks for the email you registered with in the User-Agent header; it comes from
USAJOBS_EMAIL in .streamlit/secrets.toml and is only sent to USAJOBS.
"""
from __future__ import annotations

from ..models import Job, strip_html
from ._http import get_json

URL = "https://data.usajobs.gov/api/search"


def parse(data: dict) -> list[Job]:
    jobs = []
    items = (((data or {}).get("SearchResult") or {}).get("SearchResultItems")) or []
    for it in items:
        d = it.get("MatchedObjectDescriptor") or {}
        details = ((d.get("UserArea") or {}).get("Details")) or {}
        apply = d.get("ApplyURI") or []
        location = d.get("PositionLocationDisplay", "")
        summary = "\n".join(x for x in (details.get("JobSummary", ""), details.get("MajorDuties", "")
                                        if isinstance(details.get("MajorDuties"), str)
                                        else "\n".join(details.get("MajorDuties") or []),
                                        d.get("QualificationSummary", "")) if x)
        jobs.append(Job(
            source="usajobs",
            title=(d.get("PositionTitle") or "").strip(),
            company=d.get("OrganizationName") or d.get("DepartmentName") or "U.S. government",
            location=location,
            url=apply[0] if apply else d.get("PositionURI", ""),
            description=strip_html(summary),
            posted=(d.get("PublicationStartDate") or "")[:10],
            remote="remote" in location.lower() or bool(details.get("RemoteIndicator")),
        ))
    return jobs


def fetch(api_key: str, email: str, keyword: str = "intern", results: int = 250) -> list[Job]:
    if not (api_key and email):
        return []
    headers = {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": api_key}
    params = {"Keyword": keyword, "ResultsPerPage": results, "HiringPath": "student", "WhoMayApply": "public"}
    return parse(get_json(URL, params=params, headers=headers))
