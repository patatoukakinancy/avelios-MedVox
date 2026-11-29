"""Recordings a student chose to send to the teacher, and the teacher's comment (CONTRACT.md "/submissions").

One media file and one JSON file per submission in backend/submissions/ (git-ignored). No database and no login:
whoever can reach the server can see all of them. Names and comments are personal data and are never logged.
"""
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterable

from .config import BACKEND_DIR

log = logging.getLogger("medvox.submissions")

SUBMISSIONS_DIR = BACKEND_DIR / "submissions"
ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_BYTES = 200 * 1024 * 1024  # about 25 minutes of video as the frontend records it
MAX_SUBMISSIONS = 50
MAX_NAME = 60
MAX_COMMENT = 2000
MAX_SECONDS = 24 * 3600
KINDS = ("audio", "video")
# The accepted media types, and the extension each is stored with. Nothing in a file name comes from the client.
EXTENSIONS = {"audio/mp4": "m4a", "audio/webm": "webm", "video/mp4": "mp4", "video/webm": "webm"}
PUBLIC_FIELDS = ("id", "patient_id", "patient_name", "student_name", "kind", "seconds", "bytes", "created_at",
                 "comment", "commented_at")


class SubmissionNotFound(LookupError):
    pass


class SubmissionLimit(Exception):
    pass


class RecordingTooLarge(Exception):
    pass


class RecordingEmpty(Exception):
    pass


def media_type(content_type: str) -> str | None:
    """"video/webm;codecs=vp8,opus" -> "video/webm", or None if it is not an accepted type."""
    base = content_type.split(";", 1)[0].strip().lower()
    return base if base in EXTENSIONS else None


def public(meta: dict) -> dict:
    return {name: meta.get(name) for name in PUBLIC_FIELDS}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write_meta(meta: dict, directory: Path) -> None:
    """Written beside the file and then renamed over it, so a reader never sees half a file."""
    temporary = directory / f"{meta['id']}.json.tmp"
    temporary.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, directory / f"{meta['id']}.json")


async def save(chunks: AsyncIterable[bytes], *, patient_id: str, patient_name: str, student_name: str | None,
               kind: str, mime: str, seconds: int, directory: Path, max_bytes: int = MAX_BYTES) -> dict:
    """Stream a recording to disk. Nothing is left behind if it is too large, empty or cut off."""
    directory.mkdir(parents=True, exist_ok=True)
    if sum(1 for _ in directory.glob("*.json")) >= MAX_SUBMISSIONS:
        raise SubmissionLimit()
    sid = uuid.uuid4().hex
    part = directory / f"{sid}.part"
    media = directory / f"{sid}.{EXTENSIONS[mime]}"
    size = 0
    saved = False
    try:
        with part.open("xb") as f:
            async for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise RecordingTooLarge()
                f.write(chunk)
        if size == 0:
            raise RecordingEmpty()
        os.replace(part, media)
        meta = {"id": sid, "patient_id": patient_id, "patient_name": patient_name, "student_name": student_name,
                "kind": kind, "mime": mime, "seconds": seconds, "bytes": size, "created_at": _now(),
                "comment": None, "commented_at": None}
        _write_meta(meta, directory)
        saved = True
        return meta
    finally:
        if not saved:  # also when the client disconnects, which cancels this task
            for leftover in (part, media, directory / f"{sid}.json.tmp"):
                leftover.unlink(missing_ok=True)


def load(sid: str, directory: Path) -> dict:
    if not ID_RE.fullmatch(sid):  # also keeps any path out of the file name
        raise SubmissionNotFound()
    try:
        meta = json.loads((directory / f"{sid}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SubmissionNotFound() from None
    if not isinstance(meta, dict) or meta.get("id") != sid or meta.get("mime") not in EXTENSIONS:
        raise ValueError("not a submission file")
    return meta


def list_all(directory: Path) -> list[dict]:
    """Newest first. A file that cannot be loaded is left out."""
    found = []
    for path in directory.glob("*.json"):
        try:
            found.append(load(path.stem, directory))
        except (OSError, ValueError, SubmissionNotFound) as exc:
            log.warning("submission left out: %s", type(exc).__name__)
    return sorted(found, key=lambda meta: str(meta.get("created_at")), reverse=True)


def media_file(sid: str, directory: Path) -> tuple[Path, str]:
    meta = load(sid, directory)
    path = directory / f"{sid}.{EXTENSIONS[meta['mime']]}"
    if not path.is_file():
        raise SubmissionNotFound()
    return path, meta["mime"]


def set_comment(sid: str, comment: str, directory: Path) -> dict:
    meta = {**load(sid, directory), "comment": comment, "commented_at": _now()}
    _write_meta(meta, directory)
    return meta
