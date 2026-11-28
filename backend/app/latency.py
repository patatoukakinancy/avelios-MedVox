"""Per-turn latency. Voice: t0 = speech stopped (fallback: buffer committed), t1 = first audio delta (ttfa).
Text/any: t1 = first text or audio-transcript delta (ttft). Clock is injectable for tests."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


class LatencyTracker:
    def __init__(self, clock: Callable[[], float] = time.monotonic, vad_silence_ms: int | None = None):
        self._clock = clock
        self._vad_silence_ms = vad_silence_ms
        self.turns = 0
        self._active = False
        self._kind: str | None = None
        self._t0 = 0.0
        self._ttfa: int | None = None
        self._ttft: int | None = None
        self._owner: str | None = None  # id of the response that answers the current turn

    @property
    def active(self) -> bool:
        return self._active

    def start_turn(self, kind: str, only_if_idle: bool = False) -> None:
        """kind: "voice" | "text". A restart while active keeps the turn number (unfinished turn replaced)."""
        if self._active and only_if_idle:
            return
        if not self._active:
            self.turns += 1
        self._active = True
        self._kind = kind
        self._t0 = self._clock()
        self._ttfa = None
        self._ttft = None
        self._owner = None

    def bind(self, response_id: str | None) -> None:
        """The first response created after start_turn answers this turn."""
        if self._active and self._owner is None and response_id:
            self._owner = response_id

    def owns(self, response_id: str | None, known: "set[str] | frozenset[str]" = frozenset()) -> bool:
        """True if this response may touch the active turn: it is the bound one, or nothing is bound yet
        and the response is not an older one (already in `known`)."""
        if not self._active:
            return False
        if self._owner is not None:
            return self._owner == response_id
        return response_id not in known

    def _elapsed_ms(self) -> int:
        return max(0, round((self._clock() - self._t0) * 1000))

    def mark_audio(self) -> None:
        if self._active and self._ttfa is None:
            self._ttfa = self._elapsed_ms()

    def mark_text(self) -> None:
        if self._active and self._ttft is None:
            self._ttft = self._elapsed_ms()

    @staticmethod
    def cancelled_record(turn: int, vad_silence_ms: int | None = None) -> dict:
        return {"turn": turn, "ttfa_ms": None, "ttft_ms": None, "vad_silence_ms": vad_silence_ms, "cancelled": True}

    def finish(self, cancelled: bool = False) -> dict | None:
        """cancelled=True: the response was interrupted/superseded, so no ttfa/ttft is reported for it."""
        if not self._active:
            return None
        self._active = False
        if cancelled:
            return self.cancelled_record(self.turns, self._vad_silence_ms if self._kind == "voice" else None)
        return {
            "turn": self.turns,
            "ttfa_ms": self._ttfa,
            "ttft_ms": self._ttft,
            # Configured VAD silence, only for voice turns: perceived latency = ttfa_ms + vad_silence_ms.
            "vad_silence_ms": self._vad_silence_ms if self._kind == "voice" else None,
        }


def append_jsonl(path: Path, session_id: str, record: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "session_id": session_id,
        "turn": record.get("turn"),
        "ttfa_ms": record.get("ttfa_ms"),
        "ttft_ms": record.get("ttft_ms"),
        "vad_silence_ms": record.get("vad_silence_ms"),
        "cancelled": bool(record.get("cancelled")),
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
