"""USAJOBS, keyed-source throttling, Mac alerts, launchd agent, skill unlocks. No network, no real alerts."""
import plistlib

from sosuke import alerts, db, fetcher, launchd, matcher
from sosuke.filters import is_internship
from sosuke.models import Job
from sosuke.profile import Preferences
from sosuke.sources import usajobs
from tests.test_matcher import RESUME

USA = {"SearchResult": {"SearchResultItems": [{"MatchedObjectDescriptor": {
    "PositionTitle": "Student Trainee (Program Analyst)", "OrganizationName": "Bureau of Reclamation",
    "PositionLocationDisplay": "Denver, Colorado", "ApplyURI": ["https://www.usajobs.gov/job/1/apply"],
    "PositionURI": "https://www.usajobs.gov/job/1", "PublicationStartDate": "2026-11-20T00:00:00",
    "QualificationSummary": "Coursework in data analysis.",
    "UserArea": {"Details": {"JobSummary": "<p>Help analyze program data.</p>", "MajorDuties": ["Build reports"]}},
}}]}}


def test_usajobs_parse_and_student_trainee_counts_as_internship():
    [j] = usajobs.parse(USA)
    assert (j.company, j.location, j.url, j.posted) == ("Bureau of Reclamation", "Denver, Colorado",
                                                        "https://www.usajobs.gov/job/1/apply", "2026-11-20")
    assert "analyze program data" in j.description and "Build reports" in j.description
    assert is_internship(j)
    assert usajobs.fetch("", "") == [] and usajobs.parse(None) == []


def test_keyed_sources_run_at_most_every_two_hours(tmp_path, monkeypatch):
    conn, calls = db.connect(tmp_path / "t.db"), []
    monkeypatch.setattr(fetcher, "fetch_all", lambda p, s, keyed: calls.append(keyed) or [])
    fetcher.refresh(conn, Preferences())
    fetcher.refresh(conn, Preferences())
    assert calls == [True, False]


def _jobs(conn, *titles):
    db.save_jobs(conn, [Job("t", t, f"Co{i}", "Denver, CO", f"https://x.example/{t}",
                            description="SQL, Excel and Tableau dashboards, A/B testing, Jira user stories, Agile.")
                        for i, t in enumerate(titles)])


def test_alerts_skip_backlog_then_announce_new_strong_matches(tmp_path, monkeypatch):
    conn, shown = db.connect(tmp_path / "t.db"), []
    monkeypatch.setattr(alerts.sys, "platform", "darwin")
    runner = lambda cmd, **kw: shown.append(cmd[-1])
    p = Preferences(skills=["sql", "excel", "tableau", "jira", "agile", "a/b testing"], grad_year=2028)
    _jobs(conn, "Product Analyst Intern")
    assert alerts.check(conn, p, RESUME, runner) == 0 and shown == []       # first run: just start watching
    conn.execute("UPDATE settings SET value = '2000-01-01 00:00:00' WHERE key = 'alerts_since'")
    db.set_setting(conn, "alerts_min", "0")
    assert alerts.check(conn, p, RESUME, runner) == 1
    assert "Co0: Product Analyst Intern" in shown[0]
    assert alerts.check(conn, p, RESUME, runner) == 0                        # never twice
    db.set_setting(conn, "alerts_on", "0")
    conn.execute("UPDATE settings SET value = '2000-01-01 00:00:00' WHERE key = 'alerts_since'")
    assert alerts.check(conn, p, RESUME, runner) == 0


def test_alert_message():
    m = matcher.Match(88, "Strong fit")
    a, b = Job("t", "PM Intern", "Acme", "", "u"), Job("t", "BA Intern", "Beta", "", "v")
    assert alerts.message([(a, m)]) == ("Strong new match", "Acme: PM Intern (88)")
    assert alerts.message([(a, m), (b, m)]) == ("2 strong new matches", "Acme: PM Intern (88), and 1 more")


def test_launchd_agent_on_and_off(tmp_path):
    path, ran = tmp_path / "agent.plist", []
    run = lambda cmd, **kw: ran.append(cmd[:2])
    launchd.turn_on(path, run)
    d = plistlib.loads(path.read_bytes())
    assert d["ProgramArguments"][1:] == ["-m", "sosuke.check"] and d["StartInterval"] == 3600
    assert launchd.is_on(path) and ["launchctl", "load"] in ran
    launchd.turn_off(path, run)
    assert not path.exists() and ["launchctl", "unload"] in ran


def test_skill_unlocks_tries_each_missing_skill():
    p = Preferences(skills=["sql"], grad_year=2028)
    jobs = [Job("t", f"Data Analyst Intern {i}", f"Co{i}", "Denver, CO", f"u{i}",
                description="Requires SQL, Tableau and Excel.") for i in range(3)]
    for j in jobs:
        j.location_group = "home"
    unlocks = matcher.skill_unlocks(jobs, RESUME, p)
    assert {u.skill for u in unlocks} == {"tableau", "excel"}
    assert all(u.jobs_asking == 3 for u in unlocks)
    assert p.skills == ["sql"]  # what-if only
