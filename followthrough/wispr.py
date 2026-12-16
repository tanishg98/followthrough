"""Optional: pull finished meetings from Wispr Flow on this Mac (its local database, opened READ-ONLY)."""
import datetime as dt
import json
import os
import sqlite3

from . import config, db, pipeline

WISPR = os.path.expanduser("~/Library/Application Support/Wispr Flow")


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


def import_new(days=3, process=True):
    path = f"{WISPR}/flow.sqlite"
    if not os.path.exists(path):
        raise SystemExit("Wispr Flow is not installed on this Mac.")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("""select m.*, c.participants as cal_participants from Meetings m
                          left join CalendarEvents c on c.externalId = m.calendarEventExternalId
                          where m.isDeleted = 0 and m.finalized = 1""").fetchall()
    cutoff = config.today() - dt.timedelta(days=days)
    added = []
    for r in rows:
        created = dt.datetime.strptime(r["createdAt"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone(config.TZ)
        if created.date() < cutoff or db.one("select 1 from meetings where source = 'wispr' and source_id = ?", (r["id"],)):
            continue
        text = _transcript(r["id"])
        if not text:
            continue
        mid = pipeline.new_meeting(title=r["title"] or "", date=created.date().isoformat(), attendees=_people(r),
                                   transcript=text, source="wispr", source_id=r["id"])
        added.append(mid)
        if process:
            pipeline.process(mid)
    return added
