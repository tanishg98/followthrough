"""Speech to text with Sarvam (saaras, codemix for Hinglish, speaker labels), primed with names from the brain."""
import json
import os
import subprocess
import tempfile

from . import brain, config


def to_mp3(src, folder):
    dst = os.path.join(folder, "audio.mp3")  # mono 16 kHz keeps uploads small; needs ffmpeg
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "16000", "-b:a", "48k", dst], check=True)
    return dst


def lines(results):
    out = []
    for r in results:
        dia = (r.get("diarized_transcript") or {}).get("entries") or []
        if dia:
            out += [f"Speaker {e.get('speaker_id', '?')}: {e.get('transcript', '').strip()}" for e in dia]
        elif r.get("transcript"):
            out.append(r["transcript"].strip())
    return "\n".join(out)


def transcribe(path):
    from sarvamai import SarvamAI

    key = os.environ.get("SARVAM_API_KEY")
    if not key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env")
    cfg = config.CFG["stt"]
    client = SarvamAI(api_subscription_key=key)
    terms = brain.keyterms()
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = to_mp3(path, tmp)
        try:
            job = client.speech_to_text_job.create_job(model=cfg["model"], mode=cfg["mode"], with_diarization=True,
                                                       keyterms=terms or None)
        except Exception:  # an older plan or a rejected keyterm list: run without the hints
            job = client.speech_to_text_job.create_job(model=cfg["model"], mode=cfg["mode"], with_diarization=True)
        job.upload_files([mp3], timeout=600)
        job.start()
        job.wait_until_complete(poll_interval=10, timeout=3600)
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        job.download_outputs(out)
        results = [json.load(open(os.path.join(out, f))) for f in sorted(os.listdir(out)) if f.endswith(".json")]
    text = lines(results)
    if not text.strip():
        raise RuntimeError("Sarvam returned an empty transcript")
    return text
