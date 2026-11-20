"""Shared data types."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field


def strip_html(text: str) -> str:
    """Turn an HTML job description into plain text."""
    import html

    text = html.unescape(text or "")
    text = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)  # Greenhouse double-escapes content
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


@dataclass
class Job:
    """One normalized posting, whatever source it came from."""

    source: str
    title: str
    company: str
    location: str
    url: str
    description: str = ""
    posted: str = ""  # ISO date or datetime when known
    remote: bool = False
    terms: str = ""  # e.g. "Summer 2027", when the source says
    first_seen: str = ""  # when Sōsuke first saved it (UTC, from the database)
    # Filled in by the filter step:
    location_group: str = ""  # "home" | "remote" | "other"
    relocation_quote: str = ""
    tags: list[str] = field(default_factory=list)

    @property
    def apply_url(self) -> str:
        """Link that opens the application form, not just the description."""
        if self.source == "lever" and self.url and not self.url.rstrip("/").endswith("/apply"):
            return self.url.rstrip("/") + "/apply"
        return self.url

    @property
    def id(self) -> str:
        """Stable id used for de-duplication across fetches and sources."""
        key = f"{self.company}|{self.title}|{self.location}".lower()
        key = re.sub(r"\s+", " ", key)
        return hashlib.sha1(key.encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        return d
