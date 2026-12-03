"""Decide which postings the user sees."""
from __future__ import annotations

import re
from functools import lru_cache

from .location import classify, is_outside_us
from .models import Job
from .profile import Preferences

_INTERN = re.compile(r"\bintern(s|ship)?\b|\bco-?op\b|\bstudent trainee\b", re.I)  # federal: "Student Trainee"
_OTHER_SEASON = re.compile(r"\b(fall|autumn|spring|winter)\b|\bpart[- ]time\b|\bco-?op\b", re.I)
_YEAR = re.compile(r"\b(20\d\d)\b")


@lru_cache(maxsize=4096)
def _word_rx(word: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z]){re.escape(word.lower())}(?![a-z])")


def _has_word(text: str, word: str) -> bool:
    return _word_rx(word).search(text.lower()) is not None


def is_internship(job: Job) -> bool:
    return bool(_INTERN.search(job.title))


def matches_season(job: Job, season: str = "Summer 2027") -> bool:
    """Keep summer internships for the target year; drop other seasons/years.

    Postings that don't name a season or year are kept (most don't say).
    """
    target_year = re.search(r"20\d\d", season)
    if job.terms and job.terms.upper() != "N/A":  # the source states the term(s)
        return season.lower() in job.terms.lower()
    title = job.title
    if _OTHER_SEASON.search(title) and not re.search(r"\bsummer\b", title, re.I):
        return False
    years = set(_YEAR.findall(title))
    if target_year and years and target_year.group() not in years:
        return False
    return True


def matches_field(job: Job, prefs: Preferences) -> bool:
    return any(_has_word(job.title, kw) for kw in prefs.title_keywords())


def excluded_reason(job: Job, prefs: Preferences) -> str:
    """Return the excluded keyword found in the title or company name, or ""."""
    text = f"{job.title} {job.company}"
    for kw in prefs.exclude_keywords:
        if _has_word(text, kw):
            return kw
    return ""


def excluded_company(job: Job, prefs: Preferences) -> str:
    """The skip-list entry the company name matches, or ""."""
    name = job.company.lower()
    return next((c for c in prefs.exclude_companies if c.lower() and _has_word(name, c)), "")


def _link_key(job: Job) -> str:
    """What identifies the application, whichever source linked to it.

    Greenhouse job numbers (…/jobs/123 or ?gh_jid=123) win; otherwise the link
    without its ?query, trailing slash or Lever's /apply.
    """
    url = job.apply_url.lower()
    m = re.search(r"[?&]gh_jid=(\d+)", url) or re.search(r"greenhouse\.io/[^?#]*/jobs/(\d+)", url)
    if m:
        return "gh:" + m.group(1)
    return url.split("?")[0].split("#")[0].rstrip("/").removesuffix("/apply")


def merge_duplicates(jobs: list[Job]) -> list[Job]:
    """One card per real job when two sources list it (same company and application link).

    Keeps the listing with the fuller description, and fills in anything it lacks
    (the term, the relocation quote) from the other.
    """
    kept: dict[tuple, Job] = {}
    order: list[tuple] = []
    for j in jobs:
        key = (j.company.strip().lower(), _link_key(j)) if j.apply_url else (j.id,)
        if key not in kept:
            kept[key] = j
            order.append(key)
            continue
        a, b = kept[key], j
        best, other = (a, b) if len((a.description or "").strip()) >= len((b.description or "").strip()) else (b, a)
        best.terms = best.terms or other.terms
        best.relocation_quote = best.relocation_quote or other.relocation_quote
        if best.location_group != "home" and other.location_group == "home":
            best.location_group, best.location = other.location_group, other.location
        kept[key] = best
    return [kept[k] for k in order]


def apply_filters(jobs: list[Job], prefs: Preferences, ai_relocation: dict[str, str] | None = None) -> list[Job]:
    """Run every rule and return the jobs to show, with location info filled in.

    `ai_relocation` holds relocation sentences the local model found (job id → quote) where the
    keyword check found none.
    """
    kept: list[Job] = []
    for job in jobs:
        if not is_internship(job) or not matches_season(job, prefs.season):
            continue
        if not matches_field(job, prefs) or excluded_reason(job, prefs) or excluded_company(job, prefs):
            continue
        group, quote = classify(job.location, job.description, prefs.home_areas, job.remote, job.title)
        if group == "other" and not quote and ai_relocation:
            quote = ai_relocation.get(job.id, "")
        job.location_group, job.relocation_quote = group, quote
        if group == "other" and is_outside_us(f"{job.location} {job.title}"):
            continue  # U.S. internships only
        if group == "remote" and not prefs.include_remote:
            continue
        if group == "other" and prefs.relocation_only_elsewhere and not quote:
            if not prefs.include_relocation_not_mentioned:
                continue
        kept.append(job)
    return merge_duplicates(kept)
