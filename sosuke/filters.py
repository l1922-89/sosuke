"""Decide which postings the user sees."""
from __future__ import annotations

import re

from .location import classify, is_outside_us
from .models import Job
from .profile import Preferences

_INTERN = re.compile(r"\bintern(s|ship)?\b|\bco-?op\b", re.I)
_OTHER_SEASON = re.compile(r"\b(fall|autumn|spring|winter)\b|\bpart[- ]time\b|\bco-?op\b", re.I)
_YEAR = re.compile(r"\b(20\d\d)\b")


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(word.lower())}(?![a-z])", text.lower()) is not None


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


def apply_filters(jobs: list[Job], prefs: Preferences) -> list[Job]:
    """Run every rule and return the jobs to show, with location info filled in."""
    kept: list[Job] = []
    for job in jobs:
        if not is_internship(job) or not matches_season(job, prefs.season):
            continue
        if not matches_field(job, prefs) or excluded_reason(job, prefs):
            continue
        group, quote = classify(job.location, job.description, prefs.home_areas, job.remote, job.title)
        job.location_group, job.relocation_quote = group, quote
        if group == "other" and is_outside_us(f"{job.location} {job.title}"):
            continue  # U.S. internships only
        if group == "remote" and not prefs.include_remote:
            continue
        if group == "other" and prefs.relocation_only_elsewhere and not quote:
            if not prefs.include_relocation_not_mentioned:
                continue
        kept.append(job)
    return kept
