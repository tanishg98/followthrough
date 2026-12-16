"""The app: record a meeting, approve mails, see who owes what, ask questions. http://localhost:4840

Listens on this machine only. Every write needs the X-FT header and a localhost Host, so another website open in
your browser cannot approve or send anything through it.
"""
import json
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from . import config, db, engine, llm, pipeline

STATIC = Path(__file__).parent / "static"
LOOP = True
app = FastAPI(title="Followthrough", docs_url=None, redoc_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = (request.headers.get("host") or "").split(":")[0]
    if host not in ("localhost", "127.0.0.1"):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if request.method != "GET" and request.headers.get("x-ft") != "1":
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return await call_next(request)


@app.on_event("startup")
def start_loop():
    if LOOP:
        threading.Thread(target=_loop, daemon=True).start()


def _loop():
    while True:
        try:
            engine.tick()
        except Exception as e:
            db.put("last_error", f"{type(e).__name__}: {e}"[:300])
        time.sleep(15 * 60)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/static/{name}")
def static(name: str):
    f = (STATIC / name).resolve()
    if f.parent != STATIC.resolve() or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f)


@app.get("/api/state")
def state():
    items = db.q("""select i.*, m.title as meeting_title, m.date as meeting_date from items i
                    join meetings m on m.id = i.meeting_id order by i.id desc limit 500""")
    for i in items:
        i["history"] = json.loads(i["history"] or "[]")
    meetings = db.q("select id, title, date, source, status, error, summary, decisions, fixes, attendees from meetings order by date desc, id desc limit 100")
    for m in meetings:
        for k in ("summary", "decisions", "fixes", "attendees"):
            m[k] = json.loads(m[k] or "[]")
    mails = db.q("select * from mails where status in ('pending', 'failed') or sent_at > date('now', '-2 day') order by id desc limit 100")
    for m in mails:
        m["item_ids"] = json.loads(m["item_ids"] or "[]")
    return {"items": items, "meetings": meetings, "mails": mails, "me": config.CFG["owner"],
            "mail": {k: config.CFG["mail"][k] for k in ("mode", "backend")}, "max_nudges": config.CFG["chase"]["max_nudges"],
            "last_tick": db.get("last_tick"), "last_error": db.get("last_error"), "today": config.today().isoformat()}


@app.post("/api/meetings/audio")
async def add_audio(file: UploadFile = File(...), title: str = Form(""), attendees: str = Form(""), date: str = Form("")):
    suffix = Path(file.filename or "rec.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(await file.read())
    mid = pipeline.new_meeting(title, date or None, attendees.split(","), audio=Path(tmp.name))
    Path(tmp.name).unlink(missing_ok=True)
    pipeline.process_async(mid)
    return {"id": mid}


@app.post("/api/meetings/notes")
async def add_notes(request: Request):
    b = await request.json()
    if not (b.get("text") or "").strip():
        raise HTTPException(400, "Paste the notes or transcript first.")
    mid = pipeline.new_meeting(b.get("title", ""), b.get("date") or None, (b.get("attendees") or "").split(","),
                               transcript=b["text"], source="notes")
    pipeline.process_async(mid)
    return {"id": mid}


@app.post("/api/meetings/{mid}/retry")
def retry(mid: int):
    pipeline.process_async(mid)
    return {"ok": True}


@app.post("/api/meetings/{mid}/recap")
def recap(mid: int):
    return {"mail_id": pipeline.draft_recap(mid)}


@app.post("/api/items/{iid}")
async def edit_item(iid: int, request: Request):
    engine.set_item(iid, **(await request.json()))
    return {"ok": True}


@app.post("/api/mails/{mail_id}/approve")
async def approve(mail_id: int, request: Request):
    ok = engine.approve(mail_id, await request.json())
    m = db.one("select status, error from mails where id = ?", (mail_id,))
    return {"ok": ok, "status": m["status"], "error": m["error"]}


@app.post("/api/mails/{mail_id}/skip")
def skip(mail_id: int):
    engine.skip(mail_id)
    return {"ok": True}


@app.post("/api/tick")
def tick():
    return engine.tick()


@app.post("/api/ask")
async def ask(request: Request):
    qn = ((await request.json()).get("q") or "").strip()[:2000]
    if not qn:
        raise HTTPException(400, "Ask something.")
    try:
        return {"answer": llm.answer(qn, engine.context())}
    except Exception as e:
        return {"answer": f"I could not answer that: {e}"}
