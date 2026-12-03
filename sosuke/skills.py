"""Skill vocabulary (from KTProject's skills.json, plus product/program terms) and matching."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).parent / "data" / "skills.json"
# Soft skills are left out of scoring: every posting and resume says "communication".
SCORED_SECTIONS = ("tech_skills", "business_skills", "product_skills", "certifications")
_WORD = r"a-z0-9+#"
# Too ambiguous to count on their own in free text.
_AMBIGUOUS = {"r", "go", "c", "ui", "ux", "api", "lean", "growth", "pricing", "operations", "metrics",
              "cloud", "rest", "less", "spring", "express", "segment", "oracle", "sap", "lambda",
              # generic words that show up in every posting's boilerplate:
              "testing", "research", "writing", "http", "https", "networking", "sales", "marketing",
              "security", "content creation", "computer science", "microsoft office", "data scientist",
              "data science", "data engineering", "software engineering", "dashboards", "metrics",
              "communication", "cv"}


@lru_cache(maxsize=1)
def vocabulary() -> tuple[dict[str, list[str]], dict[str, str]]:
    """(canonical term -> forms to search for, term -> section)."""
    data = json.loads(_PATH.read_text())
    forms: dict[str, list[str]] = {}
    section: dict[str, str] = {}
    for sec in SCORED_SECTIONS:
        for t in data.get(sec, []):
            t = t.lower()
            if t in _AMBIGUOUS:
                continue
            forms.setdefault(t, [t])
            section.setdefault(t, sec)
    for alias, canon in data.get("aliases", {}).items():
        if canon in forms and alias not in _AMBIGUOUS:
            forms[canon].append(alias.lower())
    return forms, section


@lru_cache(maxsize=4096)
def _rx(term: str) -> re.Pattern:
    return re.compile(rf"(?<![{_WORD}]){re.escape(term)}(?![{_WORD}])")


def find_skills(text: str, ignore: str = "") -> list[str]:
    """Canonical skills mentioned in text, in vocabulary order.

    `ignore` is removed first (e.g. the company name, so "Figma" the company isn't "figma" the skill).
    """
    return list(_find_skills(text or "", ignore))


@lru_cache(maxsize=20000)  # the same postings are scanned on every page refresh; remember the answer
def _find_skills(text: str, ignore: str) -> tuple[str, ...]:
    low = (text or "").lower()
    if ignore.strip():
        low = low.replace(ignore.lower(), " ")
    forms, _ = vocabulary()
    return tuple(canon for canon, fs in forms.items() if any(_rx(f).search(low) for f in fs))
