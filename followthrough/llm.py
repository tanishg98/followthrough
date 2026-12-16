"""Claude calls. Three jobs: pull action items out of a meeting, read a reply to a follow-up, answer a question.

Backends (config [llm] backend):
  api         Anthropic API through the official SDK (ANTHROPIC_API_KEY in .env). Default.
  claude-cli  Claude Code in headless mode (`claude -p`), for anyone on a Claude Max plan without an API key.
"""
import json
import shutil
import subprocess
from typing import Literal

from pydantic import BaseModel

from . import config

STYLE = "Write plain, short English. Never use em dashes."


class Person(BaseModel):
    name: str
    email: str


class Fix(BaseModel):
    heard: str
    right: str


class Item(BaseModel):
    owner_name: str
    owner_email: str
    task: str
    due: str
    due_text: str
    evidence: str
    same_as_open_item: int


class Extraction(BaseModel):
    title: str
    summary: list[str]
    decisions: list[str]
    attendees: list[Person]
    fixes: list[Fix]
    items: list[Item]


class ItemUpdate(BaseModel):
    item_id: int
    status: Literal["done", "in_progress", "blocked", "not_started", "reassigned", "dropped", "no_update"]
    eta: str
    eta_text: str
    blocker: str
    new_owner_email: str
    note: str


class ReplyReading(BaseModel):
    updates: list[ItemUpdate]
    question_for_me: str


class LLMError(RuntimeError):
    pass


def _api_client():
    import anthropic
    return anthropic.Anthropic()


def structured(model_cls, system, prompt, effort="high"):
    cfg = config.CFG["llm"]
    if cfg["backend"] == "claude-cli":
        return _cli(model_cls, system, prompt, cfg["cli_model"])
    r = _api_client().beta.messages.parse(
        model=cfg["model"],
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_format=model_cls,
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if a safety check declines, the API retries on a fallback model in the same call
    )
    if r.stop_reason == "refusal":
        raise LLMError("Claude declined this request.")
    if r.parsed_output is None:
        raise LLMError(f"No structured answer (stop_reason={r.stop_reason}).")
    return r.parsed_output


def text(system, prompt, effort="medium"):
    cfg = config.CFG["llm"]
    if cfg["backend"] == "claude-cli":
        return _cli(None, system, prompt, cfg["cli_model"])
    r = _api_client().beta.messages.create(
        model=cfg["model"], max_tokens=4000, system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    )
    if r.stop_reason == "refusal":
        raise LLMError("Claude declined this request.")
    return "".join(b.text for b in r.content if b.type == "text").strip()


def _cli(model_cls, system, prompt, model):
    claude = shutil.which("claude")
    if not claude:
        raise LLMError("[llm] backend is claude-cli but `claude` is not on PATH.")
    cmd = [claude, "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--permission-mode", "dontAsk"]
    if model_cls:
        cmd += ["--output-format", "json", "--json-schema", json.dumps(model_cls.model_json_schema())]
    r = subprocess.run(cmd, input=f"{system}\n\n{prompt}", capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise LLMError(f"claude exited {r.returncode}: {(r.stderr or r.stdout)[-300:]}")
    if not model_cls:
        return r.stdout.strip()
    wrap = json.loads(r.stdout)
    data = wrap.get("structured_output")
    if data is None:
        t = wrap.get("result", "")
        data = json.loads(t[t.index("{"): t.rindex("}") + 1])
    return model_cls.model_validate(data)


# ---------- the three jobs ----------

def extract(transcript, title, date, attendees, directory, terms, memory):
    me = config.CFG["owner"]
    system = f"""You are the chief of staff for {me['name']} <{me['email']}>. You turn one meeting into a short record and the action items that need chasing.
The transcript is speech-to-text, often Hinglish, and misspells names and terms. Use the DIRECTORY and GLOSSARY to fix them, and list every fix you make.
An action item is a concrete commitment: someone said they will do something, or {me['name']} asked someone to do something. Skip ideas, open discussion and things already done.
Owner: match to a DIRECTORY person and copy their email exactly. If the owner is not in the directory, give the name and leave owner_email empty. Never invent an email. If nobody owns it, the owner is {me['name']}.
Due: turn spoken dates into YYYY-MM-DD using the meeting date, and keep the words in due_text. No date said: leave due empty.
Evidence: a short quote or close paraphrase of what was said.
If an item repeats one listed under ALREADY OPEN, set same_as_open_item to that number, otherwise 0.
Attendees: the people who were in the meeting, from the given list and the transcript, matched to the directory.
Title: keep the given title if there is one, else write a short one. Summary: 3 to 6 bullets. {STYLE}"""
    prompt = f"""MEETING: {title or '(no title)'} on {date}
GIVEN ATTENDEES: {', '.join(attendees) or '(not given)'}

DIRECTORY
{directory or '(empty)'}

GLOSSARY
{terms or '(empty)'}

ALREADY OPEN (from earlier meetings)
{memory}

TRANSCRIPT
{transcript}"""
    return structured(Extraction, system, prompt, effort="high")


def read_reply(reply, sender, items, today, directory):
    me = config.CFG["owner"]
    system = f"""You read one email reply to {me['name']}'s follow-up about action items and decide what changed for each item.
Today is {today:%A %d %B %Y}. Resolve any promised date to YYYY-MM-DD in eta, and keep the words in eta_text.
"will come back in 2-3 days" means in_progress with eta at the upper end (today + 3 days). "by Friday" means the coming Friday.
done: they say it is done or sent (a link counts). blocked: they are waiting on someone or something; say on what in blocker.
reassigned: someone else is now doing it; put that person's email from the DIRECTORY in new_owner_email if you can match them.
dropped: they say it will not happen. not_started: they have not begun and gave no date. no_update: the reply says nothing about that item.
Only use item numbers from the list. note: one short line for the log. question_for_me: anything they asked {me['name']}, else empty. {STYLE}"""
    lines = "\n".join(f"#{i['id']} | {i['task']} | due {i['due'] or '-'} | status {i['status']}" for i in items)
    prompt = f"FROM: {sender}\n\nTHEIR OPEN ITEMS\n{lines}\n\nDIRECTORY\n{directory}\n\nREPLY\n{reply}"
    return structured(ReplyReading, system, prompt, effort="medium")


def answer(question, context):
    me = config.CFG["owner"]
    system = f"""You are {me['name']}'s follow-up agent. Answer from the data below only: meetings, action items, owners, dates and replies.
Refer to items as #12. Lead with what is late or blocked. If the data does not say, say so. {STYLE}"""
    return text(system, f"{context}\n\nQUESTION: {question}", effort="medium")
