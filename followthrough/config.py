"""Settings from config.toml (falls back to config.example.toml) and secrets from .env."""
import datetime as dt
import os
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(os.environ.get("FT_HOME", Path(__file__).resolve().parent.parent))
DATA = ROOT / "data"
BRAIN = ROOT / "brain"
load_dotenv(ROOT / ".env")

DEFAULTS = {
    "owner": {"name": "Me", "email": "", "timezone": "Asia/Kolkata"},
    "mail": {"mode": "review", "backend": "dry-run", "cc_me_on_followups": False, "sign_off": ""},
    "chase": {"default_days": 3, "heads_up_days_before": 1, "nudge_every_days": 2, "max_nudges": 3,
              "send_from_hour": 10, "send_until_hour": 19, "workdays": [0, 1, 2, 3, 4], "digest_hour": 9},
    "llm": {"backend": "api", "model": "claude-opus-5-5", "cli_model": "opus"},
    "stt": {"model": "saaras:v4", "mode": "codemix"},
    "calendar": {"enabled": True, "refresh_minutes": 5, "solo_events": False},
    "wispr": {"auto": True, "days": 1},
    "voice": {"enabled": True, "language": "unknown"},
}


def load():
    path = ROOT / "config.toml"
    if not path.exists():
        path = ROOT / "config.example.toml"
    user = tomllib.loads(path.read_text()) if path.exists() else {}
    return {k: {**v, **user.get(k, {})} for k, v in DEFAULTS.items()}


CFG = load()
TZ = ZoneInfo(CFG["owner"]["timezone"])


def now():
    return dt.datetime.now(TZ)


def today():
    return now().date()


def ensure_dirs():
    for d in (DATA, DATA / "audio", DATA / "outbox", DATA / "inbox"):
        d.mkdir(parents=True, exist_ok=True)
