"use strict";
/* Followthrough app. Data: GET /api/state. Every write is a POST with the X-FT header. */
const S = { d: null, tab: "today", open: null, edit: null };
const $ = (id) => document.getElementById(id);
const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
const btn = (txt, cls, fn) => { const b = el("button", "b " + (cls || ""), txt); b.type = "button"; b.onclick = fn; return b; };
const post = (url, body, form) => fetch(url, { method: "POST", headers: form ? { "X-FT": "1" } : { "X-FT": "1", "Content-Type": "application/json" }, body: form || JSON.stringify(body || {}) })
  .then(async (r) => { const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.detail || j.error || r.status); return j; });
const fmt = (iso) => { if (!iso) return ""; const d = new Date(iso.slice(0, 10) + "T00:00:00"); return isNaN(d) ? iso : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }); };
function toast(t) { const x = $("toast"); x.textContent = t; x.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (x.hidden = true), 3200); }
const OPEN = new Set(["open", "in_progress", "blocked"]);
const BUSY = new Set(["queued", "transcribing", "extracting"]);
const slipping = (i) => OPEN.has(i.status) && i.nudges >= S.d.max_nudges;
const late = (i) => OPEN.has(i.status) && (i.eta || i.due) && (i.eta || i.due) < S.d.today;

async function refresh() {
  S.last = Date.now();
  try { S.d = await fetch("/api/state", { cache: "no-store" }).then((r) => r.json()); } catch (e) { $("view").replaceChildren(el("div", "empty", "The Followthrough server is not running. Start it with: ft serve")); return; }
  render();
}
function render() {
  const d = S.d;
  $("mode").textContent = d.mail.backend === "gmail" ? (d.mail.mode === "auto" ? "Gmail, follow-ups automatic" : "Gmail, you approve every mail") : "Dry run: nothing is sent";
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.t === S.tab)));
  const v = $("view"); v.replaceChildren();
  ({ today, people, meetings })[S.tab](v);
}
function section(v, title, rows, make, empty) {
  if (!rows.length && !empty) return;
  const s = el("section", "sec"), h = el("div", "sec-h"); h.append(el("span", null, title), el("span", "c", String(rows.length))); s.append(h);
  if (!rows.length) s.append(el("div", "empty", empty));
  rows.forEach((r) => s.append(make(r)));
  v.append(s);
}

/* ---------- Today ---------- */
function today(v) {
  const d = S.d, open = d.items.filter((i) => OPEN.has(i.status));
  const mails = d.mails.filter((m) => ["pending", "failed"].includes(m.status));
  v.append(el("h1", null, "Today"));
  const sub = el("div", "sub");
  sub.append(`${mails.length} waiting for your OK, ${open.filter(slipping).length} slipping, ${open.filter((i) => i.status === "blocked").length} blocked. `,
    d.last_tick ? `Last checked ${new Date(d.last_tick).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}. ` : "");
  sub.append(btn("Check replies now", "txt", async () => { const r = await post("/api/tick"); toast(`${r.replies} replies read, ${r.drafted} follow-ups drafted`); refresh(); }));
  v.append(sub);
  if (d.last_error) v.append(el("div", "err", "Last problem: " + d.last_error));
  liveCards(v, d.calendar);
  section(v, "Processing", d.meetings.filter((m) => BUSY.has(m.status) || m.status === "failed"), meetingStatus);
  section(v, "Waiting for your OK", mails, mailCard, "Nothing to approve. New recaps and follow-ups land here.");
  section(v, "Slipping: no reply after reminders", open.filter(slipping), itemRow);
  section(v, "Blocked", open.filter((i) => i.status === "blocked"), itemRow);
  section(v, "Late", open.filter((i) => late(i) && !slipping(i) && i.status !== "blocked"), itemRow);
  section(v, "Due or promised today", open.filter((i) => (i.eta || i.due) === d.today), itemRow);
  section(v, "Nobody is chasing these: add an email", open.filter((i) => !i.owner_email), itemRow);
}
const hm = (iso) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
function liveCards(v, c) {
  if (!c || !c.on && !c.next && !(c.ended || []).length) return;
  const names = (e) => e.attendees.map((a) => a.split("@")[0]).join(", ");
  const card = (e, when, cls, note, acts) => {
    const r = el("div", "live"); r.append(el("div", "when " + (cls || ""), when));
    const mid = el("div"); mid.append(el("div", "t", e.title), el("div", "m", [names(e), note].filter(Boolean).join("  ·  "))); r.append(mid, el("span", "sp"));
    acts.forEach((a) => r.append(a)); v.append(r);
  };
  const prefill = (e) => { $("rec-title").value = e.title; $("rec-people").value = e.attendees.join(", "); $("rec-cal").value = e.id; $("n-title").value = e.title; $("n-people").value = e.attendees.join(", "); $("n-cal").value = e.id; };
  if (c.on) card(c.on, "Now", "now", `${hm(c.on.start)} to ${hm(c.on.end)}`, [btn("Record this meeting", "pri", () => { prefill(c.on); $("rec").showModal(); })]);
  (c.ended || []).forEach((e) => card(e, "Ended " + hm(e.end), "", S.d.wispr ? "Nothing from Wispr Flow yet. Paste notes if you have them." : "Nothing captured. Paste your notes.",
    [btn("Add notes", "", () => { prefill(e); $("notes").showModal(); }), btn("Nothing to chase", "txt", async () => { await post(`/api/calendar/${encodeURIComponent(e.id)}/dismiss`); refresh(); })]));
  if (c.next) card(c.next, "Next " + hm(c.next.start), "", "From your calendar. Record starts with the title and people filled in.", [btn("Record", "", () => { prefill(c.next); $("rec").showModal(); })]);
}
function meetingStatus(m) {
  const c = el("div", "card"), h = el("div", "card-h");
  h.append(el("span", "k", m.title || "New meeting"), el("span", null, fmt(m.date)), el("span", "sp"),
    el("span", "pill" + (m.status === "failed" ? " bad" : ""), { queued: "Queued", transcribing: "Transcribing with Sarvam", extracting: "Finding action items", failed: "Failed" }[m.status] || m.status));
  c.append(h);
  if (m.error) { c.append(el("div", "err", m.error)); const r = el("div", "row"); r.append(btn("Try again", "", async () => { await post(`/api/meetings/${m.id}/retry`); refresh(); })); c.append(r); }
  return c;
}
function mailCard(m) {
  const c = el("div", "card"), h = el("div", "card-h"), editing = S.edit === m.id;
  h.append(el("span", "k", { recap: "Recap to the meeting", nudge: "Follow-up", digest: "Your digest" }[m.kind] || m.kind), el("span", null, "to " + (m.to_addr || "nobody yet")), el("span", "sp"));
  if (m.thread_id) h.append(el("span", "pill", "in the same thread"));
  c.append(h);
  if (editing) {
    const f = (k, v, multi) => { const i = el(multi ? "textarea" : "input"); i.value = v || ""; i.dataset.k = k; c.append(i); };
    f("to_addr", m.to_addr); f("subject", m.subject); f("body", m.body, true);
  } else { c.append(el("div", "k", m.subject)); c.append(el("div", "mailbody", m.body)); }
  if (m.error) c.append(el("div", "err", m.error));
  const r = el("div", "row");
  const edits = () => { const o = {}; c.querySelectorAll("[data-k]").forEach((i) => (o[i.dataset.k] = i.value)); return o; };
  r.append(btn(S.d.mail.backend === "gmail" ? "Approve and send" : "Approve", "pri", async () => {
    const j = await post(`/api/mails/${m.id}/approve`, editing ? edits() : {}); S.edit = null;
    toast(j.ok ? (S.d.mail.backend === "gmail" ? "Sent." : "Approved. Dry run: saved to data/outbox.") : "Not sent: " + j.error); refresh(); }));
  r.append(btn(editing ? "Cancel edit" : "Edit", "", () => { S.edit = editing ? null : m.id; render(); }));
  r.append(el("span", "sp"));
  r.append(btn("Skip", "txt", async () => { await post(`/api/mails/${m.id}/skip`); toast("Skipped. It will ask again in a couple of working days."); refresh(); }));
  c.append(r);
  c.append(el("div", "cap", m.kind === "recap" ? "After this goes out, each owner gets a check-in on their date, and every few working days while it stays open."
    : "Replies are read automatically: \"done\", \"by Friday\" or \"2-3 days\" sets the next check."));
  return c;
}
function itemRow(i, opts = {}) {
  const r = el("div", "item");
  r.append(el("span", "dot " + (slipping(i) ? "slipping" : i.status)));
  const mid = el("div");
  mid.append(el("div", "t", i.task));
  const bits = [];
  if (!opts.noOwner) bits.push(i.owner_name || "Unassigned");
  if (i.eta) bits.push("promised " + fmt(i.eta)); else if (i.due) bits.push("due " + fmt(i.due));
  if (OPEN.has(i.status) && i.next_check) bits.push("next check " + fmt(i.next_check));
  if (i.nudges) bits.push(`${i.nudges} reminder${i.nudges > 1 ? "s" : ""}`);
  if (!opts.noMeeting) bits.push(i.meeting_title);
  mid.append(el("div", "m", bits.join("  ·  ")));
  if (i.blocker) mid.append(el("div", "q", "Blocked on: " + i.blocker));
  if (i.last_reply) mid.append(el("div", "q", "“" + i.last_reply.slice(0, 220) + "”"));
  if (!i.owner_email && OPEN.has(i.status)) {
    const inp = el("input"); inp.placeholder = `Email for ${i.owner_name || "the owner"}`; inp.style.cssText = "margin-top:6px;width:100%;background:var(--card2);border:1px solid var(--line);border-radius:8px;padding:6px 9px";
    inp.onkeydown = async (e) => { if (e.key === "Enter" && inp.value.includes("@")) { await post(`/api/items/${i.id}`, { owner_email: inp.value, next_check: S.d.today }); toast("Saved. It will be chased."); refresh(); } };
    mid.append(inp);
  }
  r.append(mid);
  const a = el("div", "r");
  if (OPEN.has(i.status)) {
    a.append(btn("Done", "txt", async () => { await post(`/api/items/${i.id}`, { status: "done" }); toast(`#${i.id} done.`); refresh(); }));
    a.append(btn("Drop", "txt", async () => { await post(`/api/items/${i.id}`, { status: "dropped" }); toast(`#${i.id} dropped.`); refresh(); }));
  } else a.append(el("span", "pill", i.status));
  r.append(a);
  return r;
}

/* ---------- People ---------- */
function people(v) {
  const open = S.d.items.filter((i) => OPEN.has(i.status)), by = new Map();
  open.forEach((i) => { const k = i.owner_name || "Unassigned"; if (!by.has(k)) by.set(k, []); by.get(k).push(i); });
  v.append(el("h1", null, "People"), el("div", "sub", `${open.length} open items across ${by.size} people. Most late first.`));
  [...by.entries()].sort((a, b) => b[1].filter(late).length - a[1].filter(late).length || b[1].length - a[1].length).forEach(([name, its]) => {
    const p = el("div", "person"), h = el("h3", null, name);
    const l = its.filter(late).length; h.append(el("small", null, `${its.length} open` + (l ? `, ${l} late` : "")));
    p.append(h); its.forEach((i) => p.append(itemRow(i, { noOwner: true }))); v.append(p);
  });
  if (!by.size) v.append(el("div", "empty", "Nothing open. Record a meeting to start."));
}

/* ---------- Meetings ---------- */
function meetings(v) {
  v.append(el("h1", null, "Meetings"), el("div", "sub", "Every meeting and what came out of it. Click one to open it."));
  if (!S.d.meetings.length) v.append(el("div", "empty", "No meetings yet. Press Record, or Add notes."));
  S.d.meetings.forEach((m) => {
    const box = el("div", "mtg"), its = S.d.items.filter((i) => i.meeting_id === m.id);
    const t = el("div"); t.append(el("b", null, m.title || "Untitled"), " ", el("span", "pill", m.status));
    box.append(t, el("div", "m", `${fmt(m.date)}  ·  ${m.source}  ·  ${its.length} items  ·  ${(m.attendees || []).map((a) => a.name).join(", ")}`));
    box.onclick = () => { S.open = S.open === m.id ? null : m.id; render(); };
    if (S.open === m.id) {
      const ul = el("ul"); (m.summary || []).forEach((s) => ul.append(el("li", null, s))); box.append(ul);
      if ((m.decisions || []).length) { box.append(el("div", "m", "Decided")); const d = el("ul"); m.decisions.forEach((s) => d.append(el("li", null, s))); box.append(d); }
      if ((m.fixes || []).length) box.append(el("div", "m", "Names fixed: " + m.fixes.map((f) => `${f.heard} to ${f.right}`).join(", ")));
      its.forEach((i) => box.append(itemRow(i, { noMeeting: true })));
      const r = el("div", "row"); r.append(btn("Draft the recap again", "", async (e) => { e.stopPropagation(); await post(`/api/meetings/${m.id}/recap`); S.tab = "today"; toast("Recap is in Today, waiting for your OK."); refresh(); }));
      box.append(r);
    }
    v.append(box);
  });
}

/* ---------- Ask or command (typed or spoken) ---------- */
function showResult(r) {
  const a = $("answer"); a.hidden = false; a.replaceChildren();
  if (r.said) a.append(el("div", "said", "You said: " + r.said));
  a.append(el("div", null, r.answer || r.did || "Done."));
  if (r.did) { toast(r.did); refresh(); }
}
$("ask-form").onsubmit = async (e) => {
  e.preventDefault(); const q = $("ask").value.trim(); if (!q) return;
  const a = $("answer"); a.hidden = false; a.textContent = "Thinking..."; $("ask").value = "";
  try { showResult(await post("/api/command", { text: q })); } catch (err) { a.textContent = "Could not do that: " + err.message; }
};

/* Voice: hold the mic (or click to start and stop). Sarvam hears it on the server; if there is no Sarvam key the
   browser's own speech recognition is used and the words go through the same command path. */
const V = { mr: null, chunks: [], stream: null, sr: null, t: 0 };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
async function voiceStart() {
  if (V.mr || V.sr) return;
  $("mic").classList.add("on"); const a = $("answer"); a.hidden = false; a.textContent = "Listening...";
  if (!S.d.voice) { a.textContent = "Voice is off in config.toml ([voice] enabled)."; $("mic").classList.remove("on"); return; }
  try {
    V.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    V.chunks = []; V.mr = new MediaRecorder(V.stream, { mimeType: "audio/webm;codecs=opus" });
    V.mr.ondataavailable = (e) => e.data.size && V.chunks.push(e.data);
    V.mr.start(250);
  } catch (err) { a.textContent = "Mic not available: " + err.message; $("mic").classList.remove("on"); }
}
async function voiceStop() {
  if (!V.mr) return;
  const done = new Promise((res) => (V.mr.onstop = res)); V.mr.stop(); await done;
  V.stream.getTracks().forEach((t) => t.stop()); const blob = new Blob(V.chunks, { type: "audio/webm" }); V.mr = null;
  $("mic").classList.remove("on"); $("mic").classList.add("busy"); $("answer").textContent = "Heard you. Working on it...";
  try {
    const fd = new FormData(); fd.append("file", blob, "cmd.webm");
    let r = await post("/api/voice", null, fd);
    if (!r.said && /SARVAM_API_KEY/.test(r.answer || "") && SR) r = await browserSpeech();
    showResult(r);
  } catch (err) { $("answer").textContent = "Could not do that: " + err.message; }
  $("mic").classList.remove("busy");
}
function browserSpeech() {  // no Sarvam key: Chrome's own recogniser, Indian English
  return new Promise((res) => {
    const sr = new SR(); sr.lang = "en-IN"; sr.interimResults = false; V.sr = sr;
    $("answer").textContent = "No Sarvam key, so Chrome is listening instead. Say it again now.";
    $("mic").classList.add("on");
    sr.onresult = async (e) => { const t = e.results[0][0].transcript; $("answer").textContent = "Working on: " + t; res(await post("/api/command", { text: t }).catch((err) => ({ said: t, answer: err.message }))); };
    sr.onerror = (e) => res({ said: "", answer: "Chrome could not hear: " + e.error });
    sr.onend = () => { V.sr = null; $("mic").classList.remove("on"); };
    sr.start();
  });
}
$("mic").onpointerdown = (e) => { e.preventDefault(); if (V.mr) return voiceStop(); V.t = Date.now(); voiceStart(); };  // tap: start, tap again: stop
$("mic").onpointerup = (e) => { e.preventDefault(); if (V.mr && Date.now() - V.t > 400) voiceStop(); };  // hold: talk, release: done
document.addEventListener("keydown", (e) => { if (e.code === "Space" && e.altKey && !V.mr) { e.preventDefault(); voiceStart(); } });
document.addEventListener("keyup", (e) => { if (e.code === "Space" && V.mr && e.altKey) { e.preventDefault(); voiceStop(); } });

/* ---------- Record (mic, plus a browser tab's sound for online meetings) ---------- */
const R = { mr: null, chunks: [], streams: [], ctx: null, t0: 0, timer: 0 };
$("rec-btn").onclick = () => $("rec").showModal();
$("rec-go").onclick = async () => {
  if (R.mr) return stopRec(false);
  try {
    const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    R.streams = [mic]; R.ctx = new AudioContext(); const dest = R.ctx.createMediaStreamDestination();
    R.ctx.createMediaStreamSource(mic).connect(dest);
    if ($("tab-audio").checked) {
      const tab = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
      R.streams.push(tab);
      if (tab.getAudioTracks().length) R.ctx.createMediaStreamSource(new MediaStream(tab.getAudioTracks())).connect(dest);
      else toast("That tab shared no sound. Tick 'Share tab audio' when Chrome asks.");
    }
    const an = R.ctx.createAnalyser(); an.fftSize = 512; R.ctx.createMediaStreamSource(dest.stream).connect(an);
    const buf = new Uint8Array(an.fftSize);
    R.chunks = []; R.mr = new MediaRecorder(dest.stream, { mimeType: "audio/webm;codecs=opus" });
    R.mr.ondataavailable = (e) => e.data.size && R.chunks.push(e.data);
    R.mr.start(1000); R.t0 = Date.now();
    $("rec-go").classList.add("on"); $("rec-save").disabled = false; document.querySelector("#rec [data-close]").disabled = true;
    $("rec-hint").textContent = "Recording. Keep this window open.";
    R.timer = setInterval(() => {
      const s = Math.floor((Date.now() - R.t0) / 1000); $("timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
      an.getByteTimeDomainData(buf); let peak = 0; buf.forEach((x) => (peak = Math.max(peak, Math.abs(x - 128)))); $("level").style.transform = `scaleX(${Math.min(1, peak / 64)})`;
    }, 120);
  } catch (err) { toast("Could not start recording: " + err.message); }
};
$("rec-save").onclick = () => stopRec(true);
async function stopRec(upload) {
  if (!R.mr) return;
  const done = new Promise((res) => (R.mr.onstop = res)); R.mr.stop(); await done;
  clearInterval(R.timer); R.streams.forEach((s) => s.getTracks().forEach((t) => t.stop())); R.ctx.close();
  const blob = new Blob(R.chunks, { type: "audio/webm" }); R.mr = null;
  $("rec-go").classList.remove("on"); document.querySelector("#rec [data-close]").disabled = false; $("rec-save").disabled = true;
  $("rec-hint").textContent = "Mic only. Tick below to also capture a Google Meet or Zoom tab."; $("timer").textContent = "00:00";
  if (!upload) return;
  const fd = new FormData(); fd.append("file", blob, "meeting.webm"); fd.append("title", $("rec-title").value); fd.append("attendees", $("rec-people").value); fd.append("calendar_id", $("rec-cal").value); $("rec-cal").value = "";
  $("rec").close(); toast("Uploading. Transcribing with Sarvam next.");
  try { await post("/api/meetings/audio", null, fd); S.tab = "today"; refresh(); } catch (err) { toast("Upload failed: " + err.message); }
}

/* ---------- Notes ---------- */
$("notes-btn").onclick = () => $("notes").showModal();
$("n-save").onclick = async () => {
  try { await post("/api/meetings/notes", { title: $("n-title").value, attendees: $("n-people").value, text: $("n-text").value, calendar_id: $("n-cal").value });
    $("notes").close(); $("n-text").value = ""; $("n-cal").value = ""; S.tab = "today"; toast("Finding the action items."); refresh(); } catch (err) { toast(err.message); }
};
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => b.closest("dialog").close()));
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => { S.tab = b.dataset.t; render(); }));
refresh();
setInterval(() => {  // every 5 s while a meeting is processing, else every 30 s; never while you are typing
  const busy = S.d && S.d.meetings.some((m) => BUSY.has(m.status)), a = document.activeElement;
  const typing = a && $("view").contains(a) && /INPUT|TEXTAREA/.test(a.tagName);
  if (!document.hidden && !S.edit && !typing && (busy || Date.now() - (S.last || 0) > 30000)) refresh();
}, 5000);
