"""One meeting, chased for two weeks on a fake clock: recap, a reply with "2-3 days", reminders, then slipping."""
import datetime as dt
import json

from followthrough import config, db, engine, llm, mailer, pipeline


def at(monkeypatch, y, m, d, h=11):
    now = dt.datetime(y, m, d, h, 0, tzinfo=config.TZ)
    monkeypatch.setattr(config, "now", lambda: now)
    monkeypatch.setattr(config, "today", lambda: now.date())
    return now


def extraction(*_a, **_k):
    return llm.Extraction(
        title="Growth review", summary=["Q3 cohorts look weak in tier 2."], decisions=["Pause the tier 2 ads."],
        attendees=[llm.Person(name="Akshay Kulkarni", email="akshay@yourcompany.com")],
        fixes=[llm.Fix(heard="Akshey", right="Akshay Kulkarni")],
        items=[llm.Item(owner_name="Akshay Kulkarni", owner_email="akshay@yourcompany.com", task="Share the Q3 cohort numbers",
                        due="", due_text="", evidence="AK: main numbers bhej dunga", same_as_open_item=0),
               llm.Item(owner_name="Priya", owner_email="", task="Close the vendor invoice", due="2026-12-15",
                        due_text="kal tak", evidence="Priya: kal tak close kar dungi", same_as_open_item=0)])


def test_full_chase(monkeypatch):
    monkeypatch.setattr(llm, "extract", extraction)
    at(monkeypatch, 2026, 12, 14, 10)  # Monday
    mid = pipeline.new_meeting("Growth review", "2026-12-14", ["Akshay"], transcript="(transcript)")
    pipeline.process(mid)
    items = {i["owner_name"]: i for i in db.q("select * from items")}
    assert items["Priya Sharma"]["owner_email"] == "priya@yourcompany.com"  # alias resolved from the brain
    recap = db.one("select * from mails where kind = 'recap'")
    assert "akshay@yourcompany.com" in recap["to_addr"] and "priya@yourcompany.com" in recap["to_addr"]
    assert recap["status"] == "pending"  # a recap always waits for you, even in auto mode

    assert engine.approve(recap["id"])
    assert list((config.DATA / "outbox").glob("*recap.eml"))
    ak, pr = items["Akshay Kulkarni"]["id"], items["Priya Sharma"]["id"]
    assert db.one("select next_check from items where id = ?", (ak,))["next_check"] == "2026-12-17"  # 3 working days
    assert db.one("select next_check from items where id = ?", (pr,))["next_check"] == "2026-12-15"  # her date

    engine.tick(at(monkeypatch, 2026, 12, 15))  # Tue: Priya's day
    nudge = db.one("select * from mails where kind = 'nudge'")
    assert nudge["to_addr"] == "priya@yourcompany.com" and nudge["status"] == "sent"

    engine.simulate_reply(pr, "Vendor is slow, will come back in 2-3 days")
    monkeypatch.setattr(llm, "read_reply", lambda *a, **k: llm.ReplyReading(updates=[llm.ItemUpdate(
        item_id=pr, status="in_progress", eta="", eta_text="2-3 days", blocker="", new_owner_email="", note="vendor slow")], question_for_me=""))
    out = engine.tick(at(monkeypatch, 2026, 12, 15, 12))
    assert out["replies"] == 1
    p = db.one("select * from items where id = ?", (pr,))
    assert (p["status"], p["eta"], p["next_check"], p["nudges"]) == ("in_progress", "2026-12-18", "2026-12-18", 0)

    for day in (17, 21, 23, 25):  # Akshay never answers: Thu, Mon, Wed, then he is slipping on Fri
        engine.tick(at(monkeypatch, 2026, 12, day))
    a = db.one("select * from items where id = ?", (ak,))
    assert a["nudges"] == 3
    assert len(db.q("select * from mails where kind = 'nudge' and to_addr = 'akshay@yourcompany.com'")) == 3
    digest = db.q("select * from mails where kind = 'digest' order by id desc")[0]
    assert "Slipping" in digest["body"] and "Share the Q3 cohort numbers" in digest["body"]
    assert json.loads(db.get("questions", "[]")) == []


def test_reply_cleaning():
    body = "Done, link below\nhttps://docs.x/y\n\nOn Tue, 15 Dec 2026 at 10:02, Asha <asha@x.com> wrote:\n> Where is this?"
    assert mailer.clean_reply(body) == "Done, link below\nhttps://docs.x/y"
