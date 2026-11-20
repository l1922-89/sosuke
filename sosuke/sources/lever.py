"""Lever public postings (no key). https://github.com/lever/postings-api"""
from __future__ import annotations

from datetime import datetime, timezone

from ..models import Job
from ._http import get_json

URL = "https://api.lever.co/v0/postings/{company}"


def parse(company: str, data: list) -> list[Job]:
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        location = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        created = j.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat(timespec="seconds") if created else ""
        desc = j.get("descriptionPlain", "") + "\n\n" + "\n".join(
            f"{l.get('text', '')}\n{l.get('content', '')}" for l in j.get("lists", []))
        jobs.append(Job(
            source="lever",
            title=j.get("text", "").strip(),
            company=company.title(),
            location=location,
            url=j.get("hostedUrl", ""),
            description=desc.strip() + "\n" + (j.get("additionalPlain") or ""),
            posted=posted,
            remote=(j.get("workplaceType") == "remote"),
        ))
    return jobs


def fetch(company: str) -> list[Job]:
    return parse(company, get_json(URL.format(company=company), params={"mode": "json"}))
