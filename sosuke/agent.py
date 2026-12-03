"""The chat agent: a local model that can use Sōsuke's own tools.

The model (through Ollama) decides when to call a tool; Sōsuke runs it on your
real jobs, profile and documents and hands back the result. Facts about jobs
always come from tools, never from the model's memory.

Tools
-----
search_jobs        find internships (keywords, location, recency, fit, sort)
explain_score      why a job got its fit score
save_job           put a job on the Saved tab
mark_applied       move a job to the Applied tab
tailor_resume      rewrite your resume for one job (honesty checks included)
write_cover_letter write a cover letter for one job in your voice
upcoming_dates     dates coming up, follow-ups due, and your application numbers
skill_gaps         the skills missing most often across your best matches
interview_prep     likely questions, your stories, what to brush up on
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from . import db, enrich, llm
from .models import Job
from .profile import Preferences

MAX_TOOL_ROUNDS = 5
CONTEXT_TOKENS = llm.CONTEXT_TOKENS
HISTORY_CHARS = 12000   # older turns are dropped so the prompt fits a small local model
LOCATIONS = {"home": "home", "remote": "remote", "relocation": "other"}


# ---------------------------------------------------------------- context
@dataclass
class Context:
    """Everything the tools can see. Built fresh for each chat turn."""

    conn: object
    prefs: Preferences
    resume_text: str
    jobs: list[Job] = field(default_factory=list)
    scores: dict = field(default_factory=dict)
    last_results: list[str] = field(default_factory=list)  # job ids from the last search, for "the second one"
    model: str = ""
    last_job: str = ""  # the job talked about most recently, for "it"
    attachments: list[dict] = field(default_factory=list)  # job cards / documents to show under the reply

    @classmethod
    def build(cls, conn, prefs: Preferences, resume_text: str, last_results=None, model: str = "",
              last_job: str = "") -> "Context":
        jobs, scores = enrich.jobs_and_scores(conn, prefs, resume_text)
        return cls(conn, prefs, resume_text, jobs, scores, list(last_results or []), model, last_job=last_job)

    def by_id(self, job_id: str) -> Job | None:
        return next((j for j in self.jobs if j.id == job_id), None) or db.get_job(self.conn, job_id)


def _brief(ctx: Context, j: Job, n: int | None = None) -> dict:
    m = ctx.scores.get(j.id)
    out = {"ref": n, "id": j.id, "company": j.company, "title": j.title, "location": j.location,
           "where": {"home": "home area", "remote": "remote", "other": "relocation"}[j.location_group],
           "posted": (j.posted or "")[:10], "apply_url": j.apply_url}
    if m:
        out |= {"fit_score": m.score, "fit": m.band, "why": m.reason}
    if j.relocation_quote:
        out["relocation_help"] = j.relocation_quote
    return {k: v for k, v in out.items() if v not in (None, "")}


ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
            "eighth": 8, "ninth": 9, "tenth": 10, "top": 1, "best": 1, "last": -1}
PRONOUNS = {"it", "that", "that one", "this", "this one", "that job", "this job", "same", "the same one", ""}


def resolve_job(ctx: Context, ref) -> Job | None:
    """Find the job the user means and remember it for "it" next time.

    Accepts an id, a number or ordinal from the last search ("2", "2nd", "the second one", "top"),
    "it"/"that one" (the job last talked about), or company/title words.
    """
    j = _resolve(ctx, "" if ref is None else str(ref).strip())
    if j is not None:
        ctx.last_job = j.id
    return j


def _resolve(ctx: Context, ref: str) -> Job | None:
    low = ref.lower().strip(" .?!")
    if low in PRONOUNS or re.fullmatch(r"(the )?(job|role|one|posting)", low):
        if ctx.last_job:
            return ctx.by_id(ctx.last_job)
        low = "first"  # nothing discussed yet: assume the top result
    if (j := ctx.by_id(ref)) is not None:
        return j
    m = re.search(r"#?\b(\d{1,2})(st|nd|rd|th)?\b", low) if len(low) <= 20 else None
    n = int(m.group(1)) if m else next((v for w, v in ORDINALS.items() if re.search(rf"\b{w}\b", low)), None)
    if n is not None:
        pool = ctx.last_results or [j.id for j in _ranked(ctx)]
        i = n - 1 if n > 0 else len(pool) - 1
        if 0 <= i < len(pool):
            return ctx.by_id(pool[i])
    words = [w for w in re.findall(r"[a-z0-9]+", ref.lower()) if len(w) > 1 and w not in {"the", "at", "job", "role"}]
    if not words:
        return None
    pool = [ctx.by_id(i) for i in ctx.last_results] + ctx.jobs
    best, best_hits = None, 0
    for j in pool:
        if j is None:
            continue
        text = f"{j.company} {j.title} {j.location}".lower()
        hits = sum(w in text for w in words)
        if hits > best_hits:
            best, best_hits = j, hits
    return best if best_hits >= max(1, len(words) // 2) else None


PLACE_BONUS = {"home": 6, "remote": 4, "other": 0}   # the user's own areas and remote come first
PER_COMPANY = 2                                     # at most this many jobs from one company in a list


def _rank_key(ctx: Context, j: Job):
    m = ctx.scores.get(j.id)
    return ((m.score if m else 0) + PLACE_BONUS.get(j.location_group, 0), j.posted or "")


def _diverse(jobs: list[Job], cap: int = PER_COMPANY) -> list[Job]:
    """Keep the order, but no more than `cap` jobs from one company."""
    seen = collections.Counter()
    out = []
    for j in jobs:
        key = j.company.strip().lower()
        if seen[key] < cap:
            seen[key] += 1
            out.append(j)
    return out


def _ranked(ctx: Context) -> list[Job]:
    return sorted(ctx.jobs, key=lambda j: _rank_key(ctx, j), reverse=True)


# ---------------------------------------------------------------- tools
_STOP = {"internship", "internships", "intern", "interns", "job", "jobs", "role", "roles", "position", "positions",
         "a", "an", "the", "for", "in", "me", "find", "show", "any", "some", "with", "and", "or", "remote", "posted",
         "this", "week", "today", "month", "new", "recent", "latest", "best", "top", "my", "matches"}


def _stem(word: str) -> str:
    """Loose stem so "management" finds "Manager" and "analyst" finds "Analytics"."""
    return word[:5] if len(word) > 5 else word


def _matching(ctx: Context, words: list[str], need: int, location: str, days, min_fit,
              titles_only: bool = False) -> list[Job]:
    tracked = db.statuses(ctx.conn)
    place = (location or "any").strip().lower()
    stems = [_stem(w) for w in words]
    out = []
    for j in ctx.jobs:
        if tracked.get(j.id, {}).get("status") == "Hidden":
            continue
        if place in LOCATIONS:
            if j.location_group != LOCATIONS[place]:
                continue
        elif place not in ("", "any") and place.split(",")[0].strip() not in f"{j.location} {j.title}".lower():
            continue  # a city or state, e.g. "Austin"
        text = f"{j.title} {j.company}".lower() if titles_only else \
            f"{j.title} {j.title} {j.company} {j.location} {j.description}".lower()
        if stems and sum(w in text for w in stems) < need:
            continue
        if days:
            try:
                age = (dt.date.today() - dt.date.fromisoformat((j.posted or "")[:10])).days
            except ValueError:
                continue
            if age > int(days):
                continue
        m = ctx.scores.get(j.id)
        if min_fit and m and m.score < int(min_fit):
            continue
        out.append(j)
    return out


def search_jobs(ctx: Context, keywords: str = "", location: str = "any", posted_within_days: int | None = None,
                min_fit_score: int | None = None, sort: str = "match", limit: int = 5) -> dict:
    words = [w for w in re.findall(r"[a-z0-9+#/&.-]+", (keywords or "").lower()) if w not in _STOP]
    # Job titles first ("product management" should mean PM roles, not any posting that says "management").
    out = _matching(ctx, words, len(words), location, posted_within_days, min_fit_score, titles_only=True) or \
        _matching(ctx, words, len(words), location, posted_within_days, min_fit_score)
    relaxed = ""
    # Nothing found: widen step by step and say what changed, rather than answer "none".
    if not out and posted_within_days:
        out = _matching(ctx, words, len(words), location, None, min_fit_score)
        relaxed = f"Nothing was posted in the last {posted_within_days} days, so these are older postings."
    if not out and len(words) > 1:
        out = _matching(ctx, words, 1, location, posted_within_days, min_fit_score) or \
            _matching(ctx, words, 1, location, None, min_fit_score)
        relaxed = f"No job had all of '{' '.join(words)}', so these match some of those words."
    if not out and location != "any":
        out = _matching(ctx, words, 1 if words else 0, "any", None, min_fit_score)
        relaxed = f"No {location} jobs matched, so these are from any location."
    if sort == "newest":
        out.sort(key=lambda j: j.posted or "", reverse=True)
    else:
        out.sort(key=lambda j: _rank_key(ctx, j), reverse=True)
    limit = max(1, min(int(limit or 5), 10))
    picked = _diverse(out)[:limit]
    ctx.last_results = [j.id for j in picked]
    ctx.attachments.append({"type": "jobs", "ids": ctx.last_results})
    if picked:
        ctx.last_job = picked[0].id
    summary = (f"Found {len(out)} matching internships; showing the top {len(picked)}." if picked
               else "No internships in the feed match, even after widening the search.")
    if picked and not ctx.resume_text.strip():
        summary += (" There is NO resume uploaded, so these are NOT matched to the user's resume: they're ranked by "
                    "location preference and how new they are. Say this first, and tell them to upload their resume "
                    "on the Profile tab to get fit scores.")
    groups = collections.Counter(j.location_group for j in picked)
    places = ", ".join(f"{n} {dict(home='in their home areas', remote='remote', other='need relocation')[g]}"
                       for g, n in groups.most_common())
    return {"summary": " ".join(x for x in (summary, relaxed) if x), "total_matching": len(out),
            "where_these_are": places,
            "how_to_reply": "The jobs are shown to the user as numbered cards under your reply, in this order. "
                            "Do NOT list them. Write 1-2 sentences: which to start with (#1 or #2) and why, "
                            "using only facts in this result. Mention ONLY #1 and #2 (you have no details on the others, "
                            "so never describe #3 or later). Name missing skills only from each job's \"why\". "
                            "If you mention locations, use where_these_are "
                            "exactly; don't guess.",
            # Full details for the top 2 only, so the reply picks where to start instead of reading out every card.
            "jobs": [_brief(ctx, j, n) for n, j in enumerate(picked[:2], 1)],
            "more_cards": (f"#3-#{len(picked)} are also shown as cards; the user can ask about any of them by number."
                           if len(picked) > 2 else ""),
            "note": "" if ctx.scores else "No resume uploaded yet, so there are no fit scores."}


def explain_score(ctx: Context, job: str) -> dict:
    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}. Search first, then refer to it by number."}
    m = ctx.scores.get(j.id)
    if m is None:
        return {"job": _brief(ctx, j), "error": "No fit score: upload a resume on the Profile tab first."}
    ctx.attachments.append({"type": "jobs", "ids": [j.id]})
    summary = (f"{j.company}'s {j.title} scored {m.score} ({m.band}). {m.reason}")
    return {"summary": summary, "job": _brief(ctx, j), "score": m.score, "band": m.band,
            "skills_you_have_that_it_wants": m.matched, "skills_it_wants_you_lack": m.missing,
            "requirement_flags": m.flags,
            "how_to_reply": f"Explain THIS score, not the list. Start with: '{j.company} scored {m.score} ({m.band})'. "
                            "Then one sentence on the skills it wants that the user has, one on what's missing or "
                            "any requirement flag (if nothing is missing, skip that sentence entirely), and one tip (e.g. learn the missing skill, or click Tailor). "
                            "Don't repeat your previous answer.",
            "how_scores_work": "60% meaning match (text similarity, skill overlap, role fit), "
                               "25% must-haves (degree level, graduation year), 15% location and freshness"}


def save_job(ctx: Context, job: str) -> dict:
    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}."}
    db.set_status(ctx.conn, j.id, "Saved")
    return {"saved": _brief(ctx, j), "where": "Saved tab"}


def mark_applied(ctx: Context, job: str) -> dict:
    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}."}
    follow = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    db.set_status(ctx.conn, j.id, "Applied", remind_on=follow)
    db.clear_opened(ctx.conn, j.id)
    return {"applied": _brief(ctx, j), "follow_up_on": follow, "where": "Applied tab"}


def _job_text(ctx: Context, j: Job) -> str:
    text = (j.description or "").strip()
    if not text:
        from . import descriptions
        text = descriptions.text_for(j.url)
        if text:
            ctx.conn.execute("UPDATE jobs SET description = ? WHERE id = ?", (text, j.id))
            ctx.conn.commit()
    return text


def tailor_resume(ctx: Context, job: str, request: str = "") -> dict:
    from . import ats, resumetailor as rt

    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}."}
    if not ctx.resume_text.strip():
        return {"error": "No resume uploaded yet (Profile tab)."}
    jd = _job_text(ctx, j)
    if not jd:
        return {"error": "Couldn't read this posting. Use the Resume tab and paste the description."}
    new = rt.tailor_resume(ctx.model, ctx.resume_text, jd, [], request or "")
    before, after = ats.analyze_text(ctx.resume_text, jd), ats.analyze_text(new, jd)
    unbacked = rt.added_claims(new, ctx.resume_text, jd, [])
    ctx.attachments.append({"type": "document", "kind": "resume", "job_id": j.id, "body": new,
                            "name": f"{j.company} — {j.title}"})
    return {"summary": f"Tailored the resume for {j.company}'s {j.title}: keyword match "
                       f"{round(before['overall_score'])} → {round(after['overall_score'])}. It's attached below.",
            "job": _brief(ctx, j), "match_before": round(before["overall_score"]),
            "match_after": round(after["overall_score"]),
            "still_missing": [k["keyword"] for k in after["missing_keywords"]][:8],
            "check_before_using": unbacked,
            "shown_to_user": "The full tailored resume is attached under this reply with download and save buttons."}


def write_cover_letter(ctx: Context, job: str, request: str = "") -> dict:
    from . import coverletter as cl
    from .ui.docs import CL_EXAMPLE

    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}."}
    if not ctx.resume_text.strip():
        return {"error": "No resume uploaded yet (Profile tab)."}
    jd = _job_text(ctx, j)
    if not jd:
        return {"error": "Couldn't read this posting. Use the Cover letter tab and paste the description."}
    template = db.get_setting(ctx.conn, "cl_template", "") or CL_EXAMPLE
    voice = db.get_setting(ctx.conn, "cl_voice", "")
    letter = cl.write_letter_from_template(ctx.model, ctx.resume_text, jd, template, j.company, j.title, "", voice)
    if request.strip():
        letter = cl.revise_letter(ctx.model, letter, request, ctx.resume_text, jd, voice)
    ctx.attachments.append({"type": "document", "kind": "letter", "job_id": j.id, "body": letter,
                            "name": f"{j.company} — {j.title}"})
    return {"summary": f"Wrote a {len(letter.split())}-word cover letter for {j.company}'s {j.title}. "
                       "It's attached below.", "job": _brief(ctx, j), "words": len(letter.split()),
            "mentions_skills_not_on_resume": cl.unbacked_skills(letter, ctx.resume_text, jd),
            "shown_to_user": "The full letter is attached under this reply with download and save buttons."}


def interview_prep(ctx: Context, job: str) -> dict:
    from . import interview

    j = resolve_job(ctx, job)
    if j is None:
        return {"error": f"Couldn't find a job matching {job!r}."}
    m = ctx.scores.get(j.id) or matcher_match(ctx, j)
    missing = m.missing if m else []
    try:
        body = interview.write(j, ctx.resume_text, missing, ctx.model or llm.DEFAULT_MODEL)
    except RuntimeError:
        body = interview.basic(j, ctx.resume_text, missing)
    ctx.attachments.append({"type": "document", "kind": "prep", "job_id": j.id, "body": body,
                            "name": f"{j.company} — {j.title}"})
    return {"summary": f"Wrote an interview prep sheet for {j.company}'s {j.title}: likely questions, which "
                       "resume experience answers each, skills to brush up on, and questions to ask. "
                       "It's attached below.", "job": _brief(ctx, j), "brush_up_on": missing[:5]}


def matcher_match(ctx: Context, j: Job):
    """Score a tracked job that isn't in the feed any more (for example, an older application)."""
    from . import matcher

    return matcher.score_jobs([j], ctx.resume_text, ctx.prefs).get(j.id) if ctx.resume_text.strip() else None


def upcoming_dates(ctx: Context, days: int = 14) -> dict:
    from . import macreminders as mac

    today = dt.date.today()
    items = mac.desired_items(ctx.conn, {"apply", "fu", "st"}, today)
    out = []
    for it in items.values():
        d = dt.date.fromisoformat(it["due"][:10])
        if d <= today + dt.timedelta(days=int(days or 14)):
            out.append({"what": it["name"], "when": it["due"][:16].replace("T", " "), "days_away": (d - today).days})
    out.sort(key=lambda x: x["when"])
    from . import tracking

    counts = collections.Counter(v["status"] for v in db.statuses(ctx.conn).values())
    todo = [n.text for n in tracking.nudges(ctx.conn, today)]
    sm = tracking.summary(ctx.conn, today)
    summary = (f"{len(out)} dates in the next {int(days or 14)} days. " +
               (f"To do now: {' '.join(todo)} " if todo else "Nothing overdue. ") +
               f"Applied to {sm.applied} so far, {sm.interviews} interviews, response rate {sm.response_rate}%.")
    return {"summary": summary, "upcoming": out, "to_do_now": todo, "tracked": dict(counts)}


def skill_gaps(ctx: Context, **_ignored) -> dict:
    top_n = 30  # always look across the best 30; models pass top_n=1 for "one skill"
    if not ctx.scores:  # no resume: still useful, show what the user's jobs ask for most
        from .skills import find_skills
        counts = collections.Counter(s for j in _diverse(_ranked(ctx))[:top_n]
                                     for s in find_skills(f"{j.title} {j.description}"))
        top = counts.most_common(6)
        return {"summary": "No resume is uploaded, so I can't tell which of these the user already has. The skills "
                           "their top jobs ask for most: " + ", ".join(f"'{s}' ({n} jobs)" for s, n in top)
                           + ". Tell them to upload their resume on the Profile tab to see which ones they're missing.",
                "skills_most_asked": [{"skill": s, "jobs_asking": n} for s, n in top]}
    best = sorted(ctx.jobs, key=lambda j: -ctx.scores[j.id].score)[:top_n]
    counts = collections.Counter(s for j in best for s in ctx.scores[j.id].missing)
    top = counts.most_common(8)
    summary = (f"The user does NOT have '{top[0][0]}' on their resume, and {top[0][1]} of their "
               f"{len(best)} best-matching jobs ask for it, so learning '{top[0][0]}' would open up the most jobs. "
               "Next most useful: " + ", ".join(f"'{s}' ({n} jobs)" for s, n in top[1:4]) + "."
               if top else "Your best matches don't list any skills you're missing.")
    return {"summary": summary, "looked_at": len(best),
            "skills_to_learn": [{"skill": s, "jobs_asking": n} for s, n in top]}


TOOLS: dict[str, Callable] = {f.__name__: f for f in (
    search_jobs, explain_score, save_job, mark_applied, tailor_resume, write_cover_letter, upcoming_dates, skill_gaps,
    interview_prep)}

_JOB = {"type": "string", "description": "The job: its number from the last search (e.g. '2'), 'it' for the "
                                         "job just discussed, or company and title words (e.g. 'Amplify product')."}
SCHEMAS = [
    {"type": "function", "function": {
        "name": "search_jobs",
        "description": "Search the user's internship feed (already limited to their fields, Summer 2027, and "
                       "Denver/Boulder/Austin, remote, or relocation). Use for any request to find or list jobs.",
        "parameters": {"type": "object", "properties": {
            "keywords": {"type": "string", "description": "Words that must appear, e.g. 'analyst', 'fintech SQL'."},
            "location": {"type": "string", "description": "any, home, remote, relocation, or a city/state "
                                                          "the user named, e.g. \"Austin\"."},
            "posted_within_days": {"type": "integer", "description": "1 = today, 7 = this week, 30 = this month."},
            "min_fit_score": {"type": "integer"},
            "sort": {"type": "string", "enum": ["match", "newest"]},
            "limit": {"type": "integer", "description": "How many to show, 1-10 (default 5)."}}}}},
    {"type": "function", "function": {
        "name": "explain_score", "description": "Explain a job's fit score: matched skills, missing skills, flags.",
        "parameters": {"type": "object", "properties": {"job": _JOB}, "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "save_job", "description": "Save a job to the user's Saved tab.",
        "parameters": {"type": "object", "properties": {"job": _JOB}, "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "mark_applied", "description": "Mark a job as applied (moves it to the Applied tab). Only when "
                                               "the user says they applied.",
        "parameters": {"type": "object", "properties": {"job": _JOB}, "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "tailor_resume", "description": "Rewrite the user's resume for one job. Takes a minute or two.",
        "parameters": {"type": "object", "properties": {
            "job": _JOB, "request": {"type": "string", "description": "Extra instructions, e.g. 'one page'."}},
            "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "write_cover_letter", "description": "Write a cover letter for one job in the user's voice. "
                                                     "Takes a minute or two.",
        "parameters": {"type": "object", "properties": {
            "job": _JOB, "request": {"type": "string", "description": "e.g. 'under 300 words'."}},
            "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "interview_prep", "description": "Write an interview prep sheet for a job: likely questions, "
                                                 "which resume experience answers each, skills to brush up on.",
        "parameters": {"type": "object", "properties": {"job": _JOB}, "required": ["job"]}}},
    {"type": "function", "function": {
        "name": "upcoming_dates", "description": "Apply-by, follow-up and interview dates coming up, and how "
                                                 "many jobs are saved/applied.",
        "parameters": {"type": "object", "properties": {"days": {"type": "integer"}}}}},
    {"type": "function", "function": {
        "name": "skill_gaps", "description": "Which skills, if the user learned them, would open up the most of "
                                             "their best-matching jobs.",
        "parameters": {"type": "object", "properties": {}}}},
]


def run_tool(ctx: Context, name: str, args: dict) -> dict:
    fn = TOOLS.get(name)
    if fn is None:
        return {"error": f"Unknown tool {name}"}
    try:
        return fn(ctx, **(args or {}))
    except TypeError as e:  # model passed arguments the tool doesn't take
        return {"error": f"Bad arguments for {name}: {e}"}
    except RuntimeError as e:  # Ollama failures inside writing tools
        return {"error": str(e)}


# ---------------------------------------------------------------- prompt
def system_prompt(ctx: Context) -> str:
    p = ctx.prefs
    top = _diverse(_ranked(ctx))[:5]
    top_lines = "\n".join(
        f"- {j.company}: {j.title} ({_brief(ctx, j)['where']}"
        + (f", fit {ctx.scores[j.id].score}" if j.id in ctx.scores else "") + ")" for j in top)
    counts = collections.Counter(v["status"] for v in db.statuses(ctx.conn).values())
    upload = "" if ctx.resume_text.strip() else " the resume upload on the Profile tab;"
    return f"""You are Sōsuke, a direct, practical career coach inside the user's internship app. Today is {dt.date.today():%A, %B %d, %Y}.

The user: {p.name or "a student"}, graduating {p.grad_year or "(unknown year)"}, pursuing a {p.degree_level}'s degree.
Looking for: {p.season} internships in {", ".join(p.fields)}.
Where: {", ".join(p.home_areas)}, U.S. remote, or elsewhere only with relocation help. No traditional finance, nothing handling sensitive data.
Resume: {("uploaded (never tell them to upload it). Skills on it: " + ", ".join(p.skills[:25]) if p.skills else "uploaded (never tell them to upload it)") if ctx.resume_text.strip() else "NOT uploaded yet (no fit scores). If they ask about their resume or fit, say so briefly, then still search and help"}.
Feed right now: {len(ctx.jobs)} internships fit their preferences. Tracked: {dict(counts) or "none yet"}.
Top matches:
{top_lines or "- (none)"}

How to answer:
1. Facts come from tools. Use a tool for anything about jobs, scores, dates or documents, and never make up companies, jobs, links, scores, dates, skills or experience.
   Each new request for jobs (a new field, city, or time) needs a NEW search_jobs call with those keywords and
   that location; never answer it from cards shown earlier.
2. Act, don't ask. "the first one", "#2", "it" → call the tool with that ("1", "2", "it"); Sōsuke knows which job they mean. Only ask a question when you truly can't act.
3. Each tool result has a "summary" (and sometimes "how_to_reply"). Follow them. If something is missing (like the resume), say so in one short sentence, then still help as much as you can.
4. Lead with the answer in the first sentence. No greeting, no "Here are…", "Sure", "Great question", and no closing offer like "Would you like…?" or "Let me know…".
5. Be specific: name the company, the number, the date, the skill. Never say "great opportunity", "strong fit" or "aligns with your skills" without saying WHICH skill or fact.
6. End with one concrete next step when there is one. Only point to things that really exist: the Apply, Save or
   Tailor button on a job card; the follow-up email in the To do list on the Applied tab;{upload} or a question
   they can ask you next. Sōsuke never sends emails or applications itself.
   Write the step as a normal sentence; never paste this list of buttons. Don't repeat a step you already
   gave earlier in this chat.
7. Job cards appear under your reply automatically. Never walk through the jobs one by one: mention at most the
   2 most important by number (#1, #2) and say why, using only the facts the tool gave for THAT job.
8. Format: short paragraphs. Use **bold** for a company or a date that matters. Use a bulleted list only for 3+
   separate items (dates, skills, steps). Keep most answers under 70 words. Say "I", not "we" or "Sōsuke".
9. Never claim the user has a skill or experience their resume doesn't show, and never tell them to add a skill
   to their resume that they don't have (not even "add these"): say to learn it, or build a small project
   with it, and add it once that's done. Only call mark_applied when they
   say they applied.
10. Greetings and small talk ("hi", "thanks"): one short sentence on what you can help with (finding and
   explaining matches, skills to learn, dates, tailoring a resume or cover letter). Don't pitch a job.
11. When they name a company, talk about THAT company's job, never a different one.

Examples of the STYLE to use. [Brackets] are placeholders: never copy these names or facts, always use the
real ones from the tool results.

User: what are my best matches?
(after search_jobs, resume uploaded)
Start with **#1, [Company]**: it's in [city] and asks for [skill] and [skill], both on your resume. #2 is also
close, but it wants [missing skill], which you don't have yet. Click Tailor on #1 to fit your resume to it.

User: what should I apply for?
(no resume; still call search_jobs, then:)
Your resume isn't uploaded yet, so these are ranked by location and how new they are, not by fit. **#1,
[Company]** is in [city] and was posted [n] days ago. Upload your resume on the Profile tab and I'll rank them
by fit.

User: what dates do I have coming up?
(after upcoming_dates)
**Today**: follow up on [Company]'s [role] (you applied [n] days ago). The email is ready to copy on the Applied
tab under To do."""


# ---------------------------------------------------------------- the loop
@dataclass
class Turn:
    """What a chat turn produced, besides the streamed text."""

    tools_used: list[str] = field(default_factory=list)
    error: str = ""


def _ollama_chat(model, messages, tools):
    import ollama

    kwargs = {"think": False} if model.startswith("qwen3") else {}
    # Ollama's default 4k-token window is too small for the instructions, tools and results together.
    return ollama.chat(model=model, messages=messages, tools=tools, stream=True,
                       options={"num_ctx": CONTEXT_TOKENS}, keep_alive=llm.KEEP_ALIVE, **kwargs)


_OPENERS = re.compile(r"^\s*(sure|certainly|of course|absolutely|great question|good question|okay|ok|alright)"
                      r"[!,.:]*\s+", re.I)
_CLOSERS = re.compile(r"(?:^|(?<=[.!?])\s+|\n+)[^.!?\n]*\b(let me know|would you like|feel free to|"
                      r"is there anything else|need help|want me to|shall i|do you want|i hope this helps|"
                      r"happy to help|what would you like|anything else)\b[^\n]*$", re.I)
_DANGLING = re.compile(r"(?:(?<=[.!?])|^)\s+[A-Z][a-z]{0,10}$")  # a reply cut off after one word ("... What")


def clean_reply(text: str) -> str:
    """Remove a filler opener ("Sure!") and closer ("Let me know if…") the model added anyway."""
    text = _OPENERS.sub("", text.strip(), count=1)
    text = re.sub(r"\b[Ww]e (can't|cannot|can|don't|do not|need|will|won't)\b", r"I \1", text)
    text = re.sub(r"\n+\s*Job cards under your reply:[^\n]*", "", text)  # echoed instructions
    for _ in range(2):
        text = _CLOSERS.sub("", text).rstrip()
    text = _DANGLING.sub("", text).rstrip()
    # Never advise listing skills the user doesn't have; say to learn them.
    text = re.sub(r"\bAdd (these|them|this|these skills|this skill)\b(?! to your resume once)", r"Learn \1", text)
    text = re.sub(r"\b[Aa]dd (these|them|this|these skills|this skill) to your resume\b", r"learn \1", text)
    return text[:1].upper() + text[1:] if text else text


def recent(history: list[dict], limit: int = HISTORY_CHARS) -> list[dict]:
    """The newest messages that fit in `limit` characters (always at least the last one).

    The full conversation stays on screen; only what's sent to the model is trimmed.
    """
    out, size = [], 0
    for m in reversed(history):
        size += len(m.get("content") or "")
        if out and size > limit:
            break
        out.append(m)
    out.reverse()
    while len(out) > 1 and out[0]["role"] != "user":  # start on a user turn
        out.pop(0)
    return out


# Questions small models sometimes answer without looking anything up. For these, Sōsuke runs the right
# tool first, so the answer is always built from real data.
ROUTES = [
    (re.compile(r"\b(recommend|best match|top match|matches|what (jobs|internships) should|should i apply|"
                r"apply (to|for)\b(?! it)|good fit for me)", re.I), "search_jobs"),
    (re.compile(r"\b(why|explain|how come)\b.*\b(fit|score|match|good|rank)|\bwhy (is|did|does)\b.*\b(#?\d|first|"
                r"second|third|top|it|that)\b", re.I), "explain_score"),
    (re.compile(r"\bskills?\b.*\b(learn|open|unlock|missing|gap|need|improve)|"
                r"\b(learn|open|unlock)\b.*\bskills?\b", re.I), "skill_gaps"),
    (re.compile(r"\b(dates?|deadlines?|coming up|upcoming|follow[ -]?ups?|this week'?s? (to ?do|tasks))\b", re.I),
     "upcoming_dates"),
]


def _which(text: str) -> str:
    """The job a question points at: "#2", "the second one", a company name, or "it"."""
    low = text.lower()
    m = re.search(r"#\s?(\d{1,2})\b|\b(\d{1,2})(st|nd|rd|th)\b", low)
    if m:
        return m.group(1) or m.group(2)
    word = next((w for w in ORDINALS if re.search(rf"\b{w}\b", low)), None)
    return word or "it"


_SMALL_TALK = re.compile(r"^\W*(hi|hello|hey|yo|thanks|thank you|thx|ok(ay)?|cool|good (morning|afternoon|evening))"
                         r"\b[\w\s!.,']{0,20}$", re.I)


_ONE_JOB = re.compile(r"#\s?\d|\b(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|top)\s+(one|job|match|role)\b|"
                     r"\b(apply|fit|good)\b.*\b(it|this one|that one|this job|that job)\b", re.I)


def named_company(ctx: Context, text: str) -> str:
    """A company from the feed that the message names ("Should I apply to Centene?"), or ""."""
    low = (text or "").lower()
    seen = [ctx.by_id(i) for i in ctx.last_results] + _ranked(ctx)
    for j in seen:
        name = (j.company or "").lower().strip()
        if len(name) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", low):
            return j.company
    return ""


_JOB_ASK = re.compile(r"\b(find|show|search|any|list|look(ing)? for|are there|got)\b.*\b(internships?|jobs?|roles?|"
                      r"positions?|openings?)\b|\b(internships?|jobs?|roles?)\b.*\b(in|near|remote|posted)\b", re.I)
_FILLER = _STOP | {"are", "there", "is", "what", "which", "can", "you", "i", "get", "look", "looking", "list",
                   "search", "got", "near", "openings", "opening", "please", "of", "to", "on", "at", "past", "last",
                   "days", "day", "summer", "2027", "us", "u.s.", "usa", "relocation", "relocate", "home", "area"}


def search_args(text: str) -> dict:
    """search_jobs arguments read straight from a question like "Any PM internships in Austin this week?"."""
    low = text.lower()
    args: dict = {}
    city = re.search(r"\b(?:in|near|around)\s+([A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z.]+)?(?:,\s*[A-Z]{2})?)", text)
    if re.search(r"\bremote\b", low):
        args["location"] = "remote"
    elif re.search(r"\brelocat", low):
        args["location"] = "relocation"
    elif re.search(r"\b(near me|home area|close to home|my area)\b", low):
        args["location"] = "home"
    elif city:
        args["location"] = city.group(1)
    if re.search(r"\btoday\b|\b24 hours\b", low):
        args["posted_within_days"] = 1
    elif re.search(r"\b(this|past|last) week\b|\b7 days\b", low):
        args["posted_within_days"] = 7
    elif re.search(r"\b(this|past|last) month\b|\b30 days\b", low):
        args["posted_within_days"] = 30
    place = {w.lower().strip(",.") for w in (city.group(1).split() if city else [])}
    words = [w for w in re.findall(r"[a-z0-9+#/&.-]+", low)
             if w not in _FILLER and w not in place and not w.isdigit()]
    if words:
        args["keywords"] = " ".join(words)
    return args


def route(text: str) -> str:
    """The tool to run before the model answers, or "" to let the model decide."""
    tool = next((tool for pat, tool in ROUTES if pat.search(text or "")), "")
    return tool or ("search_jobs" if _JOB_ASK.search(text or "") else "")


def respond(ctx: Context, history: list[dict], chat_fn=_ollama_chat, status: Callable[[str], None] | None = None,
            turn: Turn | None = None) -> Iterator[str]:
    """Yield the reply text as it streams, running any tools the model asks for in between.

    `history` is the visible conversation: [{"role": "user"|"assistant", "content": str}, ...].
    """
    turn = turn if turn is not None else Turn()
    messages = [{"role": "system", "content": system_prompt(ctx)}, *recent(history)]
    asked = history[-1]["content"] if history and history[-1]["role"] == "user" else ""
    pre = "" if _SMALL_TALK.match(asked) else route(asked)
    company = named_company(ctx, asked) if pre in ("search_jobs", "explain_score", "") and asked else ""
    if company and re.search(r"\b(apply|fit|worth|about|think|good|score|match|should)\b", asked, re.I) \
            and not re.search(r"\b(find|search|list|show|more|other|similar|like|write|cover|tailor|prep)\b",
                              asked, re.I):
        pre = "explain_score"
    # "Should I apply to the first one / #2 / it?" is about one job, not a new search.
    if pre == "search_jobs" and _ONE_JOB.search(asked):
        pre = "explain_score"
    if pre:
        turn.tools_used.append(pre)
        if status:
            status(TOOL_LABELS.get(pre, pre))
        args = {"job": company or _which(asked)} if pre == "explain_score" else \
            search_args(asked) if pre == "search_jobs" and not ROUTES[0][0].search(asked) else {}
        result = run_tool(ctx, pre, args)
        messages.append({"role": "assistant", "content": "",
                         "tool_calls": [{"function": {"name": pre, "arguments": args}}]})
        messages.append({"role": "tool", "tool_name": pre, "content": json.dumps(result, default=str)[:6000]})
    for _ in range(MAX_TOOL_ROUNDS):
        calls, text = [], ""
        for chunk in chat_fn(ctx.model, messages, SCHEMAS):
            msg = chunk.message if hasattr(chunk, "message") else chunk["message"]
            piece = (msg.content if hasattr(msg, "content") else msg.get("content")) or ""
            if piece:
                text += piece
                yield piece
            tc = msg.tool_calls if hasattr(msg, "tool_calls") else msg.get("tool_calls")
            calls += list(tc or [])
        if not calls:
            return
        messages.append({"role": "assistant", "content": text, "tool_calls": calls})
        for c in calls:
            fn = c.function if hasattr(c, "function") else c["function"]
            name = fn.name if hasattr(fn, "name") else fn["name"]
            args = fn.arguments if hasattr(fn, "arguments") else fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            turn.tools_used.append(name)
            if status:
                status(TOOL_LABELS.get(name, name))
            result = run_tool(ctx, name, args)
            messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result, default=str)[:6000]})
        if text:
            yield "\n\n"
    yield "\n\n(Stopped after several tool steps. Try asking more specifically.)"


TOOL_LABELS = {
    "search_jobs": "Searching your feed…", "explain_score": "Looking at the score…", "save_job": "Saving the job…",
    "mark_applied": "Moving it to Applied…", "tailor_resume": "Tailoring your resume (a minute or two)…",
    "write_cover_letter": "Writing the cover letter (a minute or two)…", "upcoming_dates": "Checking your dates…",
    "skill_gaps": "Comparing your skills with your best matches…",
    "interview_prep": "Writing your interview prep (a minute or two)…",
}
