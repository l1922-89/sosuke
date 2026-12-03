"""Home / remote / relocation rules."""
from __future__ import annotations

import re
from functools import lru_cache

# Places that count as each home area (the Austin area includes its suburbs).
AREA_ALIASES: dict[str, list[str]] = {
    "denver": ["denver", "aurora, co", "lakewood, co", "englewood, co", "littleton, co",
               "broomfield", "westminster, co", "centennial, co", "greenwood village"],
    "boulder": ["boulder", "louisville, co", "lafayette, co", "longmont", "superior, co"],
    "austin": ["austin", "round rock", "cedar park", "pflugerville", "georgetown, tx",
               "san marcos, tx", "leander"],
}

RELOCATION_PATTERNS = [
    r"relocation (assistance|support|package|stipend|benefits?|reimbursement|bonus)",
    r"relocation (is )?(provided|offered|available|covered)",
    r"housing (stipend|assistance|allowance|support|provided)",
    r"corporate housing",
    r"(provide|offer)s? (intern )?housing",
    r"travel (and|&) relocation",
    r"(help|assist)(ance)? with relocation",
]
NO_RELOCATION = re.compile(
    r"\b(no|not|unable to|cannot|can't|won't|will not|do not|does not)\s+(provide|offer|cover|sponsor|be\s+)?\s*"
    r"(offered\s+)?relocation|relocation (is )?not (provided|offered|available)", re.I)
_RELOC = re.compile("|".join(RELOCATION_PATTERNS), re.I)
_REMOTE = re.compile(r"\b(remote|anywhere|work from home|distributed)\b", re.I)
_NON_US_REMOTE = re.compile(r"remote\s*[-–(,]\s*(emea|europe|uk|canada|india|apac|latam|germany|ireland|brazil|mexico|australia)", re.I)


def matches_home(location: str, home_areas: list[str]) -> bool:
    loc = location.lower()
    for area in home_areas:
        aliases = AREA_ALIASES.get(area.lower(), [area.lower()])
        if any(a in loc for a in aliases):
            return True
    return False


_US_MARKER = re.compile(r"\b(us|u\.s\.?|usa|united states|anywhere|nationwide)\b", re.I)
_REMOTE_ONLY = re.compile(r"^[\s\-–,;:()/|]*(fully\s+)?(remote|anywhere|work from home|distributed)[\s\-–,;:()/|]*(anywhere)?[\s\-–,;:()/|]*$", re.I)


def is_us_remote(location: str, remote_flag: bool = False) -> bool:
    """True for remote roles open to U.S. candidates.

    Accepts "Remote", "Remote - US", "United States (Remote)", "Anywhere";
    rejects "Remote Poland", "Chile, Remote", "Remote - EMEA".
    """
    if _NON_US_REMOTE.search(location):
        return False
    if not (remote_flag or _REMOTE.search(location)):
        return False
    if not location.strip() or _REMOTE_ONLY.match(location):
        return True
    return bool(_US_MARKER.search(location))


_FOREIGN = re.compile(
    r"\b(canada|toronto|vancouver|montreal|ontario|british columbia|uk|united kingdom|london|dublin|"
    r"ireland|india|bengaluru|bangalore|germany|berlin|munich|netherlands|amsterdam|france|paris|"
    r"spain|barcelona|madrid|poland|warsaw|serbia|belgrade|romania|bucharest|singapore|japan|tokyo|"
    r"australia|sydney|brazil|são paulo|sao paulo|mexico|chile|colombia|argentina|israel|tel aviv|"
    r"switzerland|zurich|emea|apac|latam|latin america|europe|philippines|portugal|lisbon)\b", re.I)


US_STATES = set("""AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT
NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY""".split())
_US_PLACE = re.compile(r"\b(us|usa|u\.s\.|united states|new york|san francisco|seattle|california|"
                       r"washington|texas|colorado|massachusetts|illinois)\b", re.I)


def is_outside_us(text: str) -> bool:
    """True when the text names a non-U.S. place and no U.S. one (mixed lists count as U.S.)."""
    if not _FOREIGN.search(text):
        return False
    if _US_PLACE.search(text):
        return False
    return not any(code in US_STATES for code in re.findall(r"\b([A-Z]{2})\b", text))


@lru_cache(maxsize=20000)  # postings don't change between page refreshes
def relocation_quote(description: str) -> str:
    """Return the sentence offering relocation help, or "" if there is none."""
    if NO_RELOCATION.search(description or ""):
        return ""
    m = _RELOC.search(description or "")
    if not m:
        return ""
    start = max(description.rfind(".", 0, m.start()), description.rfind("\n", 0, m.start())) + 1
    end_candidates = [i for i in (description.find(".", m.end()), description.find("\n", m.end())) if i != -1]
    end = min(end_candidates) + 1 if end_candidates else len(description)
    return description[start:end].strip()[:300]


def classify(location: str, description: str, home_areas: list[str], remote_flag: bool = False,
             title: str = "") -> tuple[str, str]:
    """Return (group, relocation_quote). group is "home", "remote" or "other"."""
    # Some boards put the city only in the title, e.g. "PM Intern - Austin, TX" @ "In-Office".
    if matches_home(location, home_areas) or matches_home(title, home_areas):
        return "home", ""
    if is_us_remote(location, remote_flag):
        return "remote", ""
    return "other", relocation_quote(description)
