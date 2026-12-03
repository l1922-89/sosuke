"""Smarter matching with fake models: embeddings, required skills, relocation quotes."""
import json

from sosuke import db, enrich, matcher
from sosuke.models import Job
from sosuke.profile import Preferences
from tests.test_matcher import RESUME

BOILER = " We are a fast-growing team. " * 10

RELOC_TEXT = ("Business Analyst Intern in Chicago. We cover your moving costs to Chicago for the summer. "
              "Work on SQL reporting." + BOILER)


def prefs():
    return Preferences(skills=["sql", "excel", "tableau", "jira", "agile", "python", "a/b testing"], grad_year=2028)


def setup(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.save_jobs(conn, [
        Job("t", "Product Analyst Intern", "Amplify", "Denver, CO", "https://a.example/1",
            description="Must have SQL and Excel. Nice to have: Kubernetes, Rust, Go, Java, Scala." + BOILER),
        Job("t", "Business Analyst Intern", "Windy", "Chicago, IL", "https://b.example/2", description=RELOC_TEXT),
    ])
    return conn


class FakeChat:
    def __init__(self):
        self.calls = 0

    def __call__(self, model=None, messages=(), format=None, options=None, **kw):
        self.calls += 1
        text = messages[0]["content"]
        if "Windy" in text:
            data = {"required_skills": ["SQL"], "relocation_quote": "We cover your moving costs to Chicago for the summer."}
        else:
            data = {"required_skills": ["SQL", "Excel"], "relocation_quote": "Relocation provided!"}  # made up
        return {"message": {"content": json.dumps(data)}}


def fake_embed(texts, kind="document"):
    return [[1.0, 0.0] if "Amplify" in t else [0.0, 1.0] for t in texts]


def test_run_reads_skills_and_verified_relocation(tmp_path):
    conn, chat = setup(tmp_path), FakeChat()
    done = enrich.run(conn, prefs(), chat=chat, embed_fn=fake_embed)
    assert done["read"] == 2 and done["relocation_found"] == 1 and done["embedded"] == 1
    ai = enrich.load(conn)
    amp = next(k for k, a in ai.items() if a.vec)
    assert ai[amp].skills == ["sql", "excel"] and ai[amp].reloc == ""   # invented quote is dropped
    # Nothing changed: a second run reads nothing.
    assert enrich.run(conn, prefs(), chat=chat, embed_fn=fake_embed)["read"] == 0 and chat.calls == 2


def test_ai_relocation_makes_out_of_area_job_visible(tmp_path):
    conn = setup(tmp_path)
    jobs, _ = enrich.jobs_and_scores(conn, prefs(), "")
    assert [j.company for j in jobs] == ["Amplify"]
    enrich.run(conn, prefs(), chat=FakeChat(), embed_fn=fake_embed)
    jobs, _ = enrich.jobs_and_scores(conn, prefs(), "")
    windy = next(j for j in jobs if j.company == "Windy")
    assert "moving costs" in windy.relocation_quote


def test_required_skills_replace_nice_to_haves(tmp_path):
    conn = setup(tmp_path)
    jobs = enrich.candidates(db.load_jobs(conn), prefs())[0]
    before = matcher.score_jobs(jobs, RESUME, prefs())[jobs[0].id]
    assert "kubernetes" in before.missing
    enrich.run(conn, prefs(), chat=FakeChat(), embed_fn=fake_embed)
    after = matcher.score_jobs(jobs, RESUME, prefs(), enrich.Store(enrich.load(conn)))[jobs[0].id]
    assert after.missing == [] and after.score > before.score


def test_embedding_similarity_moves_the_score(tmp_path):
    conn = setup(tmp_path)
    enrich.run(conn, prefs(), chat=FakeChat(), embed_fn=fake_embed)
    jobs = enrich.candidates(db.load_jobs(conn), prefs())[0]
    store = enrich.Store(enrich.load(conn))
    store.resume_vec = [1.0, 0.0]
    close = matcher.score_jobs(jobs, RESUME, prefs(), store)[jobs[0].id].score
    store.resume_vec = [0.0, 1.0]
    matcher._CACHE.clear()  # the cache keys on the resume text, which is the same here
    far = matcher.score_jobs(jobs, RESUME, prefs(), store)[jobs[0].id].score
    assert close > far


def test_skills_not_in_posting_are_dropped(tmp_path):
    conn = setup(tmp_path)
    j = next(j for j in db.load_jobs(conn) if j.company == "Amplify")

    def chat(**kw):
        return {"message": {"content": json.dumps({"required_skills": ["SQL", "Tableau"], "relocation_quote": ""})}}
    assert enrich.read_job(j, chat=chat)[0] == ["sql"]   # Tableau isn't in the posting


def test_quote_check():
    desc = "Great team.\nWe offer   relocation assistance for interns.\n"
    assert enrich.verified_quote("We offer relocation assistance for interns.", desc)
    assert not enrich.verified_quote("We offer housing to all interns.", desc)
    assert not enrich.verified_quote("Great team.", desc)


def test_no_ollama_means_keyword_matching(tmp_path, monkeypatch):
    conn = setup(tmp_path)
    monkeypatch.setattr(enrich, "_installed", lambda: set())
    assert enrich.run(conn, prefs()) == {"embedded": 0, "read": 0, "relocation_found": 0}
    jobs, scores = enrich.jobs_and_scores(conn, prefs(), RESUME)
    assert jobs and scores


def test_background_reading_pauses_while_chatting(tmp_path, monkeypatch):
    import time
    from sosuke import llm
    flag = tmp_path / ".chatting"
    assert not llm.chat_active(flag)
    llm.mark_chatting(flag)
    assert llm.chat_active(flag)
    assert not llm.chat_active(flag, now=time.time() + llm.CHAT_PAUSE_SEC + 1)
    monkeypatch.setattr(llm, "chat_active", lambda *a, **k: True)
    c = db.connect(tmp_path / "t.db")
    assert enrich.run(c, Preferences()).get("paused") is True
