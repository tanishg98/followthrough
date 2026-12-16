"""Google Calendar: what is on today, who is invited, and which meeting just ended.

Uses the same Google login as Gmail (`ft gmail-auth` asks for calendar read access too). Every minute the app:
  - refreshes today's events (cached in the db, so the UI never waits on Google),
  - offers a one-click Record for the meeting that is starting now, with title and attendees from the invite,
  - when a meeting ends, matches it to a Wispr Flow recording and processes it; if nothing was captured it asks you
    for notes in Today, so the follow-up still goes out the same hour.
Attendees from an invite are matched against brain/people.csv like everything else.
"""
import datetime as dt
import json

from . import config, db

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


def enabled():
    return config.CFG["calendar"]["enabled"] and (config.DATA / "token.json").exists()


def _service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    from . import mailer

    token = config.DATA / "token.json"
    creds = Credentials.from_authorized_user_file(str(token), mailer.SCOPES + SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token.write_text(creds.to_json())
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def fetch(now=None):
    """Today's events with other people in them, as plain dicts. Saved under kv 'calendar'."""
    now = now or config.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + dt.timedelta(days=1)
    r = _service().events().list(calendarId="primary", timeMin=start.isoformat(), timeMax=end.isoformat(),
                                 singleEvents=True, orderBy="startTime", maxResults=50).execute()
    me = config.CFG["owner"]["email"].lower()
    out = []
    for e in r.get("items", []):
        s, t = e.get("start", {}).get("dateTime"), e.get("end", {}).get("dateTime")
        if not s or not t or e.get("status") == "cancelled":  # skip all-day blocks
            continue
        if any(a.get("self") and a.get("responseStatus") == "declined" for a in e.get("attendees", [])):
            continue
        people = [a.get("email", "").lower() for a in e.get("attendees", []) if not a.get("resource")]
        people = [p for p in people if p and p != me]
        if not people and not config.CFG["calendar"]["solo_events"]:
            continue
        out.append({"id": e["id"], "title": e.get("summary", "") or "(no title)", "start": s, "end": t, "attendees": people,
                    "link": e.get("hangoutLink") or e.get("location", "")})
    db.put("calendar", json.dumps(out))
    db.put("calendar_at", now.isoformat(timespec="seconds"))
    return out


def events():
    return json.loads(db.get("calendar", "[]"))


def _t(s):
    return dt.datetime.fromisoformat(s).astimezone(config.TZ)


def live(now=None):
    """What the Today screen shows: the meeting on now (or starting in 5 min), the next one, and ones that ended
    in the last two hours with nothing captured yet."""
    now = now or config.now()
    soon, grace = dt.timedelta(minutes=5), dt.timedelta(hours=2)
    on, nxt, ended = None, None, []
    handled = {m["source_id"] for m in db.q("select source_id from meetings where calendar_id != '' or source_id != ''")}
    handled |= {m["calendar_id"] for m in db.q("select calendar_id from meetings where calendar_id != ''")}
    dismissed = set(json.loads(db.get("calendar_dismissed", "[]")))
    for e in events():
        s, t = _t(e["start"]), _t(e["end"])
        if s - soon <= now < t and not on and e["id"] not in handled:
            on = e
        elif s > now and not nxt:
            nxt = e
        elif t <= now and now - t < grace and e["id"] not in handled and e["id"] not in dismissed:
            ended.append(e)
    return {"on": on, "next": nxt, "ended": ended}


def overlaps(e, when, slack_min=10):
    """Does a recording made at `when` fall inside this event (with some slack either side)?"""
    s, t = _t(e["start"]), _t(e["end"])
    d = dt.timedelta(minutes=slack_min)
    return s - d <= when <= t + d


def match(when):
    """The calendar event a recording made at `when` belongs to, if any."""
    for e in events():
        if overlaps(e, when):
            return e
    return None


def dismiss(event_id):
    seen = json.loads(db.get("calendar_dismissed", "[]"))
    if event_id not in seen:
        seen.append(event_id)
    db.put("calendar_dismissed", json.dumps(seen[-200:]))


def watch(now=None):
    """Once a minute from the app: refresh the calendar every few minutes, and pull in recordings of ended meetings."""
    if not enabled():
        return {"calendar": "off"}
    now = now or config.now()
    last = db.get("calendar_at")
    if not last or (now - dt.datetime.fromisoformat(last)).total_seconds() > config.CFG["calendar"]["refresh_minutes"] * 60:
        try:
            fetch(now)
        except Exception as e:
            db.put("last_error", f"Calendar: {e}"[:300])
            return {"calendar": "error"}
    return {"calendar": "ok", "events": len(events())}
