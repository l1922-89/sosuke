"""Interview prep for one job, written by the local model from your resume and the posting.

The prep sheet has: questions they'll likely ask, which real experience on your resume
answers each one, skills to brush up on, and questions to ask them. It never adds
experience you don't have; when nothing on the resume fits, it says so.
If Ollama isn't running, a plain sheet is built without AI.
"""
from __future__ import annotations

import re

from . import llm
from .models import Job

PROMPT = """You are helping a college student prepare for an internship interview.

Write an interview prep sheet in Markdown with exactly these sections:

## Questions they'll likely ask
Six questions: three about this specific role and its work, three behavioral ("Tell me about a time…").

## Your stories
For each behavioral question, name the experience from the RESUME that answers it and
give a one-line STAR outline (situation, task, action, result) using only facts in the resume.
If nothing on the resume fits, write "No direct example on your resume: use a class project or job
you can describe honestly." Never invent experience, numbers, percentages, tools, employers, or
results. Don't upgrade what the resume says (if it says "built", don't write "led"). If the resume
gives no result, end the STAR line with "Result: (add the real outcome)".

## Brush up on
These skills from the posting aren't on the resume: {missing}. For each, one sentence on what to
review and how to talk about it honestly (for example, "I haven't used it yet, but I've used X, which is similar").

## Questions to ask them
Three thoughtful questions about this team and role.

JOB: {title} at {company}
POSTING:
{description}

RESUME:
{resume}
"""


def build_prompt(job: Job, resume_text: str, missing: list[str]) -> str:
    return PROMPT.format(title=job.title, company=job.company, missing=", ".join(missing[:5]) or "none",
                         description=(job.description or "(no description)")[:5000], resume=resume_text[:5000])


def write(job: Job, resume_text: str, missing: list[str], model: str = llm.DEFAULT_MODEL, chat=None) -> str:
    """The prep sheet as Markdown. Raises RuntimeError if the model can't be reached."""
    try:
        if chat is None:
            import ollama

            chat = ollama.chat
        kw = {"think": False} if model.startswith("qwen3") else {}
        r = chat(model=model, options={"temperature": 0.4, "num_ctx": llm.CONTEXT_TOKENS}, keep_alive=llm.KEEP_ALIVE,
                 messages=[{"role": "user", "content": build_prompt(job, resume_text, missing)}], **kw)
        text = r.message.content if hasattr(r, "message") else r["message"]["content"]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("Couldn't reach Ollama. Is the Ollama app open?") from e
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```\w*\n|\n?```$", "", text).strip()  # some models wrap the sheet in a code fence
    text = drop_invented_numbers(text, resume_text)
    if "##" not in text:
        raise RuntimeError("The model's answer didn't look like a prep sheet. Try again.")
    return f"# Interview prep: {job.company} — {job.title}\n\n{text}"


_NUM = re.compile(r"\d[\d,.]*")
CHECK = ("> Check every story before you use it: keep only what really happened, and fill in your real "
         "results. The AI sometimes adds details that sound right but aren't on your resume.")


def _numbers(text: str) -> set[str]:
    return {n.strip(".,").replace(",", "") for n in _NUM.findall(text)} - {""}


def drop_invented_numbers(text: str, resume_text: str) -> str:
    """In "Your stories", replace sentences whose numbers aren't on the resume (e.g. a made-up "by 20%").

    Questions and tips elsewhere in the sheet may mention numbers freely.
    """
    have, out, in_stories = _numbers(resume_text), [], False
    for line in text.splitlines():
        if line.startswith("## "):
            in_stories = line.lower().startswith("## your stories")
            if in_stories:
                out += [line, CHECK]
                continue
        elif in_stories and not line.lstrip().startswith("#"):  # sub-headings name the question
            body = re.sub(r"^\s*(\d+\.|[-*])\s+", "", line)  # list markers like "1." aren't claims
            prefix = line[: len(line) - len(body)]
            kept = [sent if not (_numbers(sent) - have) else "Result: (add the real outcome)."
                    for sent in re.split(r"(?<=[.!?])\s+", body)]
            line = prefix + " ".join(dict.fromkeys(kept))
        out.append(line)
    return "\n".join(out)


def basic(job: Job, resume_text: str, missing: list[str]) -> str:
    """A prep sheet without AI: standard questions, your resume lines, and the skills to review."""
    lines = [l.strip(" -•\t") for l in resume_text.splitlines() if len(l.split()) >= 6][:6]
    out = [f"# Interview prep: {job.company} — {job.title}", "",
           "## Questions they'll likely ask",
           f"- Why do you want this {job.title} internship at {job.company}?",
           "- Walk me through a project on your resume.",
           "- Tell me about a time you worked with a difficult teammate.",
           "- Tell me about a time you solved a problem with data.",
           "- Tell me about a time you had to learn something quickly.",
           "- What would you hope to learn this summer?", "",
           "## Your stories (from your resume)"]
    out += [f"- {l}" for l in lines] or ["- Upload your resume on the Profile tab to see your experience here."]
    out += ["", "## Brush up on"]
    out += [f"- {s}" for s in missing[:5]] or ["- Nothing obvious: the posting's skills are on your resume."]
    out += ["", "## Questions to ask them",
            "- What would a successful summer look like for this intern?",
            "- What's a project a past intern worked on?",
            "- How does the team decide what to work on next?"]
    return "\n".join(out)
