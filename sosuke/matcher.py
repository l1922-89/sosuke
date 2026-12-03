"""Score a job 0–100 against the user's resume and preferences, with a short reason.

Weights follow the README: ~60% meaning match (text similarity + skills),
~25% must-have check, ~15% preferences.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .models import Job
from .profile import Preferences
from .skills import find_skills

# Meaning match (60%) = text similarity + skill overlap + how well the role itself fits.
W_SIMILARITY, W_SKILLS, W_ROLE = 0.20, 0.25, 0.15
W_MUST, W_PREFS = 0.25, 0.15
SIM_FULL = 0.12  # TF-IDF cosine at or above this counts as a full similarity match
# nomic-embed-text cosines between a resume and internship postings fall in a narrow band (≈0.58–0.70).
EMB_LOW, EMB_FULL = 0.58, 0.68
EMB_SHARE = 0.7  # with embeddings, similarity = 70% meaning + 30% shared words
SKILL_CAP = 6  # a posting listing 20 tools shouldn't need all 20; 6 hits = full skill match

# Role words for each field of work; titles with these are the user's target roles.
ROLE_WORDS = {
    "Product management": ["product manag", "associate product", "apm", "product owner", "product operations",
                           "product strategy", "product intern", "product analyst"],
    "Data / business analyst": ["analyst", "analytics", "business intelligence", "insights", "data science"],
    "Program / project management": ["program manag", "project manag", "program coordinator", "operations",
                                     "pmo", "strategy"],
    "Fintech": ["product", "analyst", "strategy", "operations", "payments"],
}
OFF_ROLE = ["software engineer", "engineering intern", "embedded", "hardware", "mechanical", "electrical",
            "design intern", "designer", "machine learning", "test engineer", "data engineer", "ai engineer"]


@dataclass
class Match:
    score: int
    band: str
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        parts = []
        if self.matched:
            parts.append("Matches your " + ", ".join(map(nice, self.matched[:5])))
        if self.missing:
            parts.append("Missing " + ", ".join(map(nice, self.missing[:3])))
        parts += self.flags
        return ". ".join(parts) + "." if parts else "Few details in the posting to compare against."


_NICE = {"sql": "SQL", "python": "Python", "excel": "Excel", "power bi": "Power BI", "tableau": "Tableau",
         "javascript": "JavaScript", "typescript": "TypeScript", "jira": "Jira", "a/b testing": "A/B testing",
         "r": "R", "aws": "AWS", "gcp": "GCP", "azure": "Azure", "java": "Java", "c++": "C++", "html": "HTML",
         "css": "CSS", "react": "React", "figma": "Figma", "agile": "Agile", "scrum": "Scrum", "git": "Git",
         "looker": "Looker", "salesforce": "Salesforce", "powerpoint": "PowerPoint", "sas": "SAS", "spss": "SPSS",
         "api": "API", "apis": "APIs", "etl": "ETL", "ml": "ML", "ai": "AI", "nlp": "NLP", "crm": "CRM",
         "google analytics": "Google Analytics", "snowflake": "Snowflake", "dbt": "dbt", "kpi": "KPI", "kpis": "KPIs",
         "microsoft word": "Microsoft Word", "outlook": "Outlook", "matlab": "MATLAB", "numpy": "NumPy",
         "pandas": "pandas", "tensorflow": "TensorFlow", "pytorch": "PyTorch", "docker": "Docker",
         "kubernetes": "Kubernetes", "linux": "Linux", "microsoft office": "Microsoft Office",
         "google sheets": "Google Sheets", "spark": "Spark", "kafka": "Kafka", "hubspot": "HubSpot"}


def nice(skill: str) -> str:
    """A skill written the way people write it ("power bi" -> "Power BI")."""
    return _NICE.get(skill.lower(), skill)


def band(score: int) -> str:
    return "Strong fit" if score >= 80 else "Good fit" if score >= 65 else "Fair fit" if score >= 50 else "Stretch"


def must_have_flags(text: str, prefs: Preferences) -> list[str]:
    """Hard requirements in the posting the user doesn't meet."""
    low = text.lower()
    flags = []
    if prefs.degree_level == "bachelor":
        if re.search(r"(phd|ph\.d\.?|doctoral)\s+(student|candidate|program)s?\b|pursuing an? (phd|ph\.d)", low):
            flags.append("Asks for PhD students")
        elif re.search(r"(master'?s|graduate)\s+(student|candidate|degree program)s?\s+(only|required)|"
                       r"pursuing an? master'?s", low):
            flags.append("Asks for master's students")
    if prefs.grad_year:
        for m in re.finditer(r"graduat\w*[^.\n]{0,60}", low):
            years = {int(y) for y in re.findall(r"\b(20[2-3]\d)\b", m.group())}
            if years and prefs.grad_year not in years:
                if not (len(years) == 2 and min(years) <= prefs.grad_year <= max(years)):
                    flags.append(f"Wants {'/'.join(map(str, sorted(years)))} graduates")
                break
    return flags


def role_fit(title: str, prefs: Preferences) -> float:
    t = title.lower()
    if any(w in t for f in prefs.fields for w in ROLE_WORDS.get(f, [])) and not any(w in t for w in OFF_ROLE):
        return 1.0
    return 0.25 if any(w in t for w in OFF_ROLE) else 0.6


def preference_score(job: Job) -> float:
    place = {"home": 1.0, "remote": 0.85}.get(job.location_group, 0.7 if job.relocation_quote else 0.5)
    fresh = 1.0
    if job.posted:
        try:
            days = (dt.date.today() - dt.date.fromisoformat(job.posted[:10])).days
            fresh = 1.0 if days <= 3 else 0.8 if days <= 14 else 0.6
        except ValueError:
            pass
    return 0.75 * place + 0.25 * fresh


_CACHE: dict[str, dict[str, Match]] = {}


def _signature(jobs: list[Job], resume_text: str, prefs: Preferences, ai=None) -> str:
    import hashlib
    import json

    h = hashlib.sha1()
    h.update(resume_text.encode())
    h.update(json.dumps([prefs.skills, prefs.fields, prefs.grad_year, prefs.degree_level], default=str).encode())
    h.update(dt.date.today().isoformat().encode())  # freshness is part of the score
    h.update(str(bool(ai and ai.resume_vec)).encode())
    known = ai.jobs if ai else {}
    for j in jobs:
        a = known.get(j.id)
        h.update(f"{j.id}|{len(j.description or '')}|{j.location_group}|{bool(j.relocation_quote)}|"
                 f"{bool(a and a.vec)}|{a.skills if a else None}".encode())
    return h.hexdigest()


def score_jobs(jobs: list[Job], resume_text: str, prefs: Preferences, ai=None) -> dict[str, Match]:
    """Score every job. Returns {job.id: Match}. Empty if there's no resume yet.

    `ai` (an enrich.Store) adds what the local models found: embeddings for meaning-based
    similarity and the skills each posting really requires. Without it, keywords only.

    Results are cached: the feed redraws every minute, but scores only change when
    the jobs, your resume or your profile do.
    """
    if not resume_text.strip() or not jobs:
        return {}
    sig = _signature(jobs, resume_text, prefs, ai)
    if sig not in _CACHE:
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[sig] = _score(jobs, resume_text, prefs, ai)
    return _CACHE[sig]


def _cos(a: list[float], b: list[float]) -> float:
    import math

    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def embedding_part(cos: float) -> float:
    return max(0.0, min(1.0, (cos - EMB_LOW) / (EMB_FULL - EMB_LOW)))


def _score(jobs: list[Job], resume_text: str, prefs: Preferences, ai=None) -> dict[str, Match]:
    docs = [f"{j.title} {j.title} {j.title}\n{j.description}" for j in jobs]
    vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english", max_features=20000)
    matrix = vec.fit_transform([resume_text, *docs])
    sims = cosine_similarity(matrix[0:1], matrix[1:])[0]
    mine = {s.lower() for s in prefs.skills} or set(find_skills(resume_text))

    out = {}
    for job, sim in zip(jobs, sims):
        text = f"{job.title}\n{job.description}"
        a = ai.jobs.get(job.id) if ai else None
        # Skills the model says the posting requires; otherwise every skill word in it.
        wanted = a.skills if a and a.skills else find_skills(text, ignore=job.company)
        matched = [s for s in wanted if s in mine]
        missing = [s for s in wanted if s not in mine]
        flags = must_have_flags(text, prefs)
        sim_part = min(1.0, sim / SIM_FULL)
        if a and a.vec and ai.resume_vec:
            sim_part = EMB_SHARE * embedding_part(_cos(ai.resume_vec, a.vec)) + (1 - EMB_SHARE) * sim_part
        role = W_ROLE * role_fit(job.title, prefs)
        if wanted:
            skill_part = min(1.0, len(matched) / min(len(wanted), SKILL_CAP))
            meaning = W_SIMILARITY * sim_part + W_SKILLS * skill_part + role
        else:  # posting lists no recognizable skills: lean on similarity alone
            meaning = (W_SIMILARITY + W_SKILLS) * sim_part + role
        must = 0.2 if flags else 1.0
        total = meaning + W_MUST * must + W_PREFS * preference_score(job)
        s = round(100 * total)
        out[job.id] = Match(s, band(s), matched, missing, flags)
    return out


@dataclass
class Unlock:
    skill: str
    jobs_asking: int      # of the jobs you see, how many list it and you don't have it
    better: int           # how many would move up a band (e.g. Fair → Good) if you had it
    examples: list[str] = field(default_factory=list)


def skill_unlocks(jobs: list[Job], resume_text: str, prefs: Preferences, ai=None, top: int = 6) -> list[Unlock]:
    """Which missing skills would raise the most fit scores, tried one at a time.

    Each candidate skill is added to your skills and every job is rescored; a skill
    "unlocks" a job when its band goes up. Never touches your saved resume or profile.
    """
    import collections
    import dataclasses

    base = score_jobs(jobs, resume_text, prefs, ai)
    if not base:
        return []
    order = ["Stretch", "Fair fit", "Good fit", "Strong fit"]
    counts = collections.Counter(s for m in base.values() for s in m.missing)
    mine = list(prefs.skills) or find_skills(resume_text)
    out = []
    for skill, n in counts.most_common(12):
        trial = _score(jobs, resume_text, dataclasses.replace(prefs, skills=[*mine, skill]), ai)
        up = [j for j in jobs if order.index(trial[j.id].band) > order.index(base[j.id].band)]
        out.append(Unlock(skill, n, len(up), [f"{j.company} — {j.title}" for j in up[:3]]))
    out.sort(key=lambda u: (-u.better, -u.jobs_asking))
    return out[:top]
