"""Private, single-process storage. Atomic replacement of one object per file."""

import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from threading import RLock
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent
LOCK = RLock()


def folder(bucket):
    path = Path(os.environ.get("DATA_DIR", ROOT / "data")) / bucket
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def file(bucket, uid):
    if not re.fullmatch(r"[a-f0-9]{32}", uid):
        raise HTTPException(404, "Запись не найдена.")
    return folder(bucket) / (uid + ".json")


def get(bucket, uid):
    try:
        return json.loads(file(bucket, uid).read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise HTTPException(404, "Запись не найдена.") from e


def put(bucket, record):
    with LOCK:
        obj = {"id": secrets.token_hex(16), "created": int(time.time()), **record}
        path = file(bucket, obj["id"])
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            json.dump(obj, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
        return obj


def delete(bucket, uid):
    with LOCK:
        get(bucket, uid)
        file(bucket, uid).unlink()


def records(bucket):
    with LOCK:
        return [
            get(bucket, p.stem)
            for p in sorted(
                folder(bucket).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
            )
        ]
