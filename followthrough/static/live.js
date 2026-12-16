"use strict";
/* Followthrough Live: one meeting becoming done work, as a five-step story that loops. For showing people how it works.
   Read-only: the Approve button here is an animation and never calls the API. Numbers at the bottom are real. */
const HEAD = ["Your recorder or Wispr Flow takes the meeting.", "Every promise gets an owner, an email and a date.",
  "One recap mail. Nothing leaves without your OK.", "It follows up on their date, and reads the reply.", "Your digest: what slipped, what is blocked, what got done."];
const STORY = [{
  title: "Q3 growth review", date: "Tue 16 Dec", src: "Wispr Flow, live transcript",
  lines: ["Asha: AK, where are the cohort numbers, I asked last week.", "Akshay: Haan, data team ne kal diya. I will clean it up and share by Friday.", "Asha: Friday pakka. Priya, the board finance pack?"],
  item: { owner: "Akshay Kulkarni", email: "akshay@yourcompany.com", task: "Clean up the Q3 cohort numbers and share them", due: "Fri 18 Dec", quote: "I will clean it up and share by Friday" },
  recap: { to: "akshay, priya", text: "Hi all,\nHere is what each of us picked up in \"Q3 growth review\".\n\nAkshay Kulkarni\n- Clean up the Q3 cohort numbers and share them (by Fri 18 Dec)\n\nPriya Sharma\n- Send the draft board finance pack (by Wed 23 Dec)" },
  chase: [["out", "Fri 18 Dec, 10:02", "Hi Akshay, quick check on the Q3 cohort numbers you said you would share by today."],
    ["in", "Akshay, 11:40", "Data was messy, will share in 2-3 days."], ["note", "", "Read it: in progress. Next check Mon 21 Dec. No reminder till then."]],
  done: [["done", "Q3 cohort numbers shared", "Akshay, Mon 21 Dec, link in the thread"], ["blocked", "Pricing page to legal", "Akshay: waiting on legal, revert by Thu"], ["slip", "Board finance pack", "Priya, 3 reminders, no reply: slipping"]],
}, {
  title: "Vendor onboarding sync", date: "Thu 11 Dec", src: "Recorded in the app, Sarvam transcript",
  lines: ["Asha: Rohit, the contract draft, when?", "Rohit: Legal has it, I will circulate the clean copy Monday.", "Asha: And Priya shares the payment terms with him."],
  item: { owner: "Rohit Verma", email: "rohit@yourcompany.com", task: "Circulate the clean vendor contract", due: "Mon 15 Dec", quote: "I will circulate the clean copy Monday" },
  recap: { to: "rohit, priya", text: "Hi all,\nHere is what each of us picked up in \"Vendor onboarding sync\".\n\nRohit Verma\n- Circulate the clean vendor contract (by Mon 15 Dec)\n\nPriya Sharma\n- Share the payment terms with Rohit (by Fri 12 Dec)" },
  chase: [["out", "Mon 15 Dec, 10:00", "Hi Rohit, checking on the clean vendor contract you said you would circulate today."],
    ["in", "Rohit, 10:25", "Sent, link below."], ["note", "", "Read it: done. Closed, no more reminders."]],
  done: [["done", "Clean vendor contract circulated", "Rohit, Mon 15 Dec"], ["done", "Payment terms shared", "Priya, Fri 12 Dec"], ["blocked", "Vendor bank verification", "Priya: waiting on the bank"]],
}];
const $ = (id) => document.getElementById(id);
const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
let si = 0;

function setStage(i) {
  document.querySelectorAll(".stage").forEach((s) => { const k = +s.dataset.i; s.classList.toggle("now", k === i); s.classList.toggle("past", k < i); });
  $("fill").style.transform = `scaleX(${i / 4})`;
  const h = $("headline"); h.classList.add("out");
  setTimeout(() => { h.textContent = HEAD[i]; h.classList.remove("out"); }, calm ? 0 : 280);
}
const sub = (t) => ($("sub").textContent = t);
const replay = (n) => { n.style.animation = "none"; void n.offsetWidth; n.style.animation = ""; };

async function play(s) {
  // 1 Listen
  setStage(0); sub(`${s.title}, ${s.date}`);
  $("l-src").textContent = s.src;
  const L = $("l-lines"); L.replaceChildren();
  for (const line of s.lines) { L.append(el("div", null, line)); await sleep(700); }
  await sleep(900);
  // 2 Find
  setStage(1); sub("Names are matched to your people list, so the mail goes to the right person. Nothing is guessed.");
  $("p-src").textContent = "Found in the transcript";
  $("p-task").textContent = s.item.task; replay($("p-task"));
  const T = $("p-tags"); T.replaceChildren();
  [[s.item.owner, true], [s.item.email, false], ["Due " + s.item.due, false]].forEach(([t, me]) => T.append(el("span", me ? "me" : null, t)));
  $("p-quote").textContent = "“" + s.item.quote + "”"; replay($("p-quote"));
  await sleep(2600);
  // 3 Your OK
  setStage(2); sub("Approve sends exactly the text you see. Edit it first if you like.");
  const B = $("o-btn"); B.className = "ok"; B.textContent = "Approve";
  $("o-src").textContent = "Recap mail to " + s.recap.to;
  $("o-draft").textContent = s.recap.text; replay($("o-draft"));
  await sleep(1700); B.classList.add("press"); await sleep(160); B.classList.remove("press"); B.classList.add("yes"); B.textContent = "Approved";
  await sleep(1000);
  // 4 Chase
  setStage(3); sub("One mail per person per meeting, working hours only. “2-3 days” moves the next check. After 3 silent reminders it stops and tells you.");
  $("c-src").textContent = "Same email thread";
  const C = $("c-thread"); C.replaceChildren();
  for (const [kind, who, text] of s.chase) {
    const b = el("div", "msg " + kind); if (who) b.append(el("small", null, who)); b.append(el("span", null, text)); C.append(b); await sleep(kind === "note" ? 500 : 1100);
  }
  await sleep(1900);
  // 5 Done
  setStage(4); sub("One mail to you at 9:00. Escalation stays yours to make.");
  const DL = $("d-list"); DL.replaceChildren();
  for (const [kind, text, meta] of s.done) { const li = el("li", kind), sp = el("span"); sp.append(text, el("small", null, meta)); li.append(sp); DL.append(li); await sleep(450); }
  await sleep(2800);
}

async function stats(first) {
  let d = null;  // ?demo shows sample numbers, for screenshots
  if (!location.search.includes("demo")) try { d = await fetch("/api/state", { cache: "no-store" }).then((r) => r.json()); } catch (e) {}
  const open = (d ? d.items : []).filter((i) => ["open", "in_progress", "blocked"].includes(i.status));
  const items = d ? [[d.meetings.length, "Meetings"], [d.items.length, "Promises found"], [new Set(d.items.map((i) => i.owner_email)).size, "People chased"],
    [d.items.filter((i) => i.status === "done").length, "Done"], [open.filter((i) => i.status === "blocked").length, "Blocked"]]
    : [[12, "Meetings"], [41, "Promises found"], [9, "People chased"], [27, "Done"], [2, "Blocked"]];
  const S = $("stats"); S.replaceChildren();
  items.forEach(([n, l]) => {
    const x = el("div", "stat"), b = el("b", null, first && !calm ? "0" : String(n)); x.append(b, el("span", null, l)); S.append(x);
    if (first && !calm) { const t0 = performance.now(); const step = (t) => { const k = Math.min(1, (t - t0) / 1200); b.textContent = String(Math.round(n * (1 - Math.pow(1 - k, 3)))); if (k < 1) requestAnimationFrame(step); }; requestAnimationFrame(step); }
  });
}
async function loop() {
  await stats(true);
  for (;;) { await play(STORY[si++ % STORY.length]); if (si % STORY.length === 0) stats(false); }
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") location.href = "/"; });
loop();
