"""Voice and typed commands. "Approve the recap", "mark 3 done", "Akshay said Friday", "what is Priya late on".

Speech comes in from the mic button, Sarvam turns it into text, Claude turns the text into one of a fixed set of
actions on the data that is on screen, and the action runs through the same code the buttons use. Anything that
is not a command is answered as a question. Nothing here can send a mail that was not already waiting for your OK.
"""
import json
import os
import tempfile
from typing import Literal

from pydantic import BaseModel

from . import brain, config, dates, db, engine, llm, pipeline


class Command(BaseModel):
    action: Literal["approve", "skip", "done", "drop", "set_date", "reassign", "blocked", "check_replies",
                    "add_notes", "ask", "nothing"]
    mail_id: int
    item_ids: list[int]
    date: str
    date_text: str
    person: str
    note: str
    text: str
    confirm: str


def transcribe(audio_path):
    """Short clip to text with Sarvam's live endpoint (seconds, not a batch job)."""
    from sarvamai import SarvamAI

    key = os.environ.get("SARVAM_API_KEY")
    if not key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env, so the mic cannot hear you. Type the command instead.")
    cfg = config.CFG["stt"]
    from . import stt
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = stt.to_mp3(audio_path, tmp)
        client = SarvamAI(api_subscription_key=key)
        terms = brain.keyterms()
        with open(mp3, "rb") as f:
            try:
                r = client.speech_to_text.transcribe(file=f, model=cfg["model"], mode=cfg["mode"],
                                                     language_code=config.CFG["voice"]["language"], keyterms=terms or None)
            except Exception:
                f.seek(0)
                r = client.speech_to_text.transcribe(file=f, model=cfg["model"], mode=cfg["mode"])
    return (getattr(r, "transcript", "") or "").strip()


def screen():
    """What is on screen, so "approve it" and "mark that done" mean something."""
    mails = db.q("select id, kind, to_addr, subject from mails where status in ('pending', 'failed') order by id")
    items = db.q("""select i.id, i.owner_name, i.task, i.status, i.due, i.eta from items i
                    where i.status in ('open', 'in_progress', 'blocked') order by i.id desc limit 100""")
    ml = "\n".join(f"mail {m['id']} | {m['kind']} | to {m['to_addr']} | {m['subject']}" for m in mails) or "(none)"
    il = "\n".join(f"#{i['id']} | {i['owner_name']} | {i['task']} | {i['status']} | due {i['eta'] or i['due'] or '-'}" for i in items) or "(none)"
    return f"MAILS WAITING FOR OK\n{ml}\n\nOPEN ITEMS\n{il}\n\nPEOPLE\n{brain.directory_text()}"


def parse(text):
    me = config.CFG["owner"]
    today = config.today()
    system = f"""You turn what {me['name']} just said into one command for their follow-up app. Today is {today:%A %d %B %Y}.
Pick the action and fill only the fields it needs; leave the rest empty, 0 or [].
approve: send a mail waiting for OK (mail_id; "the recap", "it", "that one" means the only or latest pending mail). skip: skip that mail.
done / drop: close items (item_ids; "Akshay's cohort item", "number 3", "all of Priya's"). blocked: mark items blocked (note = on what).
set_date: a new date for items (date YYYY-MM-DD, date_text as said; "Akshay said Friday" = his open item, or the one named).
reassign: items to another person (person = name or email from PEOPLE).
check_replies: read replies now. add_notes: they are dictating meeting notes to process (text = the notes, note = title if said).
ask: a question about the data (text = the question). nothing: unclear or small talk.
confirm: one short line saying what you did, in plain English, no em dashes. Use item numbers like #3."""
    return llm.structured(Command, system, f"{screen()}\n\nSAID: {text}", effort="low")


def run(text):
    """Text in, {"said", "did", "answer"} out. Everything goes through the same functions as the buttons."""
    c = parse(text)
    out = {"said": text, "action": c.action, "did": c.confirm}
    if c.action == "approve" and c.mail_id:
        ok = engine.approve(c.mail_id)
        m = db.one("select status, error from mails where id = ?", (c.mail_id,))
        out["did"] = c.confirm if ok else f"Mail {c.mail_id} was not sent: {m['error'] if m else 'not found'}"
    elif c.action == "skip" and c.mail_id:
        engine.skip(c.mail_id)
    elif c.action in ("done", "drop") and c.item_ids:
        for i in c.item_ids:
            engine.set_item(i, status="done" if c.action == "done" else "dropped")
    elif c.action == "blocked" and c.item_ids:
        for i in c.item_ids:
            db.update("items", i, status="blocked", blocker=c.note)
            db.log(i, "edit", f"You said blocked: {c.note}")
    elif c.action == "set_date" and c.item_ids:
        d = dates.parse(c.date) or dates.guess(c.date_text, config.today())
        if not d:
            out["did"] = "I did not catch the date. Say it like 'Friday' or '20 December'."
        else:
            for i in c.item_ids:
                engine.set_item(i, eta=d.isoformat(), next_check=engine.when(d, config.today()).isoformat())
                db.log(i, "edit", f"You said: {c.date_text or d.strftime('%d %b')}")
    elif c.action == "reassign" and c.item_ids:
        p = brain.resolve(c.person)
        if not p or not p["email"]:
            out["did"] = f"I do not know {c.person}. Add them to brain/people.csv first."
        else:
            for i in c.item_ids:
                engine.set_item(i, owner_name=p["name"], owner_email=p["email"], status="open", next_check=config.today().isoformat())
    elif c.action == "check_replies":
        r = engine.tick()
        out["did"] = f"Read {r['replies']} replies, drafted {r['drafted']} follow-ups."
    elif c.action == "add_notes" and c.text.strip():
        mid = pipeline.new_meeting(c.note or "", None, [], transcript=c.text, source="voice")
        pipeline.process_async(mid)
        out["did"] = "Got it. Finding the action items now; the recap will wait for your OK in Today."
    elif c.action == "ask":
        out["answer"] = llm.answer(c.text or text, engine.context())
        out["did"] = ""
    else:
        out["answer"] = llm.answer(text, engine.context())
        out["did"] = ""
    return out
