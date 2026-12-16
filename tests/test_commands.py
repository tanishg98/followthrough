"""Spoken or typed commands run through the same code as the buttons, and the calendar's live view picks the right meeting."""
import datetime as dt
import json

from followthrough import commands, config, db, gcal, pipeline
from tests.test_engine import at, extraction


def cmd(**k):
    base = dict(action="nothing", mail_id=0, item_ids=[], date="", date_text="", person="", note="", text="", confirm="ok")
    return commands.Command(**{**base, **k})


def seed(monkeypatch):
    """A fresh database for this test, so the two-week chase test keeps its own numbers."""
    import tempfile, pathlib
    monkeypatch.setattr(config, "DATA", pathlib.Path(tempfile.mkdtemp(prefix="ft-cmd-")))
    monkeypatch.setattr(db, "_con", None)  # restored after the test, so the shared database comes back untouched
    monkeypatch.setattr("followthrough.llm.extract", extraction)
    mid = pipeline.new_meeting("Growth review", "2026-12-15", ["Akshay"], transcript="x", source="notes")
    pipeline.process(mid)
    return mid


def test_commands_change_items_and_mails(monkeypatch):
    at(monkeypatch, 2026, 12, 15)
    seed(monkeypatch)
    ak = db.one("select * from items where owner_email = 'akshay@yourcompany.com'")
    recap = db.one("select * from mails where kind = 'recap' and status = 'pending'")

    monkeypatch.setattr(commands, "parse", lambda t: cmd(action="set_date", item_ids=[ak["id"]], date="2026-12-18", date_text="Friday", confirm="Moved to Friday"))
    r = commands.run("Akshay said Friday")
    assert r["did"] == "Moved to Friday" and db.one("select eta from items where id = ?", (ak["id"],))["eta"] == "2026-12-18"

    monkeypatch.setattr(commands, "parse", lambda t: cmd(action="approve", mail_id=recap["id"], confirm="Sent the recap"))
    r = commands.run("approve the recap")
    assert r["did"] == "Sent the recap" and db.one("select status from mails where id = ?", (recap["id"],))["status"] == "sent"

    monkeypatch.setattr(commands, "parse", lambda t: cmd(action="done", item_ids=[ak["id"]], confirm="Closed #1"))
    commands.run("mark Akshay's item done")
    assert db.one("select status from items where id = ?", (ak["id"],))["status"] == "done"

    monkeypatch.setattr(commands, "parse", lambda t: cmd(action="reassign", item_ids=[ak["id"]], person="Nobody Known", confirm="x"))
    assert "do not know" in commands.run("give it to nobody")["did"]


def test_calendar_live_view(monkeypatch):
    now = at(monkeypatch, 2026, 12, 15, 11)
    seed(monkeypatch)
    ev = lambda i, h0, h1, title: {"id": i, "title": title, "start": now.replace(hour=h0).isoformat(), "end": now.replace(hour=h1).isoformat(), "attendees": ["akshay@yourcompany.com"], "link": ""}
    db.put("calendar", json.dumps([ev("a", 9, 10, "Standup"), ev("b", 10, 12, "Growth review"), ev("c", 15, 16, "Board prep")]))
    live = gcal.live(now)
    assert live["on"]["id"] == "b" and live["next"]["id"] == "c" and [e["id"] for e in live["ended"]] == ["a"]
    assert gcal.match(now.replace(hour=9, minute=30))["id"] == "a"
    gcal.dismiss("a")
    assert gcal.live(now)["ended"] == []
    pipeline.new_meeting("Growth review", "2026-12-15", [], transcript="x", source="notes", calendar_id="b")
    assert gcal.live(now)["on"] is None  # already captured, so no more "Record this meeting"
