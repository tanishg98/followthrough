"""The words in every mail. Short, polite, easy to answer in one line."""
from . import config, dates


def _d(value):
    d = dates.parse(value)
    return f"{d:%a %d %b}" if d else ""


def sign():
    return config.CFG["mail"]["sign_off"] or config.CFG["owner"]["name"].split()[0]


def recap(meeting, items, decisions):
    by_owner = {}
    for it in items:
        by_owner.setdefault(it["owner_name"] or "Unassigned", []).append(it)
    blocks = []
    for owner, its in by_owner.items():
        rows = "\n".join(f"- {i['task']}" + (f" (by {_d(i['due'])})" if i["due"] else "") for i in its)
        blocks.append(f"{owner}\n{rows}")
    dec = ("\n\nDecided\n" + "\n".join(f"- {d}" for d in decisions)) if decisions else ""
    subject = f"Actions from {meeting['title']} ({_d(meeting['date']) or meeting['date']})"
    body = (f"Hi all,\n\nHere is what each of us picked up in \"{meeting['title']}\". "
            f"If something is wrong or missing, reply to this mail.\n\n" + "\n\n".join(blocks) + dec +
            f"\n\nI will check in on these as the dates come up. A one-line reply is enough.\n\nThanks,\n{sign()}\n")
    return subject, body


def nudge(owner_name, meeting, items, today):
    first = (owner_name or "there").split()[0]
    rows = []
    for n, it in enumerate(items, 1):
        due = dates.parse(it["eta"]) or dates.parse(it["due"])
        when = ""
        if due:
            when = (f" You said {_d(due.isoformat())}." if it["eta"] else f" Due {_d(due.isoformat())}.")
            if due < today:
                when += f" That was {(today - due).days} day{'s' if (today - due).days != 1 else ''} ago."
        last = f'\n   Last update: "{it["last_reply"][:160]}"' if it["last_reply"] else ""
        if it["status"] == "blocked" and it["blocker"]:
            last += f"\n   Blocked on: {it['blocker']}"
        rows.append(f"{n}. {it['task']}.{when}{last}")
    early = all((dates.parse(i["eta"]) or dates.parse(i["due"]) or today) > today for i in items)
    ask = ("Just a heads-up before the date. Reply only if something changed." if early else
           "Where is this? A one-line reply is enough, like \"done\", \"by Friday\" or \"blocked on X\".")
    subject = f"Follow-up: {meeting['title']}"
    body = (f"Hi {first},\n\nQuick check on what you picked up in \"{meeting['title']}\" on {_d(meeting['date'])}:\n\n"
            + "\n".join(rows) + f"\n\n{ask}\n\nThanks,\n{sign()}\n")
    return subject, body


def digest(today, done, due_today, slipping, blocked, promised, waiting_ok, no_email):
    def sec(title, rows, fmt):
        return f"{title} ({len(rows)})\n" + "\n".join(fmt(r) for r in rows) + "\n\n" if rows else ""

    who = lambda r: r["owner_name"] or "Unassigned"
    body = (f"Follow-ups for {today:%A %d %b}\n\n"
            + sec("Slipping, no reply after reminders", slipping, lambda r: f"- #{r['id']} {who(r)}: {r['task']} (due {_d(r['due']) or 'not set'}, {r['nudges']} reminders)")
            + sec("Blocked", blocked, lambda r: f"- #{r['id']} {who(r)}: {r['task']}. Blocked on: {r['blocker'] or 'not said'}")
            + sec("Due today", due_today, lambda r: f"- #{r['id']} {who(r)}: {r['task']}")
            + sec("Promised dates coming up", promised, lambda r: f"- #{r['id']} {who(r)}: {r['task']} by {_d(r['eta'])}")
            + sec("Done since yesterday", done, lambda r: f"- #{r['id']} {who(r)}: {r['task']}")
            + sec("Owner has no email, so nobody is chasing it", no_email, lambda r: f"- #{r['id']} {who(r)}: {r['task']}")
            + (f"{waiting_ok} mail{'s' if waiting_ok != 1 else ''} waiting for your OK in the Outbox.\n" if waiting_ok else ""))
    if body.strip() == f"Follow-ups for {today:%A %d %b}":
        body += "\nNothing needs you today.\n"
    return f"Your follow-ups, {today:%d %b}", body
