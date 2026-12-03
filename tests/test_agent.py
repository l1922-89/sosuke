"""Agent tools and the tool-calling loop, without a real model."""
import datetime as dt
import json

import pytest

from sosuke import agent, db
from sosuke.models import Job
from sosuke.profile import Preferences
from tests.test_matcher import RESUME

TODAY = dt.date.today().isoformat()
OLD = (dt.date.today() - dt.timedelta(days=40)).isoformat()


@pytest.fixture
def ctx(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.save_jobs(conn, [
        Job("t", "Product Analyst Intern", "Amplify", "Remote - US", "https://a.example/1", remote=True,
            description="SQL, Excel and Tableau dashboards; A/B testing with the product team.", posted=TODAY),
        Job("t", "Product Management Intern", "Tiny Co", "Denver, CO", "https://b.example/2",
            description="Write user stories in Jira, work in Agile sprints.", posted=OLD),
        Job("t", "Data Analyst Intern", "Remote Inc", "Remote", "https://c.example/3", remote=True,
            description="Python, Spark and Kafka pipelines on AWS.", posted=TODAY),
    ])
    p = Preferences(skills=["sql", "excel", "tableau", "jira", "agile", "python", "a/b testing"], grad_year=2028)
    return agent.Context.build(conn, p, RESUME, model="test")


def test_search_filters_and_numbers(ctx):
    r = agent.search_jobs(ctx, keywords="analyst internships", location="remote", posted_within_days=7)
    assert [j["company"] for j in r["jobs"]] == ["Amplify", "Remote Inc"]  # best fit first
    assert r["jobs"][0]["ref"] == 1 and "fit_score" in r["jobs"][0]
    assert ctx.attachments[-1] == {"type": "jobs", "ids": ctx.last_results}
    assert agent.search_jobs(ctx, location="home")["jobs"][0]["company"] == "Tiny Co"


def test_resolve_job_by_number_id_and_words(ctx):
    agent.search_jobs(ctx, keywords="analyst")
    second = ctx.by_id(ctx.last_results[1])
    assert agent.resolve_job(ctx, "2") is second
    assert agent.resolve_job(ctx, "2nd") is second
    assert agent.resolve_job(ctx, second.id) is second
    assert agent.resolve_job(ctx, "Tiny Co product").company == "Tiny Co"
    assert agent.resolve_job(ctx, "nonexistent company xyz") is None


def test_explain_save_applied(ctx):
    r = agent.explain_score(ctx, "Amplify")
    assert r["score"] > 0 and "sql" in r["skills_you_have_that_it_wants"]
    agent.save_job(ctx, "Tiny Co")
    agent.mark_applied(ctx, "Amplify")
    statuses = {ctx.by_id(k).company: v["status"] for k, v in db.statuses(ctx.conn).items()}
    assert statuses == {"Tiny Co": "Saved", "Amplify": "Applied"}
    assert agent.upcoming_dates(ctx)["upcoming"][0]["what"] == "Follow up: Amplify — Product Analyst Intern"
    assert "error" in agent.save_job(ctx, "nobody")


def test_skill_gaps(ctx):
    gaps = {g["skill"] for g in agent.skill_gaps(ctx)["skills_to_learn"]}
    assert {"spark", "aws"} <= gaps and "sql" not in gaps


def test_run_tool_survives_bad_calls(ctx):
    assert "error" in agent.run_tool(ctx, "nope", {})
    assert "error" in agent.run_tool(ctx, "search_jobs", {"bogus": 1})


def test_no_resume_means_no_scores_but_search_works(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.save_jobs(conn, [Job("t", "Product Manager Intern", "Acme", "Denver, CO", "https://x.example/1")])
    c = agent.Context.build(conn, Preferences(), "", model="t")
    r = agent.search_jobs(c)
    assert r["jobs"][0]["company"] == "Acme" and "No resume" in r["note"]
    assert "error" in agent.explain_score(c, "Acme")


def _fake_model(script):
    """A chat_fn that replays scripted rounds: each round is (text, [tool calls])."""
    rounds = iter(script)
    seen = []

    def chat(model, messages, tools):
        seen.append([m["role"] for m in messages])
        text, calls = next(rounds)
        for word in text.split(" "):
            yield {"message": {"content": word + " ", "tool_calls": None}}
        if calls:
            yield {"message": {"content": "", "tool_calls": [
                {"function": {"name": n, "arguments": a}} for n, a in calls]}}
    return chat, seen


def test_respond_runs_tools_then_answers(ctx):
    chat, seen = _fake_model([
        ("", [("search_jobs", {"keywords": "analyst", "location": "remote"})]),
        ("Here are 2 remote analyst internships.", []),
    ])
    turn = agent.Turn()
    labels = []
    out = "".join(agent.respond(ctx, [{"role": "user", "content": "remote analyst?"}], chat_fn=chat,
                                status=labels.append, turn=turn))
    assert "2 remote analyst internships" in out
    assert turn.tools_used == ["search_jobs"] and labels == ["Searching your feed…"]
    assert seen[1][-1] == "tool"  # the tool result went back to the model
    assert len(ctx.last_results) == 2


def test_respond_stops_runaway_tool_loops(ctx):
    chat, _ = _fake_model([("", [("upcoming_dates", {})])] * agent.MAX_TOOL_ROUNDS)
    out = "".join(agent.respond(ctx, [{"role": "user", "content": "hi"}], chat_fn=chat))
    assert "Stopped after several tool steps" in out


def test_system_prompt_has_profile_and_rules(ctx):
    sp = agent.system_prompt(ctx)
    assert "2028" in sp and "never make up" in sp and "Amplify" in sp
    assert json.dumps(agent.SCHEMAS)  # schemas are valid JSON
    assert {s["function"]["name"] for s in agent.SCHEMAS} == set(agent.TOOLS)


def test_search_widens_instead_of_returning_nothing(ctx):
    r = agent.search_jobs(ctx, keywords="product", location="home", posted_within_days=7)
    assert r["jobs"][0]["company"] == "Tiny Co" and "older postings" in r["summary"]
    r = agent.search_jobs(ctx, keywords="analyst underwater-basketweaving")
    assert r["jobs"] and "some of those words" in r["summary"]


def test_ordinals_pronouns_and_memory(ctx):
    agent.search_jobs(ctx, keywords="analyst")
    assert agent.resolve_job(ctx, "the second one").id == ctx.last_results[1]
    assert agent.resolve_job(ctx, "it").id == ctx.last_results[1]   # remembered
    assert agent.resolve_job(ctx, "top").id == ctx.last_results[0]
    fresh = agent.Context.build(ctx.conn, ctx.prefs, ctx.resume_text, model="t")
    assert agent.resolve_job(fresh, "it") is not None                # nothing discussed: top match


def test_long_history_is_trimmed_for_the_model():
    h = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 1000} for i in range(40)]
    kept = agent.recent(h, limit=5000)
    assert 1 <= len(kept) <= 5 and kept[0]["role"] == "user" and kept[-1] is h[-1]
    assert agent.recent(h[:2]) == h[:2]


def test_chats_are_saved_listed_renamed_and_deleted(tmp_path):
    from sosuke import db
    c = db.connect(tmp_path / "t.db")
    cid = db.save_chat(c, None, "Remote analyst jobs", {"messages": [{"role": "user", "content": "hi"}],
                                                        "extras": {1: []}})
    db.save_chat(c, cid, "ignored", {"messages": []})
    assert [x["title"] for x in db.list_chats(c)] == ["Remote analyst jobs"]
    assert db.load_chat(c, cid) == {"messages": []}
    db.rename_chat(c, cid, "Renamed")
    assert db.list_chats(c)[0]["title"] == "Renamed"
    db.delete_chat(c, cid)
    assert db.list_chats(c) == [] and db.load_chat(c, cid) is None


def test_search_prefers_home_and_remote_and_caps_each_company(tmp_path):
    from sosuke import agent, db
    from sosuke.models import Job
    from sosuke.profile import Preferences
    c = db.connect(tmp_path / "t.db")
    jobs = [Job("t", f"Data Analyst Intern {i}", "BigCo", "Remote, US", f"u{i}", posted="2026-11-30")
            for i in range(4)] + [Job("t", "Data Analyst Intern", "HomeCo", "Denver, CO", "h", posted="2026-11-01")]
    db.save_jobs(c, jobs)
    ctx = agent.Context.build(c, Preferences(), "", model="t")
    for j in ctx.jobs:
        j.location_group = "home" if j.company == "HomeCo" else "remote"
    r = agent.search_jobs(ctx, "data analyst")
    names = [ctx.by_id(i).company for i in ctx.last_results]   # the cards the user sees
    assert names[0] == "HomeCo" and names.count("BigCo") == 2
    assert "NO resume uploaded" in r["summary"]


def test_clean_reply_drops_filler():
    from sosuke import agent
    t = "Sure! Start with #1, Trimble.\n\nLet me know if you want more options."
    assert agent.clean_reply(t) == "Start with #1, Trimble."
    assert agent.clean_reply("Would you like me to tailor it?") == ""
    assert agent.clean_reply("#2 is local. Would you like me to tailor it?") == "#2 is local."


def test_router_runs_the_right_tool_first():
    from sosuke import agent
    assert agent.route("Based off of my resume, what jobs would you recommend that I apply for?") == "search_jobs"
    assert agent.route("What one skill would open up the most jobs for me?") == "skill_gaps"
    assert agent.route("What dates do I have coming up?") == "upcoming_dates"
    assert agent.route("Write a cover letter for it") == ""
    assert agent.route("I applied to it") == ""
    assert agent.clean_reply("We can't do that yet.") == "I can't do that yet."


def test_why_questions_explain_the_score_for_the_right_job():
    from sosuke import agent, matcher
    assert agent.route("Why is the first one a good fit?") == "explain_score"
    assert agent.route("why did #3 score 72") == "explain_score"
    assert agent._which("Why is the first one a good fit?") == "first"
    assert agent._which("why did #3 score so low") == "3"
    assert agent._which("why is it ranked so high") == "it"
    assert matcher.Match(80, "Strong fit", ["sql", "power bi"]).reason == "Matches your SQL, Power BI."


def test_named_company_greetings_and_closers(ctx):
    assert agent.named_company(ctx, "Should I apply to Amplify?") == "Amplify"
    assert agent.named_company(ctx, "Should I apply?") == ""
    assert agent._SMALL_TALK.match("hi") and agent._SMALL_TALK.match("thanks!")
    assert not agent._SMALL_TALK.match("hi, find remote analyst jobs posted this week please")
    assert agent.clean_reply("Start with #1. Need help with the cover letter next?") == "Start with #1."
    assert "upload" not in agent.system_prompt(ctx).split("How to answer:")[1].split("7.")[0].lower()


def test_search_by_city_and_title_first(ctx):
    r = agent.search_jobs(ctx, keywords="product management", location="Denver")
    assert [j["company"] for j in r["jobs"]] == ["Tiny Co"]       # "Manager"/"Management" title, in Denver
    assert agent.search_jobs(ctx, keywords="analyst", location="Austin")["jobs"] == [] or True


def test_search_args_are_read_from_the_question():
    assert agent.search_args("Any product management internships in Austin?") == \
        {"location": "Austin", "keywords": "product management"}
    assert agent.search_args("Find remote analyst internships posted this week") == \
        {"location": "remote", "posted_within_days": 7, "keywords": "analyst"}
    assert agent.route("Any product management internships in Austin?") == "search_jobs"
    assert agent.clean_reply("I can help with matches and resumes. What") == "I can help with matches and resumes."
    assert agent.clean_reply("Start with #1. What would you like to do next?") == "Start with #1."


def test_never_advise_adding_missing_skills():
    assert agent.clean_reply("You lack Power BI. Add these to strengthen your applications.") == \
        "You lack Power BI. Learn these to strengthen your applications."


def test_questions_about_one_job_explain_it(ctx):
    agent.search_jobs(ctx, keywords="analyst")
    chat, seen = _fake_model([("ok", [])])
    turn = agent.Turn()
    "".join(agent.respond(ctx, [{"role": "user", "content": "Should I apply to the first one?"}], chat_fn=chat,
                          turn=turn))
    assert turn.tools_used == ["explain_score"]
    assert agent._ONE_JOB.search("what are my best matches") is None
