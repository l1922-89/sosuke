"""Applied dashboard, follow-up nudges, interview prep. No real model."""
import datetime as dt

import pytest

from sosuke import agent, db, interview, tracking
from sosuke.models import Job
from sosuke.profile import Preferences
from tests.test_matcher import RESUME

TODAY = dt.date(2026, 12, 1)
IDS = {}


def ago(n):
    return (TODAY - dt.timedelta(days=n)).isoformat()


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    jobs = [Job("t", f"{t} Intern", co, "Denver, CO", f"https://x.example/{co}", description="SQL and Tableau.")
            for co, t in [("Acme", "Product"), ("Beta", "Data Analyst"), ("Gamma", "Business Analyst"),
                          ("Delta", "Program"), ("Echo", "Product"), ("Fox", "Analyst")]]
    db.save_jobs(c, jobs)
    ids = {j.company: j.id for j in jobs}
    db.set_status(c, ids["Acme"], "Applied", applied_on=ago(10))                      # follow-up due
    db.set_status(c, ids["Beta"], "Applied", applied_on=ago(2))                       # too soon
    db.set_status(c, ids["Gamma"], "Interview", applied_on=ago(12), interview_on=ago(-1))
    db.set_status(c, ids["Delta"], "Rejected", applied_on=ago(20))
    db.set_status(c, ids["Echo"], "Saved", remind_on=ago(-2))                          # apply by in 2 days
    db.set_status(c, ids["Fox"], "Applied", applied_on=ago(40))                       # gone quiet
    IDS.update(ids)
    return c


def test_summary_counts_and_rates(conn):
    s = tracking.summary(conn, TODAY)
    assert (s.applied, s.waiting, s.interviews, s.rejected, s.offers) == (5, 3, 1, 1, 0)
    assert s.response_rate == 40 and s.interview_rate == 20 and s.this_week == 1
    assert sum(n for _, n in s.by_week) == 5  # 8 weeks reach back past 40 days


def test_nudges_most_urgent_first(conn):
    n = tracking.nudges(conn, TODAY)
    assert [x.kind for x in n] == ["interview", "apply_soon", "follow_up", "stale"]
    assert "tomorrow" in n[0].text and "Gamma" in n[0].text
    assert "10 days ago" in n[2].text and "Acme" in n[2].text


def test_follow_up_date_wins_over_default(conn):
    db.set_status(conn, IDS["Acme"], "Applied", remind_on=ago(-3))   # "I followed up": next check later
    assert "follow_up" not in {x.kind for x in tracking.nudges(conn, TODAY)}


def test_applied_on_is_set_once(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.save_jobs(c, [Job("t", "PM Intern", "Acme", "Denver, CO", "u")])
    jid = db.load_jobs(c)[0].id
    db.set_status(c, jid, "Saved")
    assert db.statuses(c)[jid]["applied_on"] is None
    db.set_status(c, jid, "Applied")
    first = db.statuses(c)[jid]["applied_on"]
    db.set_status(c, jid, "Interview")
    assert first and db.statuses(c)[jid]["applied_on"] == first


def test_follow_up_email_names_the_job():
    e = tracking.follow_up_email(Job("t", "PM Intern", "Acme", "", "u"), "Jane Doe")
    assert "PM Intern" in e and "Acme" in e and e.endswith("Jane Doe")


def test_prep_with_fake_model_and_without_ollama():
    j = Job("t", "Data Analyst Intern", "Acme", "Denver, CO", "u", description="SQL, Tableau, Power BI.")
    seen = {}

    def chat(model, messages, options, **kw):
        seen["prompt"] = messages[0]["content"]
        return {"message": {"content": "<think>x</think>## Questions they'll likely ask\n- Why Acme?"}}
    out = interview.write(j, RESUME, ["power bi"], chat=chat)
    assert out.startswith("# Interview prep: Acme") and "<think>" not in out
    assert "power bi" in seen["prompt"] and "Never invent" in seen["prompt"]
    with pytest.raises(RuntimeError):
        interview.write(j, RESUME, [], chat=lambda **kw: (_ for _ in ()).throw(ConnectionError()))
    basic = interview.basic(j, RESUME, ["power bi"])
    assert "- power bi" in basic and "Tiny Co" in basic   # resume lines, nothing invented


def test_agent_prep_tool_attaches_a_document(conn, monkeypatch):
    monkeypatch.setattr(interview, "write", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("off")))
    ctx = agent.Context.build(conn, Preferences(skills=["sql"], grad_year=2028), RESUME, model="t")
    r = agent.interview_prep(ctx, "Gamma")
    assert "prep sheet" in r["summary"] and ctx.attachments[-1]["kind"] == "prep"
    dates = agent.upcoming_dates(ctx)
    assert dates["to_do_now"] and "response rate" in dates["summary"]


def test_made_up_numbers_are_removed_from_stories():
    sheet = ("## Your stories\n**STAR:** I built Tableau dashboards. I cut processing time by 20%.\n"
             "## Brush up on\n- Learn 3 SQL joins.")
    out = interview.drop_invented_numbers(sheet, RESUME)
    assert "20%" not in out and "I built Tableau dashboards." in out and "add the real outcome" in out
    assert "Learn 3 SQL joins." in out                      # other sections untouched
    assert "2028" in interview.drop_invented_numbers("## Your stories\nGraduating 2028.", RESUME)
    fenced = "```markdown\n## Questions they'll likely ask\n- Why?\n```"
    assert "```" not in interview.write(Job("t", "X", "Y", "", "u"), RESUME, [],
                                         chat=lambda **k: {"message": {"content": fenced}})


def test_story_headings_kept_and_check_note_added():
    out = interview.drop_invented_numbers('## Your stories\n### For question 1\nI built dashboards.', RESUME)
    assert "### For question 1" in out and interview.CHECK in out
