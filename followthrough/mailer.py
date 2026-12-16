"""Sending mail and reading replies.

dry-run (default): every mail is written to data/outbox/<id>.eml and nothing leaves the machine. Replies are
simulated with `ft simulate-reply`, which drops a text file into data/inbox/<thread>/.
gmail: sends from your own account through the Gmail API and reads replies in the same threads.
Run `ft gmail-auth` once (needs credentials.json from Google Cloud, see README).
"""
import base64
import email.utils
import json
import re
from email.message import EmailMessage

from . import config

SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/calendar.readonly"]  # calendar: today's meetings in the app
QUOTE = re.compile(r"^(On .{0,200}wrote:|-----Original Message-----|From: .+@.+|>)", re.M)


def clean_reply(body):
    """Keep only what they wrote: cut the quoted thread below their message."""
    m = QUOTE.search(body or "")
    text = (body[: m.start()] if m else body or "").strip()
    return re.sub(r"\n{3,}", "\n\n", text)[:3000]


def build(mail, sender):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = mail["to_addr"]
    if mail.get("cc"):
        msg["Cc"] = mail["cc"]
    msg["Subject"] = mail["subject"]
    msg["Message-ID"] = email.utils.make_msgid(domain="followthrough.local")
    if mail.get("in_reply_to"):
        msg["In-Reply-To"] = mail["in_reply_to"]
        msg["References"] = mail["in_reply_to"]
    msg.set_content(mail["body"])
    return msg


class DryRun:
    name = "dry-run"

    def send(self, mail):
        msg = build(mail, config.CFG["owner"]["email"] or "me@localhost")
        (config.DATA / "outbox" / f"{mail['id']:05d}-{mail['kind']}.eml").write_bytes(bytes(msg))
        thread = mail.get("thread_id") or f"dry-{mail['id']}"
        return {"id": f"dry-{mail['id']}", "thread_id": thread, "message_id": msg["Message-ID"]}

    def thread_messages(self, thread_id):
        folder = config.DATA / "inbox" / thread_id
        out = []
        for f in sorted(folder.glob("*.json")) if folder.exists() else []:
            m = json.loads(f.read_text())
            out.append({"id": f"{thread_id}/{f.stem}", "from": m["from"], "text": clean_reply(m["text"]),
                        "message_id": f"<{f.stem}@sim>"})
        return out


class Gmail:
    name = "gmail"

    def __init__(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build as gbuild

        token = config.DATA / "token.json"
        if not token.exists():
            raise RuntimeError("No Gmail token. Run `ft gmail-auth` first.")
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if not creds.valid and creds.refresh_token:
            creds.refresh(Request())
            token.write_text(creds.to_json())
        self.svc = gbuild("gmail", "v1", credentials=creds, cache_discovery=False)

    def send(self, mail):
        msg = build(mail, config.CFG["owner"]["email"])
        body = {"raw": base64.urlsafe_b64encode(bytes(msg)).decode()}
        if mail.get("thread_id"):
            body["threadId"] = mail["thread_id"]
        r = self.svc.users().messages().send(userId="me", body=body).execute()
        return {"id": r["id"], "thread_id": r["threadId"], "message_id": msg["Message-ID"]}

    def thread_messages(self, thread_id):
        t = self.svc.users().threads().get(userId="me", id=thread_id, format="full").execute()
        out = []
        for m in t.get("messages", []):
            h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
            out.append({"id": m["id"], "from": email.utils.parseaddr(h.get("from", ""))[1].lower(),
                        "text": clean_reply(_plain(m["payload"])), "message_id": h.get("message-id", "")})
        return out


def _plain(part):
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", "ignore")
    for p in part.get("parts", []) or []:
        t = _plain(p)
        if t:
            return t
    return ""


def gmail_auth():
    from google_auth_oauthlib.flow import InstalledAppFlow

    secrets = config.ROOT / "credentials.json"
    if not secrets.exists():
        raise SystemExit("Put the OAuth client file from Google Cloud at ./credentials.json first (see README).")
    creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
    config.ensure_dirs()
    (config.DATA / "token.json").write_text(creds.to_json())
    print("Google connected: Gmail and Calendar. Set [mail] backend = \"gmail\" in config.toml to send for real.")


_backend = None


def backend():
    global _backend
    if _backend is None:
        _backend = Gmail() if config.CFG["mail"]["backend"] == "gmail" else DryRun()
    return _backend
