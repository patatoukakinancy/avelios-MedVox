"""The patient's voicemail after the consultation (CONTRACT.md "epilogue"). No model call, no upstream I/O.

backend/epilogues.json holds, per patient, the key hidden facts in priority order and one message for
"all of them came out". It is hidden case content: only the one chosen message leaves the backend, and
only after the session has ended. Audio files are optional (scripts/make_epilogues.py makes them).
"""
import base64
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field

from .config import BACKEND_DIR

log = logging.getLogger("medvox.epilogue")

EPILOGUES_PATH = BACKEND_DIR / "epilogues.json"
AUDIO_DIR = BACKEND_DIR / "epilogues"
# First file found wins. .wav is what make_epilogues.py writes.
AUDIO_TYPES = ((".wav", "audio/wav"), (".mp3", "audio/mpeg"))
DEFAULT_MIME = "audio/mpeg"  # sent with audio: null
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]*")
NEGATION_RE = re.compile(r"\b(?:no|not|never|nothing|none|nor|cannot)\b|n't\b", re.IGNORECASE)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Message(_Strict):
    text: str = Field(min_length=1)
    takeaway: str = Field(min_length=1)
    audio: str = Field(pattern=r"^[a-z0-9_]+$")  # file name without extension, inside AUDIO_DIR


class Missed(Message):
    fact_id: str = Field(pattern=r"^[a-z0-9_]+$")
    # If the patient said one of these, the fact came out even without a reveal_fact call.
    heard_if: tuple[str, ...] = Field(min_length=1)


class PatientEpilogues(_Strict):
    missed: tuple[Missed, ...] = Field(min_length=1)  # priority order
    caught: Message


class EpilogueFile(_Strict):
    version: int
    status: str = ""
    patients: dict[str, PatientEpilogues]


def load_epilogues(path: Path = EPILOGUES_PATH) -> dict[str, PatientEpilogues]:
    with path.open(encoding="utf-8") as f:
        return EpilogueFile.model_validate(json.load(f)).patients


@lru_cache(maxsize=1)
def get_epilogues() -> dict[str, PatientEpilogues]:
    return load_epilogues()


def statements(lines: Iterable[str]) -> Iterable[str]:
    """The patient's sentences that tell something: a question ("Viagra? Sorry?") or a denial
    ("No, I don't skip them") is not a disclosure."""
    for line in lines:
        for sentence in SENTENCE_RE.findall(line.replace("’", "'")):
            if not sentence.rstrip().endswith("?") and not NEGATION_RE.search(sentence):
                yield sentence.lower()


def came_out(entry: Missed, revealed: Iterable[str], patient_lines: Iterable[str]) -> bool:
    if entry.fact_id in revealed:
        return True
    return any(word.lower() in sentence for sentence in statements(patient_lines) for word in entry.heard_if)


def choose(patient: PatientEpilogues, revealed: Iterable[str],
           patient_lines: Iterable[str]) -> tuple[str, str, Message]:
    """(outcome, fact_id or "", message): the first key fact that did not come out, else "caught"."""
    revealed, patient_lines = set(revealed), list(patient_lines)
    for entry in patient.missed:
        if not came_out(entry, revealed, patient_lines):
            return "missed", entry.fact_id, entry
    return "caught", "", patient.caught


def read_audio(stem: str, audio_dir: Path = AUDIO_DIR) -> tuple[str | None, str]:
    """(base64 or None, mime). A missing or unreadable file means the text goes out alone."""
    for suffix, mime in AUDIO_TYPES:
        path = audio_dir / f"{stem}{suffix}"
        try:
            if path.is_file() and (data := path.read_bytes()):
                return base64.b64encode(data).decode("ascii"), mime
        except OSError as exc:
            log.warning("epilogue audio unreadable: %s", type(exc).__name__)
    return None, DEFAULT_MIME


def build(patient_id: str, revealed: Iterable[str], patient_lines: Iterable[str],
          audio_dir: Path | None = None) -> tuple[dict, str] | None:
    """(client message, missed fact_id or "") for the logs, or None if this patient has no voicemail."""
    patient = get_epilogues().get(patient_id)
    if patient is None:
        return None
    outcome, fact_id, chosen = choose(patient, revealed, patient_lines)
    audio, mime = read_audio(chosen.audio, AUDIO_DIR if audio_dir is None else audio_dir)
    return ({"type": "epilogue", "outcome": outcome, "text": chosen.text, "takeaway": chosen.takeaway,
             "audio": audio, "audio_mime": mime}, fact_id)
