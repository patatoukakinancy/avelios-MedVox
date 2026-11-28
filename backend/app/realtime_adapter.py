"""The ONLY place that knows OpenAI Realtime event names and payload shapes.

GA Realtime API (not beta), checked 2026-11-28 against:
  https://developers.openai.com/api/docs/guides/realtime-websocket
  https://developers.openai.com/api/docs/guides/realtime-conversations
  https://developers.openai.com/api/reference/resources/realtime/client-events
  https://developers.openai.com/api/reference/resources/realtime/server-events
  https://developers.openai.com/api/docs/models/gpt-realtime-2.1
GA renames vs beta: response.audio.* -> response.output_audio.*, response.audio_transcript.* ->
response.output_audio_transcript.*, response.text.* -> response.output_text.*, modalities -> output_modalities.
No "OpenAI-Beta" header in GA.

Function tools (checked 2026-11-28, same pages):
  session.tools[] = {type:"function", name, description, parameters}; session.tool_choice "auto"|"none"|"required".
  response.done -> response.output[] may hold {type:"function_call", call_id, name, arguments: JSON string}.
  Continue with conversation.item.create {type:"function_call_output", call_id, output: string} + response.create.
  session.update may be sent any time; only fields present are updated; voice is fixed after the first audio.
  error.event_id = event_id of the client event that caused it (if applicable).
UNVERIFIED (only seen in a doc summary, not verbatim): per-response response.tool_choice, client-side
  event_id on response.create / session.update, and whether a partial session.update needs session.type
  (every doc example sends it, so we do). session.py must tolerate a rejection of any of these.

Three parts: session.update builder, client->upstream encoders, upstream->protocol translator.
The translator only ever emits CONTRACT.md messages; everything else is dropped.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from .config import Settings
from .models import PatientCase
from .prompt import render_prompt

REALTIME_BASE_URL = "wss://api.openai.com/v1/realtime"
PCM_FORMAT = {"type": "audio/pcm", "rate": 24000}  # CONTRACT: PCM16, 24 kHz, mono
AUDIO_BYTES_PER_MS = 48  # 24000 samples/s * 2 bytes / 1000

# Internal signal kinds (not upstream names) consumed by session.py.
SESSION_UPDATED = "session_updated"
SPEECH_STARTED = "speech_started"
SPEECH_STOPPED = "speech_stopped"
COMMITTED = "committed"
RESPONSE_CREATED = "response_created"
AUDIO_DELTA = "audio_delta"
TEXT_DELTA = "text_delta"
RESPONSE_PART_DONE = "response_part_done"
RESPONSE_DONE = "response_done"
TOOL_CALL_STARTED = "tool_call_started"  # a response began a function_call item (starts the tool timeout)
ERROR = "error"

_BENIGN_ERROR_CODES = {"response_cancel_not_active"}
_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{4,}|Bearer\s+\S+|[A-Za-z0-9_\-]{32,})")
MAX_ERROR_MESSAGE = 120
MAX_TOOL_ARGUMENTS = 2000  # actor-written JSON; parsed and enum-checked by tools.py, never forwarded
MAX_CALL_ID = 128


@dataclass
class Signal:
    kind: str
    item_id: str | None = None
    response_id: str | None = None
    n_bytes: int = 0
    status: str | None = None
    usage: dict | None = None
    code: str | None = None
    message: str | None = None
    reason: str | None = None  # response.done status_details.reason (e.g. max_output_tokens)
    # response.done only: function calls [{call_id, name, arguments}] and whether the response also
    # produced a message (spoken audio or text).
    function_calls: list[dict] = field(default_factory=list)
    spoke: bool = False
    event_id: str | None = None  # error only: event_id of the client event that caused it, if given


@dataclass
class Translated:
    messages: list[dict] = field(default_factory=list)
    signal: Signal | None = None


# ---------- connection ----------

def realtime_url(model: str) -> str:
    return f"{REALTIME_BASE_URL}?model={quote(model, safe='')}"


def auth_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


# ---------- session.update ----------

def encode_tool(name: str, description: str, parameters: dict) -> dict:
    """Upstream shape of one function tool (session.tools[])."""
    return {"type": "function", "name": name, "description": description, "parameters": parameters}


def build_session_update(
    case: PatientCase, settings: Settings, mode: str, include_reasoning: bool = True,
    tools: list[dict] | None = None, instructions: str | None = None,
) -> dict:
    """mode="voice": audio out + server VAD + input transcription. mode="text": text out, no VAD.

    tools: [{name, description, parameters}] -> session.tools + tool_choice "auto"; None/empty = no tools.
    instructions: pre-rendered prompt (default: render_prompt(case)).
    The patient never speaks first: this config never triggers a response by itself.
    """
    if mode not in ("voice", "text"):
        raise ValueError("mode must be voice or text")
    if mode == "voice":
        audio_in: dict[str, Any] = {
            "format": PCM_FORMAT,
            "turn_detection": {
                "type": "server_vad",
                "threshold": settings.vad_threshold,
                "prefix_padding_ms": settings.vad_prefix_padding_ms,
                "silence_duration_ms": settings.vad_silence_ms,
                "create_response": True,
                "interrupt_response": True,
            },
        }
        if settings.transcribe_model:
            # language: ISO-639-1 (docs: improves accuracy and latency; unsupported codes are rejected).
            audio_in["transcription"] = {"model": settings.transcribe_model}
            if settings.transcribe_language:
                audio_in["transcription"]["language"] = settings.transcribe_language
    else:
        audio_in = {"format": PCM_FORMAT, "turn_detection": None}
    session: dict[str, Any] = {
        "type": "realtime",
        "output_modalities": ["audio"] if mode == "voice" else ["text"],
        "instructions": render_prompt(case) if instructions is None else instructions,
        "audio": {
            "input": audio_in,
            "output": {"format": PCM_FORMAT, "voice": case.osce_behavior.voice.voice_id},
        },
        "max_output_tokens": settings.max_output_tokens,
    }
    if include_reasoning and settings.reasoning_effort:
        session["reasoning"] = {"effort": settings.reasoning_effort}
    if tools:
        session["tools"] = [encode_tool(t["name"], t["description"], t["parameters"]) for t in tools]
        session["tool_choice"] = "auto"
    return {"type": "session.update", "session": session}


def encode_instructions_update(instructions: str, event_id: str | None = None) -> dict:
    """Mid-session partial session.update: only instructions change (VAD, voice, tools untouched).
    UNVERIFIED live: acceptance mid-session; session.type sent as in every doc example."""
    ev: dict[str, Any] = {"type": "session.update", "session": {"type": "realtime", "instructions": instructions}}
    if event_id:
        ev["event_id"] = event_id
    return ev


# Mood (app/mood.py via session.py). Checked 2026-11-29 against the client-events reference:
#   conversation.item.create accepts a message item with role "system" and input_text content (append-only; the
#   session instructions and so the cached prompt prefix stay unchanged).
#   session.audio.output.speed: 0.25-1.5, changeable only between model turns (not during a response).
# UNVERIFIED: whether a nested partial session.update (audio.output.speed only) leaves the other audio fields
#   (voice, format) untouched; we never resend voice or format (voice cannot change after the first audio).
#   session.py tolerates a rejection (event_id prefix mood_speed_ / mood_note_).

def encode_system_note(text: str, event_id: str | None = None) -> dict:
    """Append-only system message item (mood note for the next answers)."""
    ev: dict[str, Any] = {
        "type": "conversation.item.create",
        "item": {"type": "message", "role": "system", "content": [{"type": "input_text", "text": text}]},
    }
    if event_id:
        ev["event_id"] = event_id
    return ev


def encode_speed_update(speed: float, event_id: str | None = None) -> dict:
    """Voice output speed only, between turns. NEVER includes voice or format."""
    ev: dict[str, Any] = {"type": "session.update",
                          "session": {"type": "realtime", "audio": {"output": {"speed": speed}}}}
    if event_id:
        ev["event_id"] = event_id
    return ev


# ---------- client -> upstream encoders ----------

def encode_audio_append(audio_b64: str) -> dict:
    return {"type": "input_audio_buffer.append", "audio": audio_b64}


def encode_user_text(text: str) -> dict:
    return {
        "type": "conversation.item.create",
        "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]},
    }


def encode_response_create(instructions: str | None = None, tool_choice: str | None = None,
                           event_id: str | None = None) -> dict:
    """Bare response.create unless overrides are given.

    response.instructions REPLACES the session instructions for this response (spike finding): callers pass
    the full rendered prompt plus a delivery block, never a delivery line alone.
    tool_choice "none" keeps a follow-up from calling tools again. UNVERIFIED per-response field; session.py
    also ignores function calls in a follow-up, so a silently ignored field is safe.
    """
    ev: dict[str, Any] = {"type": "response.create"}
    response: dict[str, Any] = {}
    if instructions:
        response["instructions"] = instructions
    if tool_choice:
        response["tool_choice"] = tool_choice
    if response:
        ev["response"] = response
    if event_id:
        ev["event_id"] = event_id
    return ev


def encode_function_output(call_id: str, output: dict, event_id: str | None = None) -> dict:
    """function_call_output item; `output` is a string (the JSON of a server-authored dict)."""
    ev: dict[str, Any] = {
        "type": "conversation.item.create",
        "item": {"type": "function_call_output", "call_id": call_id,
                 "output": json.dumps(output, separators=(",", ":"))},
    }
    if event_id:
        ev["event_id"] = event_id
    return ev


def encode_response_cancel(response_id: str | None = None) -> dict:
    ev: dict[str, Any] = {"type": "response.cancel"}
    if response_id:
        ev["response_id"] = response_id
    return ev


def encode_truncate(item_id: str, audio_end_ms: int) -> dict:
    return {"type": "conversation.item.truncate", "item_id": item_id, "content_index": 0, "audio_end_ms": audio_end_ms}


# ---------- upstream -> protocol ----------

def sanitize_error_message(msg: Any) -> str:
    text = " ".join(str(msg or "upstream error").split())
    return _SECRET_RE.sub("[redacted]", text)[:MAX_ERROR_MESSAGE]


def is_benign_error(sig: Signal) -> bool:
    return sig.code in _BENIGN_ERROR_CODES


def _b64_len(s: str) -> int:
    return max(0, len(s) * 3 // 4 - s[-2:].count("=")) if s else 0


def _transcript(kind: str, role: str, item_id: Any, text: Any) -> dict:
    return {"type": kind, "role": role, "item_id": str(item_id or ""), "text": str(text or "")}


def _response_output(resp: dict) -> tuple[list[dict], bool]:
    """(function calls, spoke) from response.done response.output[]."""
    calls: list[dict] = []
    spoke = False
    output = resp.get("output")
    for item in output if isinstance(output, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "function_call":
            args = item.get("arguments")
            calls.append({
                "call_id": str(item.get("call_id") or "")[:MAX_CALL_ID],
                "name": str(item.get("name") or "")[:MAX_CALL_ID],
                "arguments": args[:MAX_TOOL_ARGUMENTS] if isinstance(args, str) else "",
            })
        elif item.get("type") == "message":
            spoke = True
    return calls, spoke


def translate(event: dict) -> Translated:
    t = event.get("type") if isinstance(event, dict) else None
    if t == "session.updated":
        return Translated(signal=Signal(SESSION_UPDATED))
    if t == "input_audio_buffer.speech_started":
        return Translated([{"type": "speech.started"}], Signal(SPEECH_STARTED, item_id=event.get("item_id")))
    if t == "input_audio_buffer.speech_stopped":
        return Translated(signal=Signal(SPEECH_STOPPED, item_id=event.get("item_id")))
    if t == "input_audio_buffer.committed":
        return Translated(signal=Signal(COMMITTED, item_id=event.get("item_id")))
    if t == "conversation.item.input_audio_transcription.delta":
        return Translated([_transcript("transcript.delta", "user", event.get("item_id"), event.get("delta"))])
    if t == "conversation.item.input_audio_transcription.completed":
        return Translated([_transcript("transcript.final", "user", event.get("item_id"), event.get("transcript"))])
    if t == "conversation.item.added":
        item = event.get("item") or {}
        if item.get("type") == "message" and item.get("role") == "user":
            texts = [c.get("text", "") for c in item.get("content") or [] if c.get("type") == "input_text"]
            if texts:
                return Translated([_transcript("transcript.final", "user", item.get("id"), " ".join(texts))])
        return Translated()
    if t == "response.output_item.added":
        item = event.get("item") or {}
        if isinstance(item, dict) and item.get("type") == "function_call":
            return Translated(signal=Signal(TOOL_CALL_STARTED, response_id=event.get("response_id")))
        return Translated()
    if t == "response.created":
        return Translated(signal=Signal(RESPONSE_CREATED, response_id=(event.get("response") or {}).get("id")))
    if t == "response.output_audio.delta":
        delta = event.get("delta") or ""
        return Translated(
            [{"type": "audio.delta", "audio": delta}],
            Signal(AUDIO_DELTA, item_id=event.get("item_id"), response_id=event.get("response_id"), n_bytes=_b64_len(delta)),
        )
    if t in ("response.output_audio_transcript.delta", "response.output_text.delta"):
        return Translated(
            [_transcript("transcript.delta", "patient", event.get("item_id"), event.get("delta"))],
            Signal(TEXT_DELTA, item_id=event.get("item_id"), response_id=event.get("response_id")),
        )
    if t in ("response.output_audio_transcript.done", "response.output_text.done"):
        text = event.get("transcript") if t == "response.output_audio_transcript.done" else event.get("text")
        return Translated(
            [_transcript("transcript.final", "patient", event.get("item_id"), text)],
            Signal(RESPONSE_PART_DONE, item_id=event.get("item_id"), response_id=event.get("response_id")),
        )
    if t == "response.done":
        resp = event.get("response") or {}
        details = resp.get("status_details") if isinstance(resp.get("status_details"), dict) else {}
        err = details.get("error") if isinstance(details.get("error"), dict) else {}
        reason = details.get("reason") or err.get("code") or err.get("type")
        calls, spoke = _response_output(resp)
        return Translated(signal=Signal(
            RESPONSE_DONE, response_id=resp.get("id"), status=resp.get("status"), usage=resp.get("usage"),
            code=str(err["code"]) if err.get("code") else None,
            message=sanitize_error_message(err.get("message")) if err.get("message") else None,
            reason=sanitize_error_message(reason) if reason else None,
            function_calls=calls, spoke=spoke))
    if t == "error":
        err = event.get("error") or {}
        eid = err.get("event_id")
        return Translated(signal=Signal(ERROR, code=str(err.get("code") or err.get("type") or "error"),
                                        message=sanitize_error_message(err.get("message")),
                                        event_id=str(eid)[:MAX_CALL_ID] if eid else None))
    return Translated()


def accumulate_usage(total: dict, usage: Any) -> dict:
    """Recursive numeric sum of response.usage objects."""
    if not isinstance(usage, dict):
        return total
    for k, v in usage.items():
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            total[k] = total.get(k, 0) + v
        elif isinstance(v, dict):
            sub = total.get(k)
            total[k] = accumulate_usage(sub if isinstance(sub, dict) else {}, v)
    return total
