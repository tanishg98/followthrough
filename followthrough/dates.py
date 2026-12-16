"""Working-day maths and a small parser for promises like "2-3 days" or "by Friday" (a backstop for Claude's own date)."""
import datetime as dt
import re

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def add_workdays(d, n, workdays=(0, 1, 2, 3, 4)):
    step = 1 if n >= 0 else -1
    left = abs(n)
    while left:
        d += dt.timedelta(days=step)
        if d.weekday() in workdays:
            left -= 1
    return d


def next_workday(d, workdays=(0, 1, 2, 3, 4)):
    while d.weekday() not in workdays:
        d += dt.timedelta(days=1)
    return d


def parse(value):
    try:
        return dt.date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def guess(text, today):
    """Turn a promise into a date. Ranges take the upper end: "2-3 days" is today + 3."""
    t = (text or "").lower()
    if not t:
        return None
    m = re.search(r"(\d+)\s*(?:-|to|or)\s*(\d+)\s*(day|week)", t)
    if m:
        n = int(m.group(2))
        return today + dt.timedelta(days=n * (7 if m.group(3) == "week" else 1))
    m = re.search(r"(\d+)\s*(day|week)", t)
    if m:
        n = int(m.group(1))
        return today + dt.timedelta(days=n * (7 if m.group(2) == "week" else 1))
    words = {"a couple of days": 2, "couple of days": 2, "few days": 3, "a week": 7, "next week": 7}
    for w, n in words.items():
        if w in t:
            return today + dt.timedelta(days=n)
    if "tomorrow" in t or "kal" in t.split():
        return today + dt.timedelta(days=1)
    if "today" in t or "eod" in t or "end of day" in t or "aaj" in t.split():
        return today
    if "end of the week" in t or "end of week" in t or "eow" in t.split():
        return today + dt.timedelta(days=(4 - today.weekday()) % 7)
    for i, name in enumerate(DAYS):
        if name in t or name[:3] in re.findall(r"[a-z]+", t):
            ahead = (i - today.weekday()) % 7 or 7
            return today + dt.timedelta(days=ahead)
    return None
