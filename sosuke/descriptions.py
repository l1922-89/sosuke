"""Fill in missing job descriptions by reading the posting page itself.

Some sources (the SimplifyJobs list) give only a title and a link. For jobs that
pass the user's filters, Sōsuke opens that one public page, keeps its text, and
caches it, so each posting is read at most once.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import requests

from .models import Job, strip_html
from .sources._http import HEADERS

MAX_CHARS = 12000


def workday_text(url: str, timeout: float = 15) -> str:
    """Workday pages are built by JavaScript; their public JSON has the description."""
    m = re.match(r"https?://([^/]+)/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/(job/.+?)/?(?:\?.*)?$", url)
    if not m:
        return ""
    host, site, rest = m.groups()
    tenant = host.split(".")[0]
    try:
        r = requests.get(f"https://{host}/wday/cxs/{tenant}/{site}/{rest}", headers=HEADERS, timeout=timeout)
        info = r.json().get("jobPostingInfo", {}) if r.ok else {}
        return strip_html(info.get("jobDescription", ""))[:MAX_CHARS]
    except (requests.RequestException, ValueError):
        return ""


def ashby_text(url: str, timeout: float = 15) -> str:
    """Ashby pages are built by JavaScript; the public job-board API has the text."""
    m = re.match(r"https?://jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{36})", url)
    if not m:
        return ""
    org, job_id = m.groups()
    try:
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}", headers=HEADERS, timeout=timeout)
        for j in (r.json().get("jobs", []) if r.ok else []):
            if j.get("id") == job_id:
                return (j.get("descriptionPlain") or strip_html(j.get("descriptionHtml", "")))[:MAX_CHARS]
    except (requests.RequestException, ValueError):
        pass
    return ""


def text_for(url: str) -> str:
    if "myworkdayjobs.com" in url:
        return workday_text(url)
    if "jobs.ashbyhq.com" in url:
        return ashby_text(url)
    return page_text(url)


def page_text(url: str, timeout: float = 15) -> str:
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return ""
        html = re.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer)[^>]*>.*?</\1>", " ", r.text)
        text = strip_html(html)
        return text[:MAX_CHARS] if len(text) > 200 else ""  # JS-only pages give almost nothing
    except requests.RequestException:
        return ""


def fill(conn, jobs: list[Job], limit: int = 80) -> int:
    """Fetch descriptions for up to `limit` jobs that have none. Returns how many were filled."""
    todo = [j for j in jobs if not j.description][:limit]
    if not todo:
        return 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        texts = list(pool.map(lambda j: text_for(j.url), todo))
    filled = 0
    for job, text in zip(todo, texts):
        # Mark tried pages with a single space so they aren't re-fetched every cycle.
        job.description = text or " "
        conn.execute("UPDATE jobs SET description = ? WHERE id = ?", (job.description, job.id))
        filled += bool(text)
    conn.commit()
    return filled
