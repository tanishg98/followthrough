"""A meeting comes in (recording, pasted notes, or Wispr Flow) and leaves as items plus a recap mail waiting for your OK."""
import json
import shutil
import threading

from . import brain, compose, config, db, llm


def _people(entries):
    out = []
    for s in entries or []:
        s = s.strip()
        if not s:
            continue
        p = brain.resolve(s)
        out.append({"name": p["name"], "email": p["email"]} if p else {"name": s, "email": s if "@" in s else ""})
    return out


def new_meeting(title="", date=None, attendees=None, transcript="", audio=None, source="recording", source_id="", calendar_id=""):
    date = date or config.today().isoformat()
    mid = db.x("""insert into meetings(title, date, source, source_id, audio, status, transcript, attendees, calendar_id, created_at)
                  values(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
               (title, date, source, source_id, "", "queued", transcript, json.dumps(_people(attendees)), calendar_id, db.stamp()))
    if audio:
        dst = config.DATA / "audio" / f"meeting-{mid}{audio.suffix or '.webm'}"
        shutil.copy(audio, dst)
        db.update("meetings", mid, audio=str(dst))
    return mid


def process_async(mid):
    threading.Thread(target=process, args=(mid,), daemon=True).start()


def process(mid):
    m = db.one("select * from meetings where id = ?", (mid,))
    try:
        text = m["transcript"]
        if not text:
            from . import stt
            db.update("meetings", mid, status="transcribing")
            text = stt.transcribe(m["audio"])
            db.update("meetings", mid, transcript=text)
        db.update("meetings", mid, status="extracting")
        given = [f"{a['name']} <{a['email']}>" if a["email"] else a["name"] for a in brain.attendees_of(m)]
        ex = llm.extract(text, m["title"], m["date"], given, brain.directory_text(), brain.terms(),
                         brain.memory([a["email"] for a in brain.attendees_of(m)]))
        save(mid, m, ex)
        draft_recap(mid)
        db.update("meetings", mid, status="ready", error="")
    except Exception as e:  # keep the meeting, show the error in the app, let them retry
        db.update("meetings", mid, status="failed", error=f"{type(e).__name__}: {e}"[:500])
        raise


def save(mid, m, ex):
    attendees = {a["email"] or a["name"]: a for a in brain.attendees_of(m)}
    for a in ex.attendees:
        p = brain.resolve(a.email) or brain.resolve(a.name)
        a = {"name": p["name"], "email": p["email"]} if p else {"name": a.name, "email": a.email}
        attendees.setdefault(a["email"] or a["name"], a)
    db.update("meetings", mid, title=m["title"] or ex.title, summary=json.dumps(ex.summary), decisions=json.dumps(ex.decisions),
              fixes=json.dumps([f.model_dump() for f in ex.fixes]), attendees=json.dumps(list(attendees.values())))
    for it in ex.items:
        p = brain.resolve(it.owner_email) or brain.resolve(it.owner_name)
        name, email = (p["name"], p["email"]) if p else (it.owner_name, it.owner_email.lower())
        old = db.one("select * from items where id = ? and status not in ('done', 'dropped')", (it.same_as_open_item,)) if it.same_as_open_item else None
        if old:  # same promise as before: chase the old item, do not start a second one
            db.log(old["id"], "repeat", f"Came up again in \"{m['title'] or ex.title}\" ({m['date']}): {it.evidence}")
            continue
        iid = db.x("""insert into items(meeting_id, owner_name, owner_email, task, due, due_text, evidence, status, created_at, updated_at)
                      values(?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
                   (mid, name, email, it.task, it.due, it.due_text, it.evidence, db.stamp(), db.stamp()))
        db.log(iid, "created", f"From \"{m['title'] or ex.title}\": {it.evidence}")


def draft_recap(mid):
    """One mail to everyone in the meeting with who owes what. Always waits for your OK, even in auto mode."""
    m = db.one("select * from meetings where id = ?", (mid,))
    items = db.q("select * from items where meeting_id = ? and status not in ('done', 'dropped') order by owner_name", (mid,))
    if not items:
        return None
    me = config.CFG["owner"]["email"].lower()
    emails = [a["email"] for a in brain.attendees_of(m)] + [i["owner_email"] for i in items]
    to = list(dict.fromkeys(e for e in emails if e and e != me))
    subject, body = compose.recap(m, items, json.loads(m["decisions"] or "[]"))
    db.x("delete from mails where meeting_id = ? and kind = 'recap' and status = 'pending'", (mid,))
    return db.x("""insert into mails(kind, meeting_id, to_addr, subject, body, item_ids, status, created_at)
                   values('recap', ?, ?, ?, ?, ?, 'pending', ?)""",
                (mid, ", ".join(to), subject, body, json.dumps([i["id"] for i in items]), db.stamp()))
