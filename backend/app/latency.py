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
        self._tool_calls = 0  # function calls answered in this turn (tool responses are not spoken turns)
        self._tool_ms: int | None = None
        self._preamble = False  # the actor spoke before a tool call in this turn (ttft/ttfa then time the preamble)
        self._transcript_lag: int | None = None  # voice: audio committed -> student transcript completed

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
        self._tool_calls = 0
        self._tool_ms = None
        self._preamble = False
        self._transcript_lag = None

    def mark_transcript_lag(self, ms: int) -> None:
        """Only while the turn is open; a transcript that arrives after the reply is logged by the session."""
        if self._active:
            self._transcript_lag = max(0, ms)

    def mark_preamble(self) -> None:
        if self._active:
            self._preamble = True

    def mark_tool(self, n_calls: int, tool_ms: int | None) -> None:
        """A tool response (function calls, no speech) answered part of this turn: the turn stays open and
        the owner is released so the follow-up response binds and is timed."""
        if not self._active:
            return
        self._tool_calls += max(0, n_calls)
        if tool_ms is not None:
            self._tool_ms = (self._tool_ms or 0) + max(0, tool_ms)
        self._owner = None

    def _with_tools(self, record: dict) -> dict:
        if self._tool_calls:
            record["tool_calls"] = self._tool_calls
            record["tool_ms"] = self._tool_ms
        if self._preamble:
            record["preamble"] = True
        if self._transcript_lag is not None:
            record["transcript_lag_ms"] = self._transcript_lag
        return record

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
            return self._with_tools(
                self.cancelled_record(self.turns, self._vad_silence_ms if self._kind == "voice" else None))
        return self._with_tools({
            "turn": self.turns,
            "ttfa_ms": self._ttfa,
            "ttft_ms": self._ttft,
            # Configured VAD silence, only for voice turns: perceived latency = ttfa_ms + vad_silence_ms.
            "vad_silence_ms": self._vad_silence_ms if self._kind == "voice" else None,
        })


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
    if record.get("tool_calls"):  # tool turns only (absent = 0 calls)
        line["tool_calls"] = record["tool_calls"]
        line["tool_ms"] = record.get("tool_ms")
    if record.get("preamble"):
        line["preamble"] = True
    if record.get("transcript_lag_ms") is not None:  # voice turns whose transcript arrived before the reply ended
        line["transcript_lag_ms"] = record["transcript_lag_ms"]
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
