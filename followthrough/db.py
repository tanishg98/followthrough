"""SQLite memory: every meeting, every action item and its history, every mail. One file: data/followthrough.db."""
import json
import sqlite3
import threading

from . import config

SCHEMA = """
create table if not exists meetings(
  id integer primary key, title text, date text, source text, source_id text, audio text,
  status text, error text, transcript text, summary text default '[]', decisions text default '[]',
  fixes text default '[]', attendees text default '[]', calendar_id text default '', created_at text);
create table if not exists items(
  id integer primary key, meeting_id integer, owner_name text, owner_email text, task text,
  due text default '', due_text text default '', evidence text default '', status text default 'open',
  eta text default '', blocker text default '', next_check text default '', nudges integer default 0,
  last_contact text default '', last_reply text default '', history text default '[]',
  created_at text, updated_at text);
create table if not exists mails(
  id integer primary key, kind text, meeting_id integer, to_addr text, cc text default '',
  subject text, body text, item_ids text default '[]', thread_id text default '', in_reply_to text default '',
  status text default 'pending', provider_id text default '', error text default '',
  created_at text, sent_at text default '');
create table if not exists threads(thread_id text primary key, meeting_id integer, owner_email text, kind text,
  last_message_id text default '');
create table if not exists seen(msg_id text primary key, thread_id text, at text);
create table if not exists kv(k text primary key, v text);
"""
_lock = threading.RLock()


def connect():
    config.ensure_dirs()
    con = sqlite3.connect(config.DATA / "followthrough.db", check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("pragma table_info(meetings)")}
    if "calendar_id" not in cols:  # databases made before calendar support
        con.execute("alter table meetings add column calendar_id text default ''")
        con.commit()
    return con


_con = None


def con():
    global _con
    if _con is None:
        _con = connect()
    return _con


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in con().execute(sql, args).fetchall()]


def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def x(sql, args=()):
    with _lock:
        cur = con().execute(sql, args)
        con().commit()
        return cur.lastrowid


def stamp():
    return config.now().isoformat(timespec="seconds")


def update(table, row_id, **fields):
    if table == "items":
        fields["updated_at"] = stamp()
    cols = ", ".join(f"{k} = ?" for k in fields)
    x(f"update {table} set {cols} where id = ?", (*fields.values(), row_id))


def log(item_id, kind, text):
    """Append to an item's history: what was said, sent or changed, and when."""
    it = one("select history from items where id = ?", (item_id,))
    hist = json.loads(it["history"] or "[]") if it else []
    hist.append({"at": stamp(), "kind": kind, "text": text[:600]})
    update("items", item_id, history=json.dumps(hist))


def get(k, default=""):
    r = one("select v from kv where k = ?", (k,))
    return r["v"] if r else default


def put(k, v):
    x("insert into kv(k, v) values(?, ?) on conflict(k) do update set v = excluded.v", (k, v))


def reset_for_tests():
    global _con
    _con = None
