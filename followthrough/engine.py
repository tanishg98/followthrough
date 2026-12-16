"""The chase loop. `tick()` runs every 15 minutes (the app does it for you, or `ft tick` from cron):

1. Read new replies in every thread we started, and let Claude say what changed per item
   ("done", "by Friday", "2-3 days", "blocked on finance", "Priya has it now").
2. Work out who needs a check today: on the due date, on the date they promised, a heads-up the day before a
   far-off date, then every few working days while it stays open. After max_nudges unanswered checks it stops
   mailing that person and puts the item in your digest as slipping.
3. One mail per person per meeting, never one per item, never two in a day, only in working hours.
4. Your digest each morning: slipping, blocked, due today, promised dates, done, questions for you.
"""
import json

from . import brain, compose, config, dates, db, llm, mailer

OPEN = ("open", "in_progress", "blocked")


def C(key):
    return config.CFG["chase"][key]


def W():
    return tuple(C("workdays"))


def me():
    return config.CFG["owner"]["email"].lower()


def tick(now=None):
    now = now or config.now()
    today = now.date()
    out = {"replies": 0, "updates": 0, "drafted": 0, "sent": 0, "digest": False}
    out["replies"], out["updates"] = poll_replies(today)
    out["drafted"] = plan_followups(today)
    out["sent"] = send_due(now)
    out["digest"] = maybe_digest(now)
    db.put("last_tick", now.isoformat(timespec="seconds"))
    return out


# ---------- 1. replies ----------

def poll_replies(today):
    replies = updates = 0
    box = mailer.backend()
    for t in db.q("select * from threads"):
        try:
            msgs = box.thread_messages(t["thread_id"])
        except Exception as e:
            db.put("last_error", f"Reading thread {t['thread_id']}: {e}"[:300])
            continue
        for msg in msgs:
            if db.one("select 1 from seen where msg_id = ?", (msg["id"],)):
                continue
            db.x("insert or ignore into seen(msg_id, thread_id, at) values(?, ?, ?)", (msg["id"], t["thread_id"], db.stamp()))
            if msg.get("message_id"):
                db.x("update threads set last_message_id = ? where thread_id = ?", (msg["message_id"], t["thread_id"]))
            if not msg["text"] or msg["from"] == me():
                continue
            items = db.q(f"select * from items where meeting_id = ? and owner_email = ? and status in {OPEN}",
                         (t["meeting_id"], msg["from"]))
            if not items and t["kind"] == "recap":  # anyone may answer for anything in the recap thread
                items = db.q(f"select * from items where meeting_id = ? and status in {OPEN}", (t["meeting_id"],))
            if not items:
                continue
            replies += 1
            updates += apply_reply(llm.read_reply(msg["text"], msg["from"], items, today, brain.directory_text()), items, msg, today)
    return replies, updates


def apply_reply(reading, items, msg, today):
    by_id, n = {i["id"]: i for i in items}, 0
    for u in reading.updates:
        it = by_id.get(u.item_id)
        if not it or u.status == "no_update":
            continue
        eta = dates.parse(u.eta) or dates.guess(u.eta_text, today)
        f = {"last_reply": msg["text"][:500], "last_contact": db.stamp(), "nudges": 0}
        if u.status in ("done", "dropped"):
            f.update(status=u.status, next_check="")
        elif u.status == "blocked":  # check again on the date they gave, else in a few working days
            f.update(status="blocked", blocker=u.blocker)
            if eta:
                f["eta"] = eta.isoformat()
            f["next_check"] = when(eta, today).isoformat()
        elif u.status == "reassigned":
            p = brain.resolve(u.new_owner_email)
            if p and p["email"]:
                f.update(owner_name=p["name"], owner_email=p["email"], status="open", next_check=today.isoformat())
            else:
                f.update(status="blocked", blocker=f"Says someone else has it: {u.note}", next_check="")
        else:  # in_progress or not_started: check on the promised day, or in a few working days
            f["status"] = "in_progress" if u.status == "in_progress" else "open"
            if eta:
                f["eta"] = eta.isoformat()
            f["next_check"] = when(eta, today).isoformat()
        db.update("items", it["id"], **f)
        db.log(it["id"], "reply", f"{msg['from']}: {u.note or u.status}" + (f" (new date {eta:%d %b})" if eta else ""))
        n += 1
    if reading.question_for_me:
        qs = json.loads(db.get("questions", "[]"))
        qs.append(f"{msg['from']}: {reading.question_for_me}")
        db.put("questions", json.dumps(qs[-20:]))
    return n


def when(eta, today):
    """Next check: the promised day (moved to a working day), never today; no promise, a few working days."""
    if eta:
        return dates.next_workday(max(eta, dates.add_workdays(today, 1, W())), W())
    return dates.add_workdays(today, C("nudge_every_days"), W())


# ---------- 2. who needs a check today ----------

def plan_followups(today):
    if today.weekday() not in W():
        return 0
    due = db.q(f"""select * from items where status in {OPEN} and owner_email != '' and next_check != ''
                   and next_check <= ? order by meeting_id, owner_email""", (today.isoformat(),))
    queued = set()
    for m in db.q("select item_ids from mails where kind = 'nudge' and status in ('pending', 'approved')"):
        queued.update(json.loads(m["item_ids"]))
    groups = {}
    for it in due:
        if it["id"] in queued or it["nudges"] >= C("max_nudges") or it["last_contact"][:10] == today.isoformat():
            continue
        if it["owner_email"] == me():  # your own items show up in your digest, you do not get chased by yourself
            continue
        groups.setdefault((it["owner_email"], it["meeting_id"]), []).append(it)
    for (email, mid), its in groups.items():
        m = db.one("select * from meetings where id = ?", (mid,))
        subject, body = compose.nudge(its[0]["owner_name"], m, its, today)
        th = db.one("select * from threads where meeting_id = ? and owner_email = ? and kind = 'nudge'", (mid, email))
        cc = config.CFG["owner"]["email"] if config.CFG["mail"]["cc_me_on_followups"] else ""
        db.x("""insert into mails(kind, meeting_id, to_addr, cc, subject, body, item_ids, thread_id, in_reply_to, status, created_at)
                values('nudge', ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
             (mid, email, cc, ("Re: " + subject) if th else subject, body, json.dumps([i["id"] for i in its]),
              th["thread_id"] if th else "", th["last_message_id"] if th else "", db.stamp()))
    return len(groups)


# ---------- 3. sending ----------

def send_due(now):
    """Auto mode: follow-ups go out by themselves in working hours. Review mode: nothing goes until you approve it."""
    if config.CFG["mail"]["mode"] != "auto":
        return 0
    if now.weekday() not in W() or not (C("send_from_hour") <= now.hour < C("send_until_hour")):
        return 0
    return sum(send(m["id"]) for m in db.q("select * from mails where kind = 'nudge' and status = 'pending'"))


def approve(mail_id, edits=None):
    """You clicked Approve: apply your edits and send it now."""
    allowed = {k: v for k, v in (edits or {}).items() if k in ("to_addr", "cc", "subject", "body")}
    if allowed:
        db.update("mails", mail_id, **allowed)
    return send(mail_id)


def skip(mail_id):
    m = db.one("select * from mails where id = ?", (mail_id,))
    db.update("mails", mail_id, status="skipped")
    later = dates.add_workdays(config.today(), C("nudge_every_days"), W()).isoformat()
    for iid in json.loads(m["item_ids"]):
        if m["kind"] == "nudge":
            db.update("items", iid, next_check=later)


def send(mail_id):
    m = db.one("select * from mails where id = ?", (mail_id,))
    if not m or m["status"] in ("sent", "skipped"):
        return False
    if not m["to_addr"].strip():
        db.update("mails", mail_id, status="pending", error="No recipient. Add an email in To.")
        return False
    try:
        r = mailer.backend().send(m)
    except Exception as e:
        db.update("mails", mail_id, status="failed", error=f"{type(e).__name__}: {e}"[:300])
        return False
    db.update("mails", mail_id, status="sent", provider_id=r["id"], thread_id=r["thread_id"], sent_at=db.stamp(), error="")
    db.x("insert or ignore into seen(msg_id, thread_id, at) values(?, ?, ?)", (r["id"], r["thread_id"], db.stamp()))
    if m["kind"] in ("recap", "nudge"):
        db.x("""insert into threads(thread_id, meeting_id, owner_email, kind, last_message_id) values(?, ?, ?, ?, ?)
                on conflict(thread_id) do update set last_message_id = excluded.last_message_id""",
             (r["thread_id"], m["meeting_id"], m["to_addr"] if m["kind"] == "nudge" else "", m["kind"], r["message_id"]))
    today = config.today()
    for iid in json.loads(m["item_ids"]):
        it = db.one("select * from items where id = ?", (iid,))
        if not it:
            continue
        if m["kind"] == "recap":
            db.update("items", iid, next_check=first_check(it, today).isoformat(), last_contact=db.stamp())
            db.log(iid, "sent", "Recap mailed to the meeting")
        elif m["kind"] == "nudge":
            target = dates.parse(it["eta"]) or dates.parse(it["due"])
            early = target and target > today
            nxt = target if early else dates.add_workdays(today, C("nudge_every_days"), W())
            db.update("items", iid, nudges=it["nudges"] + (0 if early else 1), last_contact=db.stamp(), next_check=nxt.isoformat())
            db.log(iid, "sent", ("Heads-up" if early else "Follow-up") + f" mailed to {it['owner_email']}")
    return True


def first_check(it, today):
    due = dates.parse(it["due"])
    if due and (due - today).days > 3:
        return dates.add_workdays(due, -C("heads_up_days_before"), W())
    if due:
        return max(due, dates.add_workdays(today, 1, W()))
    return dates.add_workdays(today, C("default_days"), W())


# ---------- 4. your digest ----------

def maybe_digest(now, force=False):
    today = now.date()
    if not force and (now.hour < C("digest_hour") or today.weekday() not in W() or db.get("last_digest") == today.isoformat()):
        return False
    if not me():
        return False
    since = db.get("last_digest_at", "")
    open_ = db.q(f"select * from items where status in {OPEN}")
    t = today.isoformat()
    soon = dates.add_workdays(today, 3, W()).isoformat()
    subject, body = compose.digest(
        today,
        done=db.q("select * from items where status = 'done' and updated_at > ?", (since,)),
        due_today=[i for i in open_ if (i["eta"] or i["due"]) == t],
        slipping=[i for i in open_ if i["nudges"] >= C("max_nudges")],
        blocked=[i for i in open_ if i["status"] == "blocked"],
        promised=[i for i in open_ if i["eta"] and t < i["eta"] <= soon],
        waiting_ok=db.one("select count(*) n from mails where status = 'pending'")["n"],
        no_email=[i for i in open_ if not i["owner_email"]],
    )
    qs = json.loads(db.get("questions", "[]"))
    if qs:
        body += "\nQuestions for you\n" + "\n".join(f"- {q}" for q in qs) + "\n"
    mid = db.x("insert into mails(kind, to_addr, subject, body, status, created_at) values('digest', ?, ?, ?, 'approved', ?)",
               (config.CFG["owner"]["email"], subject, body, db.stamp()))
    send(mid)  # it only goes to you, so it never waits for approval
    db.put("last_digest", t)
    db.put("last_digest_at", db.stamp())
    db.put("questions", "[]")
    return True


# ---------- your manual changes from the app ----------

def set_item(item_id, **changes):
    allowed = {k: v for k, v in changes.items() if k in ("owner_name", "owner_email", "task", "due", "status", "eta", "next_check")}
    if "owner_email" in allowed:
        allowed["owner_email"] = allowed["owner_email"].strip().lower()
    if allowed.get("status") in ("done", "dropped"):
        allowed["next_check"] = ""
    db.update("items", item_id, **allowed)
    db.log(item_id, "edit", "You changed " + ", ".join(f"{k} to {v}" for k, v in allowed.items()))


def context():
    """Everything the Ask box answers from."""
    items = db.q("""select i.*, m.title, m.date from items i join meetings m on m.id = i.meeting_id
                    where i.status in ('open', 'in_progress', 'blocked') or i.updated_at > date('now', '-7 day')
                    order by i.id desc limit 200""")
    meets = db.q("select id, title, date, summary from meetings order by date desc, id desc limit 15")
    lines = [f"#{i['id']} | {i['owner_name']} <{i['owner_email'] or 'no email'}> | {i['task']} | status {i['status']} | "
             f"due {i['due'] or '-'} | promised {i['eta'] or '-'} | reminders {i['nudges']} | next check {i['next_check'] or '-'} | "
             f"blocker {i['blocker'] or '-'} | last reply {i['last_reply'][:140] or '-'} | from {i['title']} ({i['date']})" for i in items]
    ms = [f"- {m['date']} {m['title']}: " + " ".join(json.loads(m["summary"] or "[]"))[:400] for m in meets]
    return f"TODAY {config.today():%A %d %B %Y}\n\nITEMS\n" + "\n".join(lines) + "\n\nMEETINGS\n" + "\n".join(ms)


def simulate_reply(item_id, text, sender=None):
    """Dry-run testing: pretend the owner replied to the latest follow-up (or recap) about this item."""
    it = db.one("select * from items where id = ?", (item_id,))
    th = (db.one("select * from threads where meeting_id = ? and owner_email = ? and kind = 'nudge'", (it["meeting_id"], it["owner_email"]))
          or db.one("select * from threads where meeting_id = ? and kind = 'recap'", (it["meeting_id"],)))
    if not th:
        raise SystemExit("Nothing has been sent for this item yet, so there is no thread to reply in.")
    folder = config.DATA / "inbox" / th["thread_id"]
    folder.mkdir(parents=True, exist_ok=True)
    n = len(list(folder.glob("*.json"))) + 1
    (folder / f"r{n:03d}.json").write_text(json.dumps({"from": (sender or it["owner_email"]).lower(), "text": text}))
    return th["thread_id"]
