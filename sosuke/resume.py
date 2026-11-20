"""Resume upload → plain text → profile facts (skills, graduation year, degree level).

Everything here reads only what the resume says. Nothing is guessed or added;
the user can edit the extracted skills on the Profile tab.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from .skills import find_skills

RESUME_PATH = Path(__file__).resolve().parent.parent / "data" / "resume.txt"


def extract_text(filename: str, data: bytes) -> str:
    """Text from a PDF, Word (.docx) or plain-text resume. Raises ValueError if empty."""
    name = filename.lower()
    if name.endswith(".pdf"):
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    elif name.endswith(".docx"):
        import docx

        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            parts += [c.text for row in table.rows for c in row.cells]
        text = "\n".join(parts)
    else:
        text = data.decode("utf-8", errors="ignore")
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        raise ValueError("No text found. If this is a scanned PDF, upload a text-based PDF or .docx.")
    return text


@dataclass
class ResumeFacts:
    skills: list[str] = field(default_factory=list)
    grad_year: int | None = None
    degree_level: str = "bachelor"  # "bachelor" | "master" | "phd"


_DEGREE_LINE = re.compile(r"(b\.?s\.?|b\.?a\.?|bachelor|m\.?s\.?|master|mba|ph\.?d|university|college|expected|graduat)", re.I)


def parse_facts(text: str) -> ResumeFacts:
    facts = ResumeFacts(skills=find_skills(text))
    # Graduation year: latest year on an education-looking line (2020–2032).
    years = []
    for line in text.splitlines():
        if _DEGREE_LINE.search(line):
            years += [int(y) for y in re.findall(r"\b(20[2-3]\d)\b", line)]
    if years:
        facts.grad_year = max(y for y in years if y <= 2032) if any(y <= 2032 for y in years) else None
    low = text.lower()
    if re.search(r"\bph\.?d\b|doctor of philosophy", low):
        facts.degree_level = "phd"
    elif re.search(r"\bmaster(?:'s)?\s+of\b|\bm\.s\.\s|\bmba\b", low):
        facts.degree_level = "master"
    return facts


def save_text(text: str, path: Path = RESUME_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def load_text(path: Path = RESUME_PATH) -> str:
    return path.read_text() if path.exists() else ""
