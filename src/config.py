"""Local settings. Demo secrets are generated once, never committed to Git."""
import json
import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


@dataclass
class Settings:
    database: Path
    jwt_secret: str
    cursor_secret: str
    webhook_secret: str
    upstream_url: str = 'http://127.0.0.1:8002'
    timeout: float = 0.4
    attempts: int = 3
    backoff: float = 0.05
    circuit_seconds: float = 5.0
    circuit_threshold: int = 3
    clock: object = field(default=utcnow, repr=False)


def load_settings():
    directory = ROOT / 'data'
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / 'demo-secrets.json'
    try:
        # Exclusive creation prevents two starting processes from overwriting keys.
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, 'w') as handle:
            json.dump({name: secrets.token_hex(32) for name in ['jwt', 'cursor', 'webhook']}, handle)
    keys = json.loads(path.read_text())
    return Settings(directory / 'platform.db', keys['jwt'], keys['cursor'], keys['webhook'])
