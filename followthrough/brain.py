"""The brain: who is who (brain/people.csv), what words mean (brain/terms.md), and what is already open.

It is what lets the agent hear "AK" or "Akshay" in a Hinglish transcript and know it means Akshay Kulkarni,
akshay@company.com, and that he already owes the Q3 numbers from last Tuesday's meeting.
"""
import csv
import json
import re

from . import config, db


def people():
    path = config.BRAIN / "people.csv"
    if not path.exists():
        path = config.BRAIN / "people.example.csv"
    if not path.exists():
        return []
    rows = []
    for r in csv.DictReader(path.open()):
        name, email = (r.get("name") or "").strip(), (r.get("email") or "").strip().lower()
        if name:
            aliases = [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()]
            rows.append({"name": name, "email": email, "team": (r.get("team") or "").strip(), "aliases": aliases})
    return rows


def terms():
    for name in ("terms.md", "terms.example.md"):
        p = config.BRAIN / name
        if p.exists():
            return p.read_text()
    return ""


def directory_text():
    return "\n".join(f"- {p['name']} <{p['email'] or 'no email'}>"
                     + (f" | {p['team']}" if p["team"] else "")
                     + (f" | also called: {', '.join(p['aliases'])}" if p["aliases"] else "") for p in people())


def resolve(name_or_email):
    """Best directory match for a name, alias or email. Returns the person dict or None (never guesses between two)."""
    s = (name_or_email or "").strip().lower()
    if not s:
        return None
    ps = people()
    for p in ps:
        if s == p["email"] or s == p["name"].lower() or s in (a.lower() for a in p["aliases"]):
            return p
    first = [p for p in ps if p["name"].lower().split()[0] == s.split()[0]]
    return first[0] if len(first) == 1 else None


def keyterms(limit=50):
    """Names and terms for Sarvam so it spells them right the first time (Sarvam allows at most 50)."""
    words = [p["name"] for p in people()]
    for line in terms().splitlines():
        m = re.match(r"-\s*([^|]+)\|", line)
        if m:
            words.append(m.group(1).strip())
    return list(dict.fromkeys(words))[:limit]


def memory(emails=None, limit=60):
    """Open items from earlier meetings, so a repeat is linked, not duplicated."""
    rows = db.q("""select i.id, i.owner_name, i.owner_email, i.task, i.due, i.status, m.title, m.date
                   from items i join meetings m on m.id = i.meeting_id
                   where i.status not in ('done', 'dropped') order by i.id desc limit ?""", (limit * 3,))
    if emails:
        emails = {e.lower() for e in emails if e}
        mine = [r for r in rows if r["owner_email"] in emails]
        rows = mine + [r for r in rows if r not in mine]
    return "\n".join(f"#{r['id']} | {r['owner_name']} | {r['task']} | due {r['due'] or '-'} | {r['status']} | "
                     f"from {r['title']} ({r['date']})" for r in rows[:limit]) or "(nothing open yet)"


def attendees_of(meeting):
    return json.loads(meeting.get("attendees") or "[]")
