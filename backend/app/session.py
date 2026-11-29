"""SessionRelay: one client WebSocket <-> one OpenAI Realtime upstream WebSocket.

Upstream event names/shapes live only in realtime_adapter.py. Only CONTRACT.md messages reach the client.
"""
import asyncio
import json
import logging
import uuid
from typing import Awaitable, Callable, Protocol

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from . import epilogue as epilogue_mod
from . import realtime_adapter as rt
from . import tools as tools_mod
from .config import Settings
from .latency import LatencyTracker, append_jsonl
from .ledger import build_ledger
from .models import PatientCase
from .mood import MAX_NOTES, Mood, MoodChange, is_real_barge
from .personas import persona_for
from .prompt import (locked_facts, render_prompt, render_reply_instructions,
                     locked_first_answers, reveal_patterns)

log = logging.getLogger("medvox.session")

MAX_AUDIO_B64_CHARS = 1024 * 1024  # 1 MB per audio.append payload
MAX_TEXT_CHARS = 2000
SETUP_TIMEOUT_SECONDS = 10.0
LATENCY_CLIENT_KEYS = ("turn", "ttfa_ms", "ttft_ms", "vad_silence_ms")  # CONTRACT shape of the latency message
FOLLOWUP_PREFIX = "followup_"
FUNCTION_OUTPUT_PREFIX = "fco_"
EPILOGUE_MIN_TURNS = 3  # same threshold as the debrief
EPILOGUE_END_REASONS = ("client", "timeout")
NOT_ENGLISH_PREFIX = "not_english_"
MOOD_NOTE_PREFIX = "mood_note_"
MOOD_SPEED_PREFIX = "mood_speed_"
# Server-decided reply to a non-English text message (the model does not have to judge the language).
NOT_ENGLISH_REPLY = ("THIS REPLY ONLY: the student's last message was not in English, and you understand only English. "
                     "Do not answer it, translate it or guess its meaning, and reveal nothing. Say only: Sorry, I "
                     "didn't catch that. Could you say it again in English?")


class Upstream(Protocol):
    async def send(self, data: str) -> None: ...
    async def recv(self) -> str: ...
    async def close(self) -> None: ...


Connect = Callable[[str, dict], Awaitable[Upstream]]


async def default_connect(url: str, headers: dict) -> Upstream:
    from websockets.asyncio.client import connect

    return await connect(url, additional_headers=headers, open_timeout=10, max_size=8 * 1024 * 1024)


# ---------- one active session globally ----------
_active = False


def try_acquire() -> bool:
    global _active
    if _active:
        return False
    _active = True
    return True


def release() -> None:
    global _active
    _active = False


def is_busy() -> bool:
    return _active


def error_msg(code: str, message: str) -> dict:
    return {"type": "error", "code": code, "message": message}


class SessionRelay:
    def __init__(self, client: WebSocket, case: PatientCase, mode: str, settings: Settings, connect: Connect = default_connect):
        self.client = client
        self.case = case
        self.requested_mode = mode
        self.mode = mode
        self.settings = settings
        self.connect = connect
        self.session_id = uuid.uuid4().hex[:12]
        self.upstream: Upstream | None = None
        self.latency = LatencyTracker(vad_silence_ms=settings.vad_silence_ms)
        self.usage: dict = {}
        self._send_lock = asyncio.Lock()
        self._client_gone = False
        self._ended = False
        self._end_reason: str | None = None
        self._upstream_failed = False
        self._active_response: str | None = None
        self._cancelled: set[str] = set()
        self._resp_turn: dict[str, int] = {}  # every response id seen -> turn it was created in
        self._audio_item: str | None = None
        self._audio_item_bytes = 0
        self._loop = asyncio.get_running_loop()
        self._started = self._loop.time()
        self._last_input = self._started
        # ---- actor + director (tool turns) ----
        # The prompt follows the tool state: locked facts are hidden only while reveal_fact is offered.
        self._prompts: dict[bool, str] = {False: render_prompt(case)}
        self._base_prompt = self._prompts[False]  # the accepted session prompt; DELIVERY follow-ups resend it
        self._tools_on = False  # whether the open upstream session has tools
        self._tool_ctx = tools_mod.ToolContext(persona=persona_for(case.patient_id),
                                               max_appraise=settings.max_appraise_per_session,
                                               locked=locked_facts(case),
                                               patterns=reveal_patterns(case),
                                               first_answers=locked_first_answers(case),
                                               max_reveals=settings.max_reveals_per_session)
        self._transcript_ready = asyncio.Event()  # voice: the student's transcript for the current turn arrived
        self._deferred: set[asyncio.Task] = set()  # response.done handling waiting for that transcript
        self._committed_at: dict[str, float] = {}  # voice: user audio item id -> committed time
        self._not_english_seq = 0
        self._ledger = build_ledger(case)  # post-hoc consistency checks, log only
        self._epoch = 0  # bumped on every new student input (speech start, interrupt, text.send)
        self._resp_epoch: dict[str, int] = {}
        self._resp_created: dict[str, float] = {}
        self._tool_started: dict[str, float] = {}  # tool response id -> its response.created time
        self._timed_out: set[str] = set()
        self._followup_ids: set[str] = set()
        self._followup_pending: dict | None = None  # sent follow-up response.create, until response.created
        self._followup_seq = 0
        self._followup_tool_choice = True  # False once the API rejected per-response tool_choice
        self._fco_seq = 0
        self._rounds_turn = -1
        self._rounds = 0
        # ---- for the epilogue only: what the student actually got to hear ----
        self._patient_lines: list[str] = []  # never logged
        self._pending_reveals: set[str] = set()  # revealed by the tool, answer not yet spoken
        self._spoken_reveals: set[str] = set()   # their follow-up reply completed
        # ---- mood (app/mood.py): append-only system notes, voice output speed ----
        self._mood = Mood(persona_for(case.patient_id))
        self._mood_note_sent = self._mood.note()  # baseline: nothing to send until the mood changes
        self._mood_speed_sent = 1.0
        self._mood_seq = 0
        self._mood_notes = 0
        self._mood_notes_ok = True  # False once the API rejected a note
        self._mood_speed_ok = settings.mood_speed_enabled  # False once the API rejected a speed update
        self._resp_mood_ver: dict[str, int] = {}  # response id -> mood.version at response.created
        self._typed_echo: list[str] = []  # voice: typed lines whose user transcript echo is still to come
        self._barge_pending: float | None = None  # voice: time of an unconfirmed barge-in (checked on its transcript)
        self._barge_item: str | None = None       # speech item of that barge-in (None: any next transcript)

    # ---------- helpers ----------
    def _now(self) -> float:
        return self._loop.time()

    async def _send(self, msg: dict) -> None:
        if self._client_gone:
            return
        try:
            async with self._send_lock:
                await self.client.send_text(json.dumps(msg))
        except Exception:
            self._client_gone = True

    async def _up_send(self, event: dict) -> bool:
        if self.upstream is None:
            return False
        try:
            await self.upstream.send(json.dumps(event))
            return True
        except Exception as exc:
            log.warning("upstream send failed: %s", type(exc).__name__)
            await self._fail_upstream()
            return False

    async def _fail_upstream(self) -> None:
        if self._upstream_failed:
            return
        self._upstream_failed = True
        if self._end_reason is None:
            self._end_reason = "error"
            await self._send(error_msg("upstream_closed", "connection to the voice service was lost"))

    def _finish(self, reason: str) -> None:
        if self._end_reason is None:
            self._end_reason = reason

    async def _end(self) -> None:
        if self._ended:
            return
        self._ended = True
        reason = self._end_reason or "error"
        log.info("session %s ended reason=%s turns=%d secs=%.1f", self.session_id, reason, self.latency.turns, self._now() - self._started)
        log.info("session %s ledger replies=%d violations=%d locked_leaks=%d", self.session_id, self._ledger.turns,
                 len(self._ledger.violations), self._ledger.leaks)
        await self._send_epilogue(reason)  # must precede session.ended: the client closes the socket on that
        await self._send({"type": "session.ended", "reason": reason, "turns": self.latency.turns, "usage": self.usage})

    async def _send_epilogue(self, reason: str) -> None:
        """The voicemail (CONTRACT "epilogue"). Only when we can tell what came out, i.e. reveal_fact was
        offered. It must never stop session.ended."""
        try:
            if (not self.settings.epilogue_enabled or self._client_gone or reason not in EPILOGUE_END_REASONS
                    or not self._tools_on or "reveal_fact" not in (self._tool_ctx.offered or ())
                    or self.latency.turns < EPILOGUE_MIN_TURNS):
                return
            built = epilogue_mod.build(self.case.patient_id, self._spoken_reveals, self._patient_lines)
            if built is None:
                return
            message, fact_id = built
            await self._send(message)
            log.info("session %s epilogue outcome=%s fact_id=%s audio=%s", self.session_id, message["outcome"],
                     fact_id or "-", message["audio"] is not None)
        except Exception as exc:
            log.warning("session %s epilogue failed: %s", self.session_id, type(exc).__name__)

    async def _close_upstream(self, up: Upstream | None) -> None:
        if up is None:
            return
        try:
            await asyncio.wait_for(up.close(), 5)
        except asyncio.CancelledError:
            # Never swallow cancellation: the ASGI server/test client cancels the handler on disconnect, and a
            # swallowed CancelledError leaves the task's cancel state inconsistent (seen as a flaky
            # concurrent.futures.CancelledError in tests that leave the socket without session.end).
            raise
        except BaseException:  # never let close errors escape cleanup
            pass

    # ---------- upstream setup with fallback chain ----------
    def _attempts(self) -> list[tuple[str, bool]]:
        """(mode, reasoning) per connection. Tools are dropped inside a connection (see _try_open)."""
        has_reasoning = bool(self.settings.reasoning_effort)
        chain: list[tuple[str, bool]] = []
        if self.requested_mode == "voice":
            chain.append(("voice", True))
            if has_reasoning:
                chain.append(("voice", False))
            chain.append(("text", False))
        else:
            chain.append(("text", True))
            if has_reasoning:
                chain.append(("text", False))
        return chain

    def _tool_names(self) -> set[str]:
        """Tools this session would offer: appraise (DIRECTOR_ENABLED) and reveal_fact (REVEAL_TOOL_ENABLED and
        the case has locked facts). The flags are independent."""
        names: set[str] = set()
        if self.settings.director_enabled and "appraise" in tools_mod.TOOLS:
            names.add("appraise")
        if self.settings.reveal_tool_enabled and "reveal_fact" in tools_mod.TOOLS and self._tool_ctx.locked:
            names.add("reveal_fact")
        names |= {n for n in tools_mod.TOOLS if n not in ("appraise", "reveal_fact")
                  and self.settings.director_enabled}  # extra registered tools ride on the director switch
        return names

    def _want_tools(self) -> bool:
        return bool(self._tool_names())

    def _prompt_for(self, names: set[str]) -> str:
        locked = "reveal_fact" in names
        if locked not in self._prompts:
            self._prompts[locked] = render_prompt(self.case, locked=locked)
        return self._prompts[locked]

    async def _setup(self, up: Upstream, mode: str, reasoning: bool, names: set[str]) -> bool:
        schemas = tools_mod.schemas(ctx=self._tool_ctx, names=names) if names else None
        update = rt.build_session_update(self.case, self.settings, mode, include_reasoning=reasoning,
                                         tools=schemas, instructions=self._prompt_for(names))
        await up.send(json.dumps(update))
        return await asyncio.wait_for(self._await_session_updated(up), SETUP_TIMEOUT_SECONDS)

    async def _try_open(self, mode: str, reasoning: bool) -> tuple[Upstream, set[str]] | None:
        """(upstream, offered tool names) or None. If the update with tools is rejected, retry once on the same
        connection without tools (kill-switch rung, unlocked prompt) before giving up on this connection."""
        try:
            up = await self.connect(rt.realtime_url(self.settings.realtime_model), rt.auth_headers(self.settings.openai_api_key))
        except Exception as exc:
            log.warning("upstream connect failed (%s, reasoning=%s): %s", mode, reasoning, type(exc).__name__)
            return None
        names = self._tool_names()
        tries = [names, set()] if names else [set()]
        for offered in tries:
            try:
                ok = await self._setup(up, mode, reasoning, offered)
            except Exception as exc:
                log.warning("upstream setup failed (%s, reasoning=%s, tools=%s): %s", mode, reasoning, bool(offered),
                            type(exc).__name__)
                break  # connection-level failure: a retry on this socket will not help
            if ok:
                return up, offered
            if offered:
                log.warning("session.update with tools rejected (%s, reasoning=%s); retrying without tools", mode, reasoning)
        await self._close_upstream(up)
        return None

    async def _await_session_updated(self, up: Upstream) -> bool:
        while True:
            try:
                event = json.loads(await up.recv())
            except json.JSONDecodeError:
                continue
            sig = rt.translate(event).signal
            if sig and sig.kind == rt.SESSION_UPDATED:
                return True
            if sig and sig.kind == rt.ERROR:
                log.warning("session.update rejected: code=%s", sig.code)
                return False

    async def _open_upstream(self) -> bool:
        if not self.settings.upstream_configured:
            log.warning("upstream not configured (OPENAI_API_KEY / REALTIME_MODEL missing)")
            return False
        for mode, reasoning in self._attempts():
            opened = await self._try_open(mode, reasoning)
            if opened is not None:
                up, offered = opened
                self.upstream = up
                self.mode = mode
                self._tools_on = bool(offered)
                self._tool_ctx.offered = set(offered)
                self._base_prompt = self._prompt_for(offered)
                n_locked = len(self._tool_ctx.locked) if "reveal_fact" in offered else 0
                log.info("session %s upstream ready mode=%s reasoning=%s tools=[%s] locked=%d", self.session_id,
                         mode, reasoning and bool(self.settings.reasoning_effort), ",".join(sorted(offered)), n_locked)
                return True
        return False

    # ---------- main ----------
    async def run(self) -> None:
        tasks: list[asyncio.Task] = []
        try:
            if not await self._open_upstream():
                self._end_reason = "error"
                await self._send(error_msg("upstream_closed", "voice service unavailable"))
                return
            await self._send({"type": "session.ready", "patient_public": self.case.public_card.model_dump(), "mode": self.mode})
            if self.settings.debug_events:
                await self._send({"type": "debug.hello"})
            # The patient never speaks first: no response.create here.
            tasks = [
                asyncio.create_task(self._client_loop()),
                asyncio.create_task(self._upstream_loop()),
                asyncio.create_task(self._watchdog()),
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if not t.cancelled() and t.exception() is not None:
                    log.error("session task crashed: %s", type(t.exception()).__name__)
                    self._finish("error")
        finally:
            for t in [*tasks, *self._deferred]:
                t.cancel()
            if tasks or self._deferred:
                await asyncio.gather(*tasks, *self._deferred, return_exceptions=True)
            await self._close_upstream(self.upstream)
            self.upstream = None
            await self._end()
            if not self._client_gone:
                try:
                    await self.client.close()
                except Exception:
                    pass

    # ---------- client -> upstream ----------
    async def _client_loop(self) -> None:
        while self._end_reason is None:
            try:
                message = await self.client.receive()
            except (WebSocketDisconnect, RuntimeError):
                self._client_gone = True
                self._finish("client")
                return
            if message.get("type") == "websocket.disconnect":
                self._client_gone = True
                self._finish("client")
                return
            raw = message.get("text")
            if raw is None:
                await self._send(error_msg("bad_message", "expected a JSON text frame"))
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await self._send(error_msg("bad_message", "malformed JSON"))
                continue
            if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
                await self._send(error_msg("bad_message", "missing message type"))
                continue
            await self._handle_client(msg)

    async def _handle_client(self, msg: dict) -> None:
        t = msg["type"]
        if t == "audio.append":
            # Deliberately does NOT refresh the idle clock: an open mic streams silence.
            if self.mode != "voice":
                await self._send(error_msg("bad_message", "audio is not accepted in text mode"))
                return
            audio = msg.get("audio")
            if not isinstance(audio, str) or not audio:
                await self._send(error_msg("bad_message", "audio must be a base64 string"))
                return
            if len(audio) > MAX_AUDIO_B64_CHARS:
                await self._send(error_msg("bad_message", "audio frame larger than 1 MB"))
                return
            await self._up_send(rt.encode_audio_append(audio))
        elif t == "text.send":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                await self._send(error_msg("bad_message", "text must be a non-empty string"))
                return
            if len(text) > MAX_TEXT_CHARS:
                await self._send(error_msg("bad_message", "text too long"))
                return
            self._last_input = self._now()
            self._epoch += 1
            self.latency.start_turn("text")
            not_english = tools_mod.looks_non_english(text)
            self._tool_ctx.input_not_english = not_english
            self._tool_ctx.last_student_text = text
            log.info("session %s text.send chars=%d not_english=%s", self.session_id, len(text), not_english)
            barge = change = None
            if self.settings.mood_enabled:  # in-memory only: no await before the user item
                if self._active_response is not None and self._active_response not in self._cancelled:
                    barge = self._mood.on_barge_in(self._now())
                if not not_english:
                    change = self._mood.on_student_text(text)
            if await self._up_send(rt.encode_user_text(text.strip())):
                if self.mode == "voice":
                    # its echo comes back as a user transcript.final: already classified here, not twice
                    self._typed_echo.append(text.strip())
                if self.settings.mood_enabled:
                    await self._emit_mood(barge)
                    await self._emit_mood(change)
                    await self._mood_flush()
                await self._up_send(self._not_english_create() if not_english else rt.encode_response_create())
        elif t == "interrupt":
            played = msg.get("played_ms")
            if isinstance(played, bool) or not isinstance(played, (int, float)) or played < 0:
                await self._send(error_msg("bad_message", "played_ms must be a non-negative number"))
                return
            self._last_input = self._now()
            self._epoch += 1
            await self._interrupt(int(played))
        elif t == "session.end":
            self._finish("client")
        else:
            await self._send(error_msg("bad_message", "unknown message type"))

    async def _interrupt(self, played_ms: int) -> None:
        if self._active_response and self._active_response not in self._cancelled:
            self._cancelled.add(self._active_response)
            await self._up_send(rt.encode_response_cancel(self._active_response))
        if self._audio_item:
            heard = min(played_ms, self._audio_item_bytes // rt.AUDIO_BYTES_PER_MS)
            await self._up_send(rt.encode_truncate(self._audio_item, heard))
            log.info("session %s truncate audio_end_ms=%d", self.session_id, heard)
        if self.settings.mood_enabled:
            if self._audio_item and played_ms < self._audio_item_bytes // rt.AUDIO_BYTES_PER_MS:
                await self._barge_in_seen()
            if self._active_response is None:
                await self._mood_flush()

    async def _barge_in_seen(self, item_id: str | None = None, from_speech: bool = False) -> None:
        """Voice barge-in. With transcription it only records the time (and the speech item); that item's user
        transcript.final decides whether it counts (is_real_barge). Without TRANSCRIBE_MODEL there is no
        transcript: count it at once (old way)."""
        if not self.settings.transcribe_model or self.mode != "voice":
            await self._emit_mood(self._mood.on_barge_in(self._now()))
        elif from_speech or self._barge_pending is None:
            self._barge_pending = self._now()
            self._barge_item = item_id

    def _take_barge(self, item_id: str | None) -> float | None:
        """The pending barge-in time if this transcript belongs to it (same item, or either id unknown), cleared."""
        if self._barge_pending is None:
            return None
        if self._barge_item is not None and item_id is not None and item_id != self._barge_item:
            return None  # a transcript of another (earlier) item: keep waiting for the barging one
        ts, self._barge_pending, self._barge_item = self._barge_pending, None, None
        return ts

    # ---------- upstream -> client ----------
    async def _upstream_loop(self) -> None:
        assert self.upstream is not None
        while self._end_reason is None:
            try:
                raw = await self.upstream.recv()
            except Exception as exc:
                log.warning("upstream closed: %s", type(exc).__name__)
                await self._fail_upstream()
                return
            try:
                event = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            await self._handle_upstream(event)

    async def _handle_upstream(self, event: dict) -> None:
        tr = rt.translate(event)
        sig = tr.signal
        if sig is not None:
            k = sig.kind
            if k in (rt.AUDIO_DELTA, rt.TEXT_DELTA, rt.RESPONSE_PART_DONE) and sig.response_id in self._cancelled:
                # stale output of a cancelled (barged-in) response; its final transcript may hold unheard words,
                # so the client keeps only the deltas that arrived before the cancel
                return
            if k == rt.SPEECH_STARTED:
                self._last_input = self._now()
                self._epoch += 1
                self._tool_ctx.input_not_english = False  # new speech; set again when its transcript arrives
                self._tool_ctx.last_student_text = None
                self._transcript_ready.clear()
                if (self.settings.mood_enabled and self._active_response
                        and self._active_response not in self._cancelled and self._audio_item_bytes > 0):
                    await self._barge_in_seen(sig.item_id, from_speech=True)
            elif k == rt.SPEECH_STOPPED:
                self.latency.start_turn("voice")
            elif k == rt.COMMITTED:
                self.latency.start_turn("voice", only_if_idle=True)
                if sig.item_id:
                    self._committed_at[sig.item_id] = self._now()
            elif k == rt.RESPONSE_CREATED:
                self._active_response = sig.response_id
                if sig.response_id:
                    self.latency.bind(sig.response_id)
                    self._resp_turn[sig.response_id] = self.latency.turns
                    self._resp_epoch[sig.response_id] = self._epoch
                    self._resp_created[sig.response_id] = self._now()
                    self._resp_mood_ver[sig.response_id] = self._mood.version
                    if self._followup_pending is not None:
                        self._followup_ids.add(sig.response_id)
                        self._followup_pending = None
            elif k == rt.TOOL_CALL_STARTED:
                rid = sig.response_id
                if rid and rid not in self._tool_started:
                    self._tool_started[rid] = self._resp_created.get(rid, self._now())
            elif k == rt.AUDIO_DELTA:
                if self._counts_for_turn(sig.response_id):
                    self.latency.mark_audio()
                if sig.item_id != self._audio_item:
                    self._audio_item = sig.item_id
                    self._audio_item_bytes = 0
                self._audio_item_bytes += sig.n_bytes
            elif k == rt.TEXT_DELTA:
                if self._counts_for_turn(sig.response_id):
                    self.latency.mark_text()
            elif k == rt.RESPONSE_DONE:
                if self._needs_transcript(sig):
                    self._defer_response_done(sig)
                else:
                    await self._on_response_done(sig)
            elif k == rt.ERROR:
                if rt.is_benign_error(sig):
                    return
                if await self._own_event_error(sig):
                    return
                log.warning("upstream error code=%s", sig.code)
                await self._send(error_msg("upstream_error", sig.message or "upstream error"))
                return
        for m in tr.messages:
            if m.get("type") == "transcript.final" and m.get("role") == "user" and isinstance(m.get("text"), str):
                # voice: the transcript may arrive before the tool call (best effort; text mode sets it on send)
                if self.mode == "voice" and m["text"] in self._typed_echo:
                    self._typed_echo.remove(m["text"])  # typed in a voice session: handled at text.send
                elif self.mode == "voice":
                    self._tool_ctx.input_not_english = tools_mod.looks_non_english(m["text"])
                    self._log_transcript_lag(m.get("item_id"))
                    self._tool_ctx.last_student_text = m["text"]
                    self._transcript_ready.set()
                    if self.settings.mood_enabled:
                        ts = self._take_barge(m.get("item_id"))
                        if ts is not None:
                            if is_real_barge(m["text"]):  # noise and fragments ("Eh?", "I...") never count
                                await self._emit_mood(self._mood.on_barge_in(ts))
                        # mid-reply transcript: affects the NEXT reply; flushed now only if no response is active
                        if not self._tool_ctx.input_not_english:
                            await self._emit_mood(self._mood.on_student_text(m["text"]))
                        if self._active_response is None:
                            await self._mood_flush()
            elif m.get("type") == "transcript.final" and m.get("role") == "patient" and isinstance(m.get("text"), str):
                self._check_ledger(m["text"])
                self._patient_lines.append(m["text"])
            await self._send(m)

    def _counts_for_turn(self, response_id: str | None) -> bool:
        """Output of an older response (superseded by new speech) must not time the new turn."""
        return self.latency.owns(response_id, self._resp_turn.keys())

    def _check_ledger(self, reply: str) -> None:
        """Log-only (the audio is already out in voice): numbers, medicines and locked facts vs what may be known."""
        try:
            found = self._ledger.check(reply, self._tool_ctx.last_student_text or "", self._tool_ctx.revealed)
        except Exception as exc:  # a checker bug must never touch the session
            log.error("session %s ledger failed: %s", self.session_id, type(exc).__name__)
            return
        for v in found:
            log.warning("session %s ledger %s value=%s fact_id=%s", self.session_id, v.kind, v.value, v.fact_id or "-")

    def _not_english_create(self) -> dict:
        tool_choice = "none" if self._followup_tool_choice else None
        self._not_english_seq += 1
        return rt.encode_response_create(self._base_prompt + "\n\n" + NOT_ENGLISH_REPLY, tool_choice,
                                         f"{NOT_ENGLISH_PREFIX}{self._not_english_seq}")

    def _log_transcript_lag(self, item_id: str | None) -> None:
        """Voice: audio committed -> transcript completed (decides whether classifying before the reply pays)."""
        t = self._committed_at.pop(item_id, None) if item_id else None
        if t is None:
            return
        lag = round((self._now() - t) * 1000)
        self.latency.mark_transcript_lag(lag)
        log.info("session %s transcript_lag_ms=%d", self.session_id, lag)

    def _needs_transcript(self, sig: rt.Signal) -> bool:
        """Voice: a reveal_fact call arrived before the student's transcript (the reveal gate needs it)."""
        return (self.mode == "voice" and self._tools_on and self._tool_ctx.last_student_text is None
                and self.settings.transcript_wait_ms > 0
                and any(c.get("name") == "reveal_fact" for c in sig.function_calls or []))

    def _defer_response_done(self, sig: rt.Signal) -> None:
        """Handle this response.done once the transcript arrives (or after transcript_wait_ms), without
        blocking the upstream loop that delivers the transcript. Same as the done arriving a little later."""
        self._tool_started.pop(sig.response_id, None)  # the wait must not trip the tool timeout
        task = asyncio.create_task(self._deferred_response_done(sig))
        self._deferred.add(task)
        task.add_done_callback(self._deferred.discard)

    async def _deferred_response_done(self, sig: rt.Signal) -> None:
        start = self._now()
        try:
            await asyncio.wait_for(self._transcript_ready.wait(), self.settings.transcript_wait_ms / 1000)
        except asyncio.TimeoutError:
            pass
        log.info("session %s reveal waited %d ms for transcript (arrived=%s)", self.session_id,
                 round((self._now() - start) * 1000), self._tool_ctx.last_student_text is not None)
        try:
            await self._on_response_done(sig)
        except Exception as exc:  # a bug here must not leave the turn hanging silently
            log.error("session %s deferred response.done failed: %s", self.session_id, type(exc).__name__)

    async def _on_response_done(self, sig: rt.Signal) -> None:
        outcome = await self._response_done_inner(sig)
        if self.settings.mood_enabled:
            ver = self._resp_mood_ver.pop(sig.response_id, None)
            if outcome == "reply" and sig.spoke:
                await self._emit_mood(self._mood.on_reply_done(carried=(ver == self._mood.version)))
            if outcome != "followup" and self._active_response is None:
                await self._mood_flush()

    async def _response_done_inner(self, sig: rt.Signal) -> str:
        """Returns "followup" | "reply" (this turn's own, not cancelled) | "cancelled" | "stale"."""
        rid = sig.response_id
        rt.accumulate_usage(self.usage, sig.usage)
        if self._active_response == rid:
            self._active_response = None
        cancelled = (rid in self._cancelled) or sig.status == "cancelled"
        if not cancelled:
            await self._report_bad_status(sig)
        owns = self.latency.owns(rid, self._resp_turn.keys())
        self._tool_started.pop(rid, None)
        timed_out = rid in self._timed_out
        self._timed_out.discard(rid)
        created = self._resp_created.pop(rid, None)
        epoch = self._resp_epoch.pop(rid, None)
        is_followup = rid in self._followup_ids
        self._followup_ids.discard(rid)
        if is_followup:
            if sig.spoke and not cancelled:
                self._spoken_reveals |= self._pending_reveals
            self._pending_reveals = set()
        if self._tools_on and (sig.function_calls or timed_out):
            if await self._on_tool_calls(sig, cancelled, timed_out, is_followup, owns, created, epoch):
                self._resp_turn.pop(rid, None)
                self._cancelled.discard(rid)
                return "followup"  # the turn continues in the follow-up response
        turn = self._resp_turn.pop(rid, None) if rid else None
        self._cancelled.discard(rid)
        if owns:
            record = self.latency.finish(cancelled=cancelled)
        elif cancelled:
            # superseded: a newer turn is already running, so only log this response as cancelled
            record = self.latency.cancelled_record(turn if turn is not None else self.latency.turns)
        else:
            log.info("session %s stale response.done ignored for latency (status=%s)", self.session_id, sig.status)
            return "stale"
        outcome = "reply" if owns and not cancelled else "cancelled" if cancelled else "stale"
        if record is None:
            return outcome
        if not record.get("cancelled"):
            await self._send({"type": "latency", **{k: record.get(k) for k in LATENCY_CLIENT_KEYS}})
        log.info("session %s turn=%d ttfa_ms=%s ttft_ms=%s cancelled=%s status=%s", self.session_id, record["turn"],
                 record["ttfa_ms"], record["ttft_ms"], record.get("cancelled"), sig.status)
        try:
            append_jsonl(self.settings.latency_log_path, self.session_id, record)
        except OSError as exc:
            log.warning("latency log write failed: %s", type(exc).__name__)
        return outcome

    async def _report_bad_status(self, sig: rt.Signal) -> None:
        """failed / incomplete (not our own cancel) must not be silent. Contract form: error/upstream_error."""
        if sig.status == "incomplete" and sig.reason == "max_output_tokens":
            log.warning("session %s response hit max_output_tokens (raise MAX_OUTPUT_TOKENS?)", self.session_id)
            return
        if sig.status == "failed":
            message = sig.message or "the voice service could not answer"
        elif sig.status == "incomplete":
            message = rt.sanitize_error_message(f"response cut off ({sig.reason or 'unknown reason'})")
        else:
            return
        log.warning("session %s response %s code=%s reason=%s", self.session_id, sig.status, sig.code, sig.reason)
        await self._send(error_msg("upstream_error", message[: rt.MAX_ERROR_MESSAGE]))

    # ---------- mood ----------
    async def _emit_mood(self, change: MoodChange | None) -> None:
        if change is None:
            return
        await self._send({"type": "patient_state", "emotion": change.emotion, "intensity": change.intensity,
                          "trigger": change.trigger})
        log.info("session %s mood emotion=%s intensity=%d trigger=%s", self.session_id, change.emotion,
                 change.intensity, change.trigger)  # enums only, never text

    async def _mood_flush(self) -> None:
        """Send the current note (one append-only system item) and, in voice, the output speed, if changed.
        Callers flush only when no response is active (speed may change only between model turns)."""
        if not self.settings.mood_enabled:
            return
        n = self._mood.note()
        if n != self._mood_note_sent and self._mood_notes_ok and self._mood_notes < MAX_NOTES:
            self._mood_seq += 1
            await self._up_send(rt.encode_system_note(n, f"{MOOD_NOTE_PREFIX}{self._mood_seq}"))
            self._mood_note_sent = n
            self._mood_notes += 1
        if self.mode == "voice" and self._mood_speed_ok:
            s = self._mood.speed()
            if s != self._mood_speed_sent:
                await self._up_send(rt.encode_speed_update(s, f"{MOOD_SPEED_PREFIX}{self._mood_seq}"))
                self._mood_speed_sent = s

    # ---------- tool turns (actor + director) ----------
    async def _on_tool_calls(self, sig: rt.Signal, cancelled: bool, timed_out: bool, is_followup: bool,
                             owns: bool, created: float | None, epoch: int | None) -> bool:
        """Answer every function call (no orphans), then maybe send the follow-up reply.
        Returns True if a follow-up was sent (the student turn stays open for it)."""
        calls = sig.function_calls
        tool_ms = round((self._now() - created) * 1000) if created is not None else None
        if self._rounds_turn != self.latency.turns:
            self._rounds_turn, self._rounds = self.latency.turns, 0
        rounds_left = self._rounds < self.settings.max_tool_rounds
        blocked = ("timeout" if timed_out else "cancelled" if cancelled else
                   "followup" if is_followup else None if rounds_left else "rounds")
        if blocked:
            results = [(c.get("call_id") or "", tools_mod.fail(blocked)) for c in calls]
        else:
            results = tools_mod.dispatch(calls, self._tool_ctx)
        for call_id, res in results:
            if call_id:
                self._fco_seq += 1
                await self._up_send(rt.encode_function_output(call_id, res.output,
                                                              event_id=f"{FUNCTION_OUTPUT_PREFIX}{self._fco_seq}"))
            if res.log:  # enum values only, never transcript text
                log.info("session %s appraise category=%s severity=%s emotion=%s intensity=%s tool_ms=%s",
                         self.session_id, res.log["category"], res.log["severity"], res.log["emotion"],
                         res.log["intensity"], tool_ms)
            elif res.debug is not None:  # reveal_fact: fact id (closed enum) only, never the text
                log.info("session %s reveal fact_id=%s ok=%s repeat=%s tool_ms=%s%s", self.session_id,
                         res.debug.get("fact_id") or "-", res.debug["ok"], res.debug["repeat"], tool_ms,
                         f" reason={res.debug['reason']}" if res.debug.get("reason") else "")
                if self.settings.debug_events:
                    await self._send({"type": "debug.reveal", "fact_id": res.debug.get("fact_id") or "",
                                      "ok": res.debug["ok"], "repeat": res.debug["repeat"]})
            elif res.output.get("ok") is False:
                log.info("session %s tool call not applied: %s tool_ms=%s", self.session_id,
                         res.output.get("error"), tool_ms)
        directives = [r.directive for _, r in results if r.directive is not None]
        directive = max(directives, key=lambda d: d.intensity) if directives else None
        if directive is not None:
            if self.settings.mood_enabled:
                await self._emit_mood(self._mood.on_directive(directive))
            else:
                await self._send({"type": "patient_state", "emotion": directive.emotion,
                                  "intensity": directive.intensity, "trigger": "appraise"})
        if owns:
            self.latency.mark_tool(len(calls), tool_ms)  # counted in this turn's latency record either way
            if sig.spoke and calls:
                # The actor spoke a preamble ("let me think...") AND called a tool: the real answer still
                # needs the follow-up, so spoke no longer suppresses it.
                log.warning("session %s tool call with preamble", self.session_id)
                self.latency.mark_preamble()
        if not owns or not rounds_left:
            return False  # stale response / loop guard: no follow-up
        if cancelled and not timed_out:
            return False  # barge-in: the student's new turn gets its own response
        if epoch is not None and epoch != self._epoch:
            return False  # the student spoke or typed during the tool wait
        self._rounds += 1
        instructions = (render_reply_instructions(self._base_prompt, directive.delivery, directive.content_hint,
                                                  directive.vocal)
                        if directive is not None else None)
        if self.settings.mood_enabled:
            await self._mood_flush()
        self._pending_reveals = {r.debug["fact_id"] for _, r in results if r.debug and r.debug["ok"]}
        await self._send_followup(instructions)
        return True

    async def _send_followup(self, instructions: str | None) -> None:
        self._followup_seq += 1
        eid = f"{FOLLOWUP_PREFIX}{self._followup_seq}"
        tool_choice = "none" if self._followup_tool_choice else None
        self._followup_pending = {"event_id": eid, "instructions": instructions, "tool_choice": tool_choice}
        await self._up_send(rt.encode_response_create(instructions, tool_choice, eid))

    async def _own_event_error(self, sig: rt.Signal) -> bool:
        """Errors caused by our own control events are handled here, never shown to the client.
        Follow-up rejected: retry without tool_choice (UNVERIFIED field), then bare."""
        eid = sig.event_id or ""
        if eid.startswith(MOOD_SPEED_PREFIX):
            self._mood_speed_ok = False
            log.warning("session %s mood speed update rejected (code=%s); no more speed updates", self.session_id,
                        sig.code)
            return True
        if eid.startswith(MOOD_NOTE_PREFIX):
            self._mood_notes_ok = False
            log.warning("session %s mood note rejected (code=%s); no more notes", self.session_id, sig.code)
            return True
        if eid.startswith(NOT_ENGLISH_PREFIX):
            if self._followup_tool_choice:
                self._followup_tool_choice = False
                log.warning("session %s not-English reply rejected (code=%s); retrying without tool_choice",
                            self.session_id, sig.code)
                await self._up_send(self._not_english_create())
                return True
            return False
        if eid.startswith(FUNCTION_OUTPUT_PREFIX):
            log.warning("session %s function_call_output rejected: code=%s", self.session_id, sig.code)
            return True
        p = self._followup_pending
        if p is None or (eid and eid != p["event_id"]):
            return False
        if p["tool_choice"]:
            self._followup_tool_choice = False
            log.warning("session %s follow-up rejected (code=%s); retrying without tool_choice", self.session_id, sig.code)
            await self._send_followup(p["instructions"])
            return True
        if p["instructions"]:
            log.warning("session %s follow-up rejected (code=%s); retrying without directive", self.session_id, sig.code)
            await self._send_followup(None)
            return True
        self._followup_pending = None
        return False

    async def _check_tool_timeouts(self, now: float) -> None:
        limit = self.settings.tool_timeout_ms / 1000
        for rid, t in list(self._tool_started.items()):
            if now - t >= limit and rid not in self._timed_out:
                self._timed_out.add(rid)
                self._cancelled.add(rid)
                log.warning("session %s tool response timed out after %d ms; cancelling", self.session_id,
                            self.settings.tool_timeout_ms)
                await self._up_send(rt.encode_response_cancel(rid))

    # ---------- caps ----------
    async def _watchdog(self) -> None:
        tick = max(0.05, min(0.5, self.settings.idle_timeout_seconds / 4, self.settings.max_session_seconds / 4,
                             self.settings.tool_timeout_ms / 4000))
        while self._end_reason is None:
            await asyncio.sleep(tick)
            now = self._now()
            if now - self._started >= self.settings.max_session_seconds:
                self._finish("timeout")
            elif now - self._last_input >= self.settings.idle_timeout_seconds:
                self._finish("idle")
            else:
                await self._check_tool_timeouts(now)
