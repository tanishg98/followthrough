"""Optional: pull finished meetings from Wispr Flow on this Mac (its local database, opened READ-ONLY).

With [wispr] auto = true the app checks every minute, so a meeting that Wispr finished is in Followthrough, with its
items and recap drafted, within a minute or two of it ending. Title and attendees come from the matching calendar
event when there is one, else from Wispr's own calendar fields.
"""
import datetime as dt
import json
import os
import sqlite3

from . import config, db, gcal, pipeline

WISPR = os.path.expanduser("~/Library/Application Support/Wispr Flow")


def installed():
    return os.path.exists(f"{WISPR}/flow.sqlite")


def _transcript(mid):
    for name in ("refined.ndjson", "live.ndjson"):
        path = f"{WISPR}/meetings/{mid}/{name}"
        if not os.path.exists(path):
            continue
        lines, last = [], None
        for raw in open(path, errors="ignore"):
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            sp = e.get("speaker") or {}
            who, text = sp.get("name") or f"Speaker {sp.get('id', '?')}", (e.get("text") or "").strip()
            if not text:
                continue
            if who == last and lines:
                lines[-1] += " " + text
            else:
                lines.append(f"{who}: {text}")
                last = who
        if lines:
            return "\n".join(lines)
    return ""


def _people(r):
    out = []
    for blob in (r["cal_participants"], r["participantNames"]):
        try:
            data = json.loads(blob or "null")
        except ValueError:
            continue
        for p in data if isinstance(data, list) else []:
            if isinstance(p, dict):
                out.append(p.get("email") or p.get("name") or p.get("displayName") or "")
            elif isinstance(p, str):
                out.append(p)
    return [p for p in dict.fromkeys(out) if p]


def import_new(days=3, process=True, background=False):
    """New finished Wispr meetings from the last `days` days, as Followthrough meeting ids."""
    if not installed():
        raise SystemExit("Wispr Flow is not installed on this Mac.")
    con = sqlite3.connect(f"file:{WISPR}/flow.sqlite?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("""select m.*, c.participants as cal_participants from Meetings m
                          left join CalendarEvents c on c.externalId = m.calendarEventExternalId
                          where m.isDeleted = 0 and m.finalized = 1""").fetchall()
    con.close()
    cutoff = config.today() - dt.timedelta(days=days)
    added = []
    for r in rows:
        created = dt.datetime.strptime(r["createdAt"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone(config.TZ)
        if created.date() < cutoff or db.one("select 1 from meetings where source = 'wispr' and source_id = ?", (r["id"],)):
            continue
        text = _transcript(r["id"])
        if not text:
            continue
        ev = gcal.match(created)  # the invite knows the real title and everyone's email
        title = (ev or {}).get("title") or r["title"] or ""
        people = list(dict.fromkeys(((ev or {}).get("attendees") or []) + _people(r)))
        mid = pipeline.new_meeting(title=title, date=created.date().isoformat(), attendees=people, transcript=text,
                                   source="wispr", source_id=r["id"], calendar_id=(ev or {}).get("id", ""))
        added.append(mid)
        if process:
            (pipeline.process_async if background else pipeline.process)(mid)
    return added


def watch():
    """Once a minute from the app. Quiet when Wispr is not installed or auto is off."""
    if not config.CFG["wispr"]["auto"] or not installed():
        return []
    try:
        return import_new(days=config.CFG["wispr"]["days"], background=True)
    except Exception as e:
        db.put("last_error", f"Wispr: {e}"[:300])
        return []
