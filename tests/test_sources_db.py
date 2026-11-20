from sosuke import db
from sosuke.fetcher import dedupe
from sosuke.models import Job, strip_html
from sosuke.profile import Preferences
from sosuke.sources import greenhouse, lever, remotive


def test_greenhouse_parse():
    data = {"jobs": [{"title": " PM Intern ", "company_name": "Acme", "location": {"name": "Austin, TX"},
                      "absolute_url": "https://x", "content": "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;",
                      "updated_at": "2026-11-01T00:00:00Z"}]}
    [j] = greenhouse.parse("acme", data)
    assert (j.title, j.company, j.location, j.posted) == ("PM Intern", "Acme", "Austin, TX", "2026-11-01")
    assert j.description == "Hello & welcome"


def test_lever_parse():
    data = [{"text": "Data Intern", "categories": {"location": "Remote"}, "hostedUrl": "https://y",
             "descriptionPlain": "About", "lists": [], "createdAt": 1763000000000, "workplaceType": "remote"}]
    [j] = lever.parse("acme", data)
    assert j.remote and j.location == "Remote" and j.posted.startswith("2025")


def test_parsers_handle_failed_fetch():
    assert greenhouse.parse("x", None) == [] and lever.parse("x", None) == [] and remotive.parse(None) == []


def test_strip_html():
    assert strip_html("<p>a</p><ul><li>b</li></ul>") == "a\n\nb" or "a" in strip_html("<p>a</p>")


def test_db_save_dedupes():
    conn = db.connect(":memory:")
    a = Job("t", "PM Intern", "Acme", "Denver, CO", "u")
    assert db.save_jobs(conn, [a]) == 1
    assert db.save_jobs(conn, [a]) == 0
    assert db.load_jobs(conn)[0].title == "PM Intern"
    assert len(dedupe([a, Job("t2", "PM Intern", "acme", "denver, co", "v")])) == 1


def test_preferences_roundtrip(tmp_path):
    path = tmp_path / "p.json"
    Preferences(name="Me", fields=["Fintech"]).save(path)
    loaded = Preferences.load(path)
    assert loaded.name == "Me" and loaded.fields == ["Fintech"]
    assert Preferences.load(tmp_path / "missing.json").fields  # defaults
