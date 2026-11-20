"""Mac Reminders sync: what to send and how differences are resolved."""
import pandas as pd

from sosuke import db
from sosuke import macreminders as mac

W = {"name": "Thank-you note", "due": "2026-11-19T09:00:00", "body": ""}


def _link(rid="r1", title="Thank-you note", due="2026-11-19T09:00:00", state="open"):
    return {"reminder_id": rid, "title": title, "due": due, "state": state}


def test_new_item_is_created():
    p = mac.plan_sync({"task:1": W}, {}, {})
    assert p["create"] == [{"key": "task:1", **W}]


def test_ticked_off_on_mac_is_done_here():
    p = mac.plan_sync({"task:1": W}, {"task:1": _link()}, {"r1": True})
    assert p["done_here"] == ["task:1"] and not p["update"]


def test_done_here_ticks_off_on_mac():
    p = mac.plan_sync({}, {"task:1": _link()}, {"r1": False})
    assert p["update"] == [{"id": "r1", "completed": True}]
    assert p["link_state"]["task:1"] == "closed"


def test_snoozed_here_updates_and_reopens():
    later = {**W, "due": "2026-11-22T09:00:00"}
    p = mac.plan_sync({"fu:3": later}, {"fu:3": _link(due=W["due"])}, {"r1": True})
    assert p["update"][0]["due"] == later["due"] and p["update"][0]["completed"] is False
    assert not p["done_here"]


def test_deleted_on_mac_is_left_alone_unless_date_changes():
    p = mac.plan_sync({"task:1": W}, {"task:1": _link()}, {})
    assert not p["create"] and p["link_state"]["task:1"] == "gone"
    later = {**W, "due": "2026-11-25T09:00:00"}
    p = mac.plan_sync({"task:1": later}, {"task:1": _link()}, {})
    assert p["create"][0]["key"] == "task:1"



