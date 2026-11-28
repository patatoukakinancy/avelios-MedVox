"""S1: silent failures + latency hygiene, against a FAKE upstream (no network)."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main
from app import session as session_mod
from app.latency import LatencyTracker
from tests.test_ws_session import AUDIO_100MS, harness, recv_until, text_reply  # noqa: F401 (fixture import)

URL_VOICE = "/ws/session?patient_id=case_01&mode=voice"
URL_TEXT = "/ws/session?patient_id=case_01&mode=text"
SYNC = {"type": "conversation.item.input_audio_transcription.completed", "item_id": "sync", "transcript": "SYNC"}


def done(rid, status, details=None):
    resp = {"id": rid, "status": status, "usage": {"total_tokens": 1}}
    if details is not None:
        resp["status_details"] = details
    return {"type": "response.done", "response": resp}


def run_voice(harness, events, tail=None):
    """Send one audio.append; the fake upstream answers with `events` then a SYNC marker. Returns client msgs."""
    def script(ev):
        if ev["type"] == "input_audio_buffer.append":
            return events + [SYNC]
        return text_reply(ev)
    harness["script"] = script
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        msgs = recv_until(ws, "transcript.final")
        ws.send_json({"type": "session.end"})
        msgs += recv_until(ws, "session.ended")
    return msgs


def log_lines(harness):
    p = harness["settings"].latency_log_path
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


@pytest.fixture
def fake_clock(monkeypatch):
    t = [0.0]

    def clock():
        t[0] += 0.1
        return t[0]
    monkeypatch.setattr(session_mod, "LatencyTracker", lambda **kw: LatencyTracker(clock=clock, **kw))


# ---------- 1) failed / incomplete are not silent ----------

def test_failed_response_sends_sanitised_error_and_session_lives(harness):
    secret = "sk-" + "Z" * 40
    msgs = run_voice(harness, [
        {"type": "response.created", "response": {"id": "r1"}},
        done("r1", "failed", {"type": "failed", "error": {"type": "server_error", "code": "server_error",
                                                          "message": "boom " + secret + " " + "x" * 300}}),
    ])
    errs = [m for m in msgs if m["type"] == "error"]
    assert len(errs) == 1 and errs[0]["code"] == "upstream_error"
    assert len(errs[0]["message"]) <= 120 and "ZZZZ" not in errs[0]["message"] and "sk-" not in errs[0]["message"]
    assert msgs[-1]["type"] == "session.ended" and msgs[-1]["reason"] == "client"


def test_failed_without_details_still_reports(harness):
    msgs = run_voice(harness, [{"type": "response.created", "response": {"id": "r1"}}, done("r1", "failed")])
    errs = [m for m in msgs if m["type"] == "error"]
    assert len(errs) == 1 and errs[0]["code"] == "upstream_error" and errs[0]["message"]


def test_incomplete_other_reason_reports(harness):
    msgs = run_voice(harness, [{"type": "response.created", "response": {"id": "r1"}},
                               done("r1", "incomplete", {"type": "incomplete", "reason": "content_filter"})])
    errs = [m for m in msgs if m["type"] == "error"]
    assert len(errs) == 1 and "content_filter" in errs[0]["message"] and len(errs[0]["message"]) <= 120


def test_incomplete_max_output_tokens_only_warns(harness, caplog):
    with caplog.at_level(logging.WARNING, logger="medvox.session"):
        msgs = run_voice(harness, [{"type": "response.created", "response": {"id": "r1"}},
                                   done("r1", "incomplete", {"type": "incomplete", "reason": "max_output_tokens"})])
    assert not [m for m in msgs if m["type"] == "error"]
    assert any("max_output_tokens" in r.getMessage() for r in caplog.records)


def test_own_interrupt_never_sends_error(harness):
    def script(ev):
        if ev["type"] == "response.create":
            return [{"type": "response.created", "response": {"id": "r1"}},
                    {"type": "response.output_audio.delta", "response_id": "r1", "item_id": "a1", "delta": AUDIO_100MS}]
        if ev["type"] == "response.cancel":
            # upstream may report our own cancel as cancelled OR incomplete: neither is an error
            return [done("r1", "incomplete", {"type": "incomplete", "reason": "client_cancelled"}), SYNC]
        return text_reply(ev)
    harness["script"] = script
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.send", "text": "hi"})
        recv_until(ws, "audio.delta")
        ws.send_json({"type": "interrupt", "played_ms": 10})
        msgs = recv_until(ws, "transcript.final")
        ws.send_json({"type": "session.end"})
        msgs += recv_until(ws, "session.ended")
    assert not [m for m in msgs if m["type"] == "error"]


def test_upstream_cancelled_status_never_sends_error(harness):
    msgs = run_voice(harness, [{"type": "response.created", "response": {"id": "r1"}},
                               done("r1", "cancelled", {"type": "cancelled", "reason": "turn_detected"})])
    assert not [m for m in msgs if m["type"] == "error"]


# ---------- 2) cancelled latency records ----------

def test_cancelled_response_writes_cancelled_record_no_ttfa(harness):
    msgs = run_voice(harness, [
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.output_audio.delta", "response_id": "r1", "item_id": "a1", "delta": AUDIO_100MS},
        done("r1", "cancelled", {"type": "cancelled", "reason": "turn_detected"}),
    ])
    assert not [m for m in msgs if m["type"] == "latency"]  # no normal latency message to the client
    lines = log_lines(harness)
    assert len(lines) == 1
    assert lines[0]["cancelled"] is True and lines[0]["ttfa_ms"] is None and lines[0]["ttft_ms"] is None


def test_no_audio_response_never_logs_ttfa_0_or_1(harness, fake_clock):
    """A newer turn starts; a stale delta of the old response arrives; the new response produces no audio."""
    msgs = run_voice(harness, [
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u2"},  # new speech: turn restarts
        {"type": "response.output_audio.delta", "response_id": "r1", "item_id": "a1", "delta": AUDIO_100MS},  # stale
        {"type": "response.output_audio_transcript.delta", "response_id": "r1", "item_id": "a1", "delta": "x"},
        {"type": "response.created", "response": {"id": "r2"}},
        done("r2", "completed"),
    ])
    lat = [m for m in msgs if m["type"] == "latency"]
    assert len(lat) == 1 and lat[0]["ttfa_ms"] is None and lat[0]["ttft_ms"] is None
    for rec in log_lines(harness):
        assert rec["ttfa_ms"] not in (0, 1) and rec["ttft_ms"] not in (0, 1)


# ---------- 3) issue #12: new response starts before the old one's response.done ----------

def test_old_done_after_new_response_started_does_not_finish_new_turn(harness, fake_clock):
    msgs = run_voice(harness, [
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.output_audio.delta", "response_id": "r1", "item_id": "a1", "delta": AUDIO_100MS},
        {"type": "input_audio_buffer.speech_started", "item_id": "u2"},
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u2"},
        {"type": "response.created", "response": {"id": "r2"}},          # new response BEFORE old done
        done("r1", "cancelled", {"type": "cancelled", "reason": "turn_detected"}),
        {"type": "response.output_audio.delta", "response_id": "r2", "item_id": "a2", "delta": AUDIO_100MS},
        done("r2", "completed"),
    ])
    lat = [m for m in msgs if m["type"] == "latency"]
    assert len(lat) == 1 and isinstance(lat[0]["ttfa_ms"], int) and lat[0]["ttfa_ms"] >= 100  # r2's own audio
    lines = log_lines(harness)
    assert [bool(l["cancelled"]) for l in lines] == [True, False]
    assert lines[0]["ttfa_ms"] is None and isinstance(lines[1]["ttfa_ms"], int)
    assert not [m for m in msgs if m["type"] == "error"]


def test_old_completed_done_after_new_turn_started_is_ignored(harness, fake_clock):
    msgs = run_voice(harness, [
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u2"},
        done("r1", "completed"),                                         # stale, must not close turn 1b
        {"type": "response.created", "response": {"id": "r2"}},
        {"type": "response.output_audio.delta", "response_id": "r2", "item_id": "a2", "delta": AUDIO_100MS},
        done("r2", "completed"),
    ])
    lat = [m for m in msgs if m["type"] == "latency"]
    assert len(lat) == 1 and isinstance(lat[0]["ttfa_ms"], int)


# ---------- tracker unit ----------

def test_tracker_cancelled_finish_has_null_timings():
    t = [0.0]
    lt = LatencyTracker(clock=lambda: t[0], vad_silence_ms=500)
    lt.start_turn("voice")
    lt.bind("r1")
    t[0] = 0.4
    lt.mark_audio()
    rec = lt.finish(cancelled=True)
    assert rec == {"turn": 1, "ttfa_ms": None, "ttft_ms": None, "vad_silence_ms": 500, "cancelled": True}
    assert lt.finish() is None


def test_tracker_owns_rules():
    lt = LatencyTracker(clock=lambda: 0.0)
    assert not lt.owns("r1")  # inactive
    lt.start_turn("text")
    assert lt.owns("r1") and not lt.owns("r1", {"r1"})  # unbound: only unknown responses count
    lt.bind("r2")
    assert lt.owns("r2") and not lt.owns("r1")
