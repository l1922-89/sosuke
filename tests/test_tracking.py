import pytest

from sosuke import db, maccalendar
from sosuke import macreminders as mac
from sosuke.models import Job


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.save_jobs(c, [Job("lever", "PM Intern", "Acme", "Denver, CO", "https://jobs.lever.co/acme/1"),
                     Job("simplify", "Data Analyst Intern", "Tiny", "Remote", "https://tiny.co/apply")])
    return c


def ids(conn):
    return {j.company: j.id for j in db.load_jobs(conn)}


def test_status_lifecycle(conn):
    a = ids(conn)["Acme"]
    db.set_status(conn, a, "Saved", remind_on="2026-12-01")
    assert db.statuses(conn)[a]["status"] == "Saved"
    db.set_status(conn, a, "Interview", interview_on="2026-12-05", interview_time="14:30")
    s = db.statuses(conn)[a]
    assert (s["status"], s["remind_on"], s["interview_time"]) == ("Interview", "2026-12-01", "14:30")
    db.set_status(conn, a, None)
    assert a not in db.statuses(conn)
    with pytest.raises(ValueError):
        db.set_status(conn, a, "Bogus")


def test_documents(conn):
    a = ids(conn)["Acme"]
    d = db.save_document(conn, "resume", "Acme — PM Intern", "text", a)
    db.save_document(conn, "letter", "Acme letter", "dear", a)
    assert [x["kind"] for x in db.documents(conn, job_id=a)] == ["letter", "resume"]
    db.delete_document(conn, d)
    assert len(db.documents(conn, "resume")) == 0
    with pytest.raises(ValueError):
        db.save_document(conn, "resume", " ", "x")


def test_reminder_items(conn):
    a, t = ids(conn)["Acme"], ids(conn)["Tiny"]
    db.set_status(conn, a, "Saved", remind_on="2026-12-01")
    db.set_status(conn, t, "Interview", interview_on="2026-12-03", interview_time="09:30")
    items = mac.desired_items(conn, {"apply", "fu", "st"}, today="2026-11-20")
    assert items[f"apply:{a}"]["name"] == "Apply: Acme — PM Intern"
    assert items[f"apply:{a}"]["body"].endswith("/1/apply")
    assert items[f"st:{t}"]["due"] == "2026-12-03T09:30:00"
    assert mac.desired_items(conn, {"apply"}, today="2026-11-20").keys() == {f"apply:{a}"}
    # past interviews don't become reminders
    assert f"st:{t}" not in mac.desired_items(conn, {"st"}, today="2026-12-10")


def test_calendar_event():
    ics = maccalendar.event("iv-1", "Interview: Acme", "2026-12-03", "09:30", description="https://x")
    assert "DTSTART:20261203T093000" in ics and "SUMMARY:Interview: Acme" in ics and "UID:iv-1@sosuke" in ics


def test_opened_queue(conn):
    a, t = ids(conn)["Acme"], ids(conn)["Tiny"]
    db.mark_opened(conn, a)
    db.mark_opened(conn, t)
    db.mark_opened(conn, a)  # clicking twice doesn't duplicate
    assert sorted(db.opened(conn)) == sorted([a, t])
    db.clear_opened(conn, a)
    assert db.opened(conn) == [t]
