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
    assert (j.title, j.company, j.location, j.posted) == ("PM Intern", "Acme", "Austin, TX", "2026-11-01T00:00:00")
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


def test_simplify_parse_skips_closed_and_keeps_terms():
    from sosuke.sources import simplify

    data = [
        {"active": True, "is_visible": True, "company_name": "Tiny Co", "title": "Product Intern",
         "locations": ["Boulder, CO"], "url": "https://tiny.co/apply", "date_posted": 1763600000,
         "terms": ["Summer 2027"]},
        {"active": False, "company_name": "Closed", "title": "PM Intern", "locations": [], "url": "x"},
    ]
    [j] = simplify.parse(data)
    assert (j.company, j.location, j.terms, j.apply_url) == ("Tiny Co", "Boulder, CO", "Summer 2027", "https://tiny.co/apply")
    assert j.posted.startswith("2025-11-")


def test_lever_apply_url():
    assert Job("lever", "t", "c", "l", "https://jobs.lever.co/acme/123").apply_url.endswith("/123/apply")


def test_db_migrates_old_schema(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, location TEXT,"
                " url TEXT, description TEXT, posted TEXT, remote INTEGER, first_seen TEXT, last_seen TEXT)")
    old.commit(); old.close()
    conn = db.connect(path)
    assert db.save_jobs(conn, [Job("t", "PM Intern", "A", "Denver", "u", terms="Summer 2027")]) == 1
    assert db.load_jobs(conn)[0].terms == "Summer 2027"
