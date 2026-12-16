"""ft: the command line. `ft serve` is all most people need; the rest is for scripts, cron and testing."""
import argparse
import json
import sys
from pathlib import Path

from . import config, db, engine, pipeline


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ft", description="Followthrough: meeting notes to chased action items")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="open the app at http://localhost:4840 (also runs the follow-up loop)")
    s.add_argument("--port", type=int, default=4840)
    s.add_argument("--no-loop", action="store_true", help="do not run follow-ups in the background")
    for name, help_ in (("add-audio", "transcribe a recording and extract its action items"),
                        ("add-notes", "extract action items from a transcript or notes file")):
        a = sub.add_parser(name, help=help_)
        a.add_argument("file")
        a.add_argument("--title", default="")
        a.add_argument("--date", default=None, help="YYYY-MM-DD, default today")
        a.add_argument("--attendees", default="", help="comma separated names or emails")
    w = sub.add_parser("import-wispr", help="pull finished Wispr Flow meetings from this Mac")
    w.add_argument("--days", type=int, default=3)
    sub.add_parser("tick", help="read replies, plan follow-ups, send what is due, digest")
    sub.add_parser("digest", help="send your digest now")
    sub.add_parser("outbox", help="list mails waiting for your OK")
    ok = sub.add_parser("approve", help="approve and send a mail from the outbox")
    ok.add_argument("mail_id", help="a mail id, or 'all'")
    sim = sub.add_parser("simulate-reply", help="dry-run testing: pretend an owner replied about an item")
    sim.add_argument("item_id", type=int)
    sim.add_argument("text")
    sim.add_argument("--from", dest="sender", default=None)
    sub.add_parser("items", help="list open items")
    sub.add_parser("gmail-auth", help="connect your Google account once: Gmail and Calendar (opens a browser)")
    sub.add_parser("calendar", help="today's meetings from Google Calendar")
    say = sub.add_parser("say", help="a command in plain words, same as the mic button: 'approve the recap', 'mark 3 done'")
    say.add_argument("text")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        import uvicorn
        from . import server
        server.LOOP = not args.no_loop
        print(f"Followthrough on http://localhost:{args.port}  (mail: {config.CFG['mail']['backend']}, mode: {config.CFG['mail']['mode']})")
        uvicorn.run(server.app, host="127.0.0.1", port=args.port, log_level="warning")
    elif args.cmd in ("add-audio", "add-notes"):
        f = Path(args.file)
        people = [p for p in args.attendees.split(",") if p.strip()]
        if args.cmd == "add-audio":
            mid = pipeline.new_meeting(args.title, args.date, people, audio=f)
        else:
            mid = pipeline.new_meeting(args.title, args.date, people, transcript=f.read_text(), source="notes")
        pipeline.process(mid)
        show_meeting(mid)
    elif args.cmd == "import-wispr":
        from . import wispr
        for mid in wispr.import_new(args.days):
            show_meeting(mid)
    elif args.cmd == "tick":
        print(json.dumps(engine.tick()))
    elif args.cmd == "digest":
        print("sent" if engine.maybe_digest(config.now(), force=True) else "not sent: set [owner] email in config.toml")
    elif args.cmd == "outbox":
        for m in db.q("select * from mails where status in ('pending', 'failed') order by id"):
            print(f"[{m['id']}] {m['kind']} to {m['to_addr'] or '(no recipient)'}: {m['subject']} {('ERROR ' + m['error']) if m['error'] else ''}")
    elif args.cmd == "approve":
        ids = [m["id"] for m in db.q("select id from mails where status = 'pending'")] if args.mail_id == "all" else [int(args.mail_id)]
        for i in ids:
            print(i, "sent" if engine.approve(i) else "not sent: " + (db.one("select error from mails where id = ?", (i,)) or {}).get("error", ""))
    elif args.cmd == "simulate-reply":
        print("reply saved in thread", engine.simulate_reply(args.item_id, args.text, args.sender), "; run `ft tick` to read it")
    elif args.cmd == "items":
        for i in db.q("select * from items where status in ('open', 'in_progress', 'blocked') order by next_check"):
            print(f"#{i['id']} {i['owner_name']} | {i['task']} | {i['status']} | due {i['due'] or '-'} | "
                  f"promised {i['eta'] or '-'} | next check {i['next_check'] or '-'} | reminders {i['nudges']}")
    elif args.cmd == "gmail-auth":
        from . import mailer
        mailer.gmail_auth()
    elif args.cmd == "calendar":
        from . import gcal
        if not gcal.enabled():
            raise SystemExit("Run `ft gmail-auth` first to connect Google Calendar.")
        for e in gcal.fetch():
            print(f"{e['start'][11:16]} to {e['end'][11:16]}  {e['title']}  ({', '.join(e['attendees']) or 'just you'})")
    elif args.cmd == "say":
        from . import commands
        r = commands.run(args.text)
        print(r.get("did") or r.get("answer", ""))


def show_meeting(mid):
    m = db.one("select * from meetings where id = ?", (mid,))
    print(f"\n{m['title']} ({m['date']}) [{m['status']}] {m['error'] or ''}")
    for s in json.loads(m["summary"] or "[]"):
        print("  -", s)
    for i in db.q("select * from items where meeting_id = ?", (mid,)):
        print(f"  #{i['id']} {i['owner_name']} <{i['owner_email'] or 'no email'}>: {i['task']} (due {i['due'] or '-'})")
    r = db.one("select * from mails where meeting_id = ? and kind = 'recap' order by id desc", (mid,))
    if r:
        print(f"\n  Recap mail [{r['id']}] waiting for your OK, to: {r['to_addr'] or '(nobody yet)'}")


if __name__ == "__main__":
    sys.exit(main())
