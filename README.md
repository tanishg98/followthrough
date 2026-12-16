# Followthrough

Meetings end with "I'll send it by Friday" and then nothing happens, because nobody chases. Followthrough is the
chaser. It records the meeting, understands it with your own brain (people, teams, terms), mails everyone what they
picked up, then follows up with each owner on their date and keeps going until it is done. Replies like "done",
"by Friday", "2-3 days" or "blocked on finance" are read automatically and set the next check. Every morning you
get one digest: what slipped, what is blocked, what is due, and what got done.

![Followthrough: approve the recap, read replies, see who is blocked](docs/demo.gif)

## Who it is for

Anyone who runs a lot of meetings, hands out a lot of asks, and has no time to chase them.

- **Record** in the app (mic, plus the sound of a Google Meet or Zoom tab), or paste notes from Wispr Flow, Granola or anywhere.
- **Sarvam** transcribes it (Hinglish codemix, speaker labels), primed with your people's names.
- **Your brain** (`brain/people.csv`, `brain/terms.md`) plus Claude turns it into owners with real emails, real dates and the words they used, and links repeats to what is already open instead of duplicating.
- **You approve the recap** once. Then each owner gets a short check-in on their date, a heads-up before far-off dates, and a nudge every couple of working days while it stays open. One mail per person per meeting, in working hours only.
- **Replies run the schedule.** "Will come back in 2-3 days" moves the next check to that day. "Blocked on X" goes to your digest. "Priya has it now" moves it to Priya.
- **After 3 unanswered reminders** it stops mailing that person and tells you the item is slipping, so the escalation is yours to make.
- **Ask** anything: "what is Akshay late on?", "what came out of Monday's review?"

Why it is built this way: Sarvam is made for Indian languages, so Hinglish and Indian names come through properly,
and your own recorder keeps the audio and notes with you instead of inside another notetaker app. Your people list
is what turns "AK" or "Akshay" into Akshay Kulkarni with his real email, so every reminder goes to the right person
and nothing is guessed.

It starts in a safe mode: nothing leaves your machine (mails are saved as files) and every mail waits for your
click. Setup takes about 15 minutes, below.

## How it works

```
Record / paste notes / Wispr Flow
        |
   Sarvam speech to text (Hinglish, speakers, your names as hints)
        |
   Brain + Claude: fix names, find commitments, owner + email + date + quote
        |
   Recap mail to the meeting ......... waits for your OK, always
        |
   Chase loop, every 15 minutes:
     read replies  ->  Claude decides per item: done / new date / blocked / reassigned / dropped
     who is due    ->  their date, the date they promised, or every 2 working days
     send          ->  review mode: you approve each one; auto mode: sends in working hours
        |
   Your digest at 9:00: slipping, blocked, due today, promised dates, done, questions for you
```

## Setup (about 15 minutes)

1. Install the tools once (Mac): `brew install uv ffmpeg`
2. Get the code and your settings:
   ```bash
   git clone https://github.com/tanishg98/followthrough && cd followthrough
   cp .env.example .env                       # add ANTHROPIC_API_KEY and SARVAM_API_KEY
   cp config.example.toml config.toml         # your name, your email, timezone
   cp brain/people.example.csv brain/people.csv   # your team: name, email, team, aliases (AK; Akshay)
   cp brain/terms.example.md brain/terms.md       # words people use that speech-to-text gets wrong
   ```
3. Run it: `uv run ft serve`, then open http://localhost:4840
4. Try it safely (dry run is the default): **Add notes**, paste a meeting transcript, and watch the items and the
   recap appear in Today. Approve it: the mail is written to `data/outbox/` instead of being sent. Pretend someone
   replied: `uv run ft simulate-reply 1 "will share in 2-3 days"`, then **Check replies now**.
5. Connect Gmail when you are happy:
   - In Google Cloud Console: create a project, enable the **Gmail API**, create an **OAuth client ID** of type
     *Desktop app*, download it as `credentials.json` into this folder.
   - `uv run ft gmail-auth` (opens a browser once), then set `backend = "gmail"` under `[mail]` in `config.toml`.
   - Mails now go from your own account and replies are read from the same threads.
6. Keep it running: `scripts/com.followthrough.serve.plist` starts it at login on a Mac (instructions inside).
   Or run `uv run ft tick` from cron every 15 minutes.

No Anthropic API key? If you use Claude Code on a Max plan, set `backend = "claude-cli"` under `[llm]`.

## Rules it follows

- Nothing leaves without your click in `review` mode (the default). In `auto` mode follow-ups send themselves,
  but the first recap of every meeting still waits for you, and your digest only ever goes to you.
- One mail per person per meeting, never two in a day, only between 10:00 and 19:00 on working days.
- Stops after `max_nudges` (3) unanswered reminders and puts the item in your digest as slipping.
- Never invents an email: an owner who is not in `brain/people.csv` shows up as "nobody is chasing these" until you add one.
- Your own items go to your digest; it never chases you.
- All settings are in `config.toml` under `[chase]`.

## Where your data goes

| What | Where |
|---|---|
| Audio of the meeting | Sarvam, for transcription |
| Transcript, item list, replies | Anthropic (Claude), to extract items and read replies |
| Mails | Your Gmail account (or files in `data/outbox/` in dry run) |
| Everything else | `data/followthrough.db` on your machine |

The app listens on this machine only, and every write needs a header that other websites cannot send, so a page open
in your browser cannot approve or send anything. `.env`, `config.toml`, `brain/people.csv`, `data/`,
`credentials.json` and the Gmail token are gitignored.

Cost: Claude Opus 5.5 at list price is roughly 10 to 15 US cents per one-hour meeting, plus a fraction of a cent per
reply read. Sarvam bills per hour of audio (see their pricing).

## Commands

| Command | What it does |
|---|---|
| `uv run ft serve` | The app on http://localhost:4840, with the chase loop running every 15 minutes |
| `uv run ft add-audio rec.m4a --title "..." --attendees "Akshay, priya@x.com"` | Process a recording file |
| `uv run ft add-notes notes.txt --title "..."` | Process notes or a transcript |
| `uv run ft import-wispr --days 3` | Pull finished Wispr Flow meetings from this Mac |
| `uv run ft tick` | Read replies, plan follow-ups, send what is due, digest |
| `uv run ft outbox` / `uv run ft approve 7` / `uv run ft approve all` | The approval queue from the terminal |
| `uv run ft items` | Everything open, by next check |
| `uv run ft digest` | Send your digest now |
| `uv run ft simulate-reply <item> "text"` | Dry-run testing: pretend the owner replied |
| `uv run --with pytest pytest` | Tests, including a two-week chase on a fake clock |

## Code map

| File | Job |
|---|---|
| `followthrough/stt.py` | Sarvam batch speech to text (saaras, codemix, diarization, keyterms from the brain) |
| `followthrough/brain.py` | People, aliases, terms, and what is already open (memory) |
| `followthrough/llm.py` | Claude: extract items, read a reply, answer a question (structured outputs) |
| `followthrough/pipeline.py` | A meeting in, items and a recap draft out |
| `followthrough/engine.py` | The chase loop: replies, schedule, sending, digest |
| `followthrough/compose.py` | The words in every mail |
| `followthrough/mailer.py` | Gmail send and read, or dry-run files |
| `followthrough/server.py`, `static/` | The app |

## Next steps worth building

- Google Calendar: fill attendees from the invite, and record automatically when a meeting starts.
- Live captions while recording (Sarvam streaming), and a phone recorder.
- WhatsApp or Slack nudges for people who do not live in email.
- Team leads in the people list, so a slipping item can be escalated to the right person with one click.
