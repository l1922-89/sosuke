"""User preferences: what to search for and where. Stored in data/profile.json."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "profile.json"

# Title keywords for each field of work. A posting matches a field when its
# title contains any of the field's keywords (case-insensitive, whole words).
FIELD_KEYWORDS: dict[str, list[str]] = {
    "Product management": ["product manager", "product management", "product", "apm", "product owner", "product operations"],
    "Data / business analyst": ["data analyst", "business analyst", "analytics", "data", "business intelligence", "bi", "insights", "strategy"],
    "Program / project management": ["program", "project", "operations", "pmo", "coordinator"],
    "Fintech": ["fintech", "payments", "product", "analyst", "strategy", "operations"],
}


@dataclass
class Preferences:
    name: str = ""
    fields: list[str] = field(default_factory=lambda: [
        "Product management", "Data / business analyst", "Program / project management", "Fintech"])
    home_areas: list[str] = field(default_factory=lambda: ["Denver", "Boulder", "Austin"])
    include_remote: bool = True
    relocation_only_elsewhere: bool = True
    include_relocation_not_mentioned: bool = False
    season: str = "Summer 2027"  # only target season
    # Roles to skip: high-sensitivity data work and traditional finance roles.
    exclude_keywords: list[str] = field(default_factory=lambda: [
        "accounting", "accountant", "audit", "investment banking", "trading", "trader",
        "wealth management", "underwriting", "underwriter", "tax", "actuarial",
        "security clearance", "clearance required", "hipaa", "phi", "kyc", "aml",
        "fraud", "collections", "compliance", "patient", "clinical", "medical", "health", "healthcare",
        "defense", "skillbridge", "department of war", "intelligence community",
        # Not the right level:
        "phd", "master's", "masters", "high school", "mba",
    ])
    extra_keywords: list[str] = field(default_factory=list)  # added title keywords
    # Companies to skip entirely (matched anywhere in the company name). Traditional
    # finance firms are out; fintech product companies (Stripe, Q2, Ramp…) stay in.
    exclude_companies: list[str] = field(default_factory=lambda: [
        "pimco", "lpl financial", "wealth advisors", "wealth management", "asset management",
        "capital management", "investments", "securities", "edward jones", "charles schwab", "fidelity",
        "blackrock", "vanguard", "jpmorgan", "j.p. morgan", "goldman sachs", "morgan stanley",
        "wells fargo", "citigroup", "bank of america", "citadel", "jane street", "two sigma",
        "hudson river trading", "optiver", "susquehanna", "de shaw", "d. e. shaw", "point72",
        "millennium", "bridgewater", "nasdaq", "fund advisors",
    ])
    # From the resume (editable on the Profile tab):
    skills: list[str] = field(default_factory=list)
    grad_year: int | None = None
    degree_level: str = "bachelor"
    min_score: int = 0  # hide jobs scoring below this
    greenhouse_boards: list[str] = field(default_factory=lambda: [
        "stripe", "affirm", "brex", "chime", "mercury", "carta", "gusto", "sofi",
        "coinbase", "robinhood", "datadog", "guild", "samsara", "figma", "databricks",
        "pinterest", "roblox", "lyft", "upstart", "cloudflare",
    ])
    lever_companies: list[str] = field(default_factory=lambda: ["palantir", "spotify"])

    def title_keywords(self) -> list[str]:
        words: list[str] = []
        for f in self.fields:
            words += FIELD_KEYWORDS.get(f, [f.lower()])
        words += [w.lower() for w in self.extra_keywords]
        return sorted(set(words))

    # --- persistence -------------------------------------------------------
    def save(self, path: Path = DEFAULT_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "Preferences":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)
