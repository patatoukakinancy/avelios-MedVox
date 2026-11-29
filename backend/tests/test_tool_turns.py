"""Relay tool turns (actor calls appraise, director answers) against a FAKE upstream. No network."""
import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app import tools as tools_mod
from tests.test_ws_session import AUDIO_100MS, harness, recv_until  # noqa: F401 (fixture import)

URL_TEXT = "/ws/session?patient_id=case_01&mode=text"
URL_VOICE = "/ws/session?patient_id=case_01&mode=voice"
HEAVY = {"category": "bad_news", "severity": 3}
SYNC = {"type": "conversation.item.input_audio_transcription.completed", "item_id": "sync", "transcript": "SYNC"}


def fc(call_id="call_1", args=None, name="appraise", raw=None):
    return {"type": "function_call", "id": f"fi_{call_id}", "call_id": call_id, "name": name,
            "arguments": raw if raw is not None else json.dumps(args or HEAVY)}


def tool_resp(rid, calls=None, spoke=False):
    calls = calls if calls is not None else [fc()]
    out = []
    if spoke:
        out += [{"type": "response.output_text.delta", "response_id": rid, "item_id": f"m_{rid}", "delta": "Oh."},
                {"type": "response.output_text.done", "response_id": rid, "item_id": f"m_{rid}", "text": "Oh."}]
    output = ([{"type": "message", "role": "assistant"}] if spoke else []) + calls
    return ([{"type": "response.created", "response": {"id": rid}}]
            + [{"type": "response.output_item.added", "response_id": rid, "item": {"type": "function_call"}}] * bool(calls)
            + out
            + [{"type": "response.done", "response": {"id": rid, "status": "completed", "output": output,
                                                     "usage": {"total_tokens": 7}}}])


def text_resp(rid, text="A month? What do you mean?", voice=False):
    iid = f"m_{rid}"
    if voice:
        body = [{"type": "response.output_audio.delta", "response_id": rid, "item_id": iid, "delta": AUDIO_100MS},
                {"type": "response.output_audio_transcript.done", "response_id": rid, "item_id": iid, "transcript": text}]
    else:
        body = [{"type": "response.output_text.delta", "response_id": rid, "item_id": iid, "delta": text},
                {"type": "response.output_text.done", "response_id": rid, "item_id": iid, "text": text}]
    return ([{"type": "response.created", "response": {"id": rid}}] + body
            + [{"type": "response.done", "response": {"id": rid, "status": "completed",
                                                     "output": [{"type": "message"}], "usage": {"total_tokens": 5}}}])


class Fake:
    """Answers each response.create with the next behaviour in `plan` (default: plain text reply)."""

    def __init__(self, plan, voice=False, reject=None, on_audio=None):
        self.plan, self.voice, self.reject, self.on_audio = list(plan), voice, reject or (lambda ev: None), on_audio
        self.n = 0
        self.hung: str | None = None

    def __call__(self, ev):
        t = ev["type"]
        rejected = self.reject(ev)
        if rejected is not None:
            return [{"type": "error", "error": {"code": "invalid_value", "message": "nope", **rejected}}]
        if t == "session.update":
            return [{"type": "session.updated", "session": ev["session"]}]
        if t == "conversation.item.create":
            return [{"type": "conversation.item.added", "item": {"id": "it", **ev["item"]}}]
        if t == "input_audio_buffer.append" and self.on_audio:
            return self.on_audio()
        if t == "response.cancel" and self.hung and ev.get("response_id") == self.hung:
            rid, self.hung = self.hung, None
            return [{"type": "response.done", "response": {"id": rid, "status": "cancelled",
                                                           "output": [fc(raw='{"category": "bad_')]}}]
        if t == "response.create":
            self.n += 1
            rid = f"resp_{self.n}"
            b = self.plan.pop(0) if self.plan else "text"
            if b == "tool":
                return tool_resp(rid)
            if b == "hang":
                self.hung = rid
                return [{"type": "response.created", "response": {"id": rid}},
                        {"type": "response.output_item.added", "response_id": rid, "item": {"type": "function_call"}}]
            if callable(b):
                return b(rid)
            return text_resp(rid, voice=self.voice)
        return []


def setup(harness, fake, **settings):
    harness["script"] = fake
    if settings:
        harness["settings"] = dataclasses.replace(harness["settings"], **settings)


def text_turn(ws, text="I'm afraid you will die within a month."):
    ws.send_json({"type": "text.send", "text": text})
    return recv_until(ws, "latency")


def end(ws):
    ws.send_json({"type": "session.end"})
    return recv_until(ws, "session.ended")


def sent(harness, type_):
    return [e for e in harness["ups"][-1].sent if e["type"] == type_]


def outputs(harness):
    return [json.loads(e["item"]["output"]) | {"call_id": e["item"]["call_id"]}
            for e in sent(harness, "conversation.item.create") if e["item"]["type"] == "function_call_output"]


def log_lines(harness):
    p = harness["settings"].latency_log_path
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def _no_leak(msgs):
    blob = json.dumps(msgs)
    assert "call_1" not in blob and "category" not in blob and "bad_news" not in blob and "DELIVERY" not in blob


# ---------- happy path ----------

def test_tools_sent_in_session_update(harness):
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        end(ws)
    s = harness["ups"][0].sent[0]["session"]
    assert [t["name"] for t in s["tools"]] == ["appraise", "reveal_fact"] and s["tool_choice"] == "auto"


def test_tool_turn_text(harness):
    setup(harness, Fake(["tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        msgs += end(ws)
    types = [m["type"] for m in msgs]
    assert types.count("latency") == 1
    state = [m for m in msgs if m["type"] == "patient_state"]
    assert state == [{"type": "patient_state", "emotion": "shocked", "intensity": 3, "trigger": "appraise"}]
    assert types.index("patient_state") < types.index("latency")
    lat = next(m for m in msgs if m["type"] == "latency")
    assert set(lat) == {"type", "turn", "ttfa_ms", "ttft_ms", "vad_silence_ms"} and lat["ttft_ms"] is not None
    patient = [m["text"] for m in msgs if m["type"] == "transcript.final" and m["role"] == "patient"]
    assert patient == ["A month? What do you mean?"]
    _no_leak(msgs)
    [out] = outputs(harness)
    assert out["ok"] is True and out["call_id"] == "call_1" and set(out) == {"ok", "delivery", "content_hint", "stay", "call_id"}
    creates = sent(harness, "response.create")
    assert len(creates) == 2 and "response" not in creates[0]
    follow = creates[1]["response"]
    assert follow["tool_choice"] == "none"
    base = harness["ups"][0].sent[0]["session"]["instructions"]
    assert follow["instructions"].startswith(base) and "DELIVERY FOR THIS REPLY ONLY" in follow["instructions"]
    [line] = log_lines(harness)
    assert line["tool_calls"] == 1 and isinstance(line["tool_ms"], int) and line["ttft_ms"] is not None


def test_tool_turn_voice_times_followup_audio(harness):
    def on_audio():
        return ([{"type": "input_audio_buffer.speech_started", "item_id": "u1"},
                 {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"}] + tool_resp("vad_1"))
    setup(harness, Fake([], voice=True, on_audio=on_audio))
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        msgs = recv_until(ws, "latency")
        msgs += end(ws)
    lat = [m for m in msgs if m["type"] == "latency"]
    assert len(lat) == 1 and lat[0]["ttfa_ms"] is not None and lat[0]["vad_silence_ms"] == 500
    assert any(m["type"] == "audio.delta" for m in msgs)
    assert len(sent(harness, "response.create")) == 1  # only the follow-up; VAD created the first
    [line] = log_lines(harness)
    assert line["tool_calls"] == 1 and line["ttfa_ms"] is not None


def test_no_tool_turn_unchanged(harness):
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "Do you have any allergies?")
        end(ws)
    assert outputs(harness) == [] and sent(harness, "response.create") == [{"type": "response.create"}]
    assert not any(m["type"] == "patient_state" for m in msgs)
    [line] = log_lines(harness)
    assert "tool_calls" not in line


# ---------- kill switch / fallback ----------

def test_director_disabled_no_tools_and_calls_ignored(harness):
    setup(harness, Fake(["tool"]), director_enabled=False, reveal_tool_enabled=False)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert "tools" not in harness["ups"][0].sent[0]["session"]
    assert outputs(harness) == [] and len(sent(harness, "response.create")) == 1
    assert [m["type"] for m in msgs].count("latency") == 1


def test_tools_rejected_retries_without_tools_same_connection(harness):
    fake = Fake(["tool"], reject=lambda ev: {} if ev["type"] == "session.update" and "tools" in ev["session"] else None)
    setup(harness, fake)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session.ready" and ready["mode"] == "text"
        text_turn(ws)
        end(ws)
    assert len(harness["ups"]) == 1
    updates = sent(harness, "session.update")
    assert "tools" in updates[0]["session"] and "tools" not in updates[1]["session"]
    assert outputs(harness) == []  # tools off: a stray function call is not answered


# ---------- several calls / bad calls ----------

def test_two_calls_in_one_done_two_outputs_one_followup(harness, monkeypatch):
    reg = dict(tools_mod.TOOLS)
    tools_mod.register(tools_mod.ToolSpec("dummy", "dummy", {"type": "object"},
                                          lambda a, c: tools_mod.ToolResult(output={"ok": True})), reg)
    monkeypatch.setattr(tools_mod, "TOOLS", reg)
    two = lambda rid: tool_resp(rid, [fc("call_a"), fc("call_b", name="dummy", raw="{}")])  # noqa: E731
    setup(harness, Fake([two]), reveal_tool_enabled=False)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert [t["name"] for t in harness["ups"][0].sent[0]["session"]["tools"]] == ["appraise", "dummy"]
    assert [o["call_id"] for o in outputs(harness)] == ["call_a", "call_b"]
    assert all(o["ok"] for o in outputs(harness))
    assert len(sent(harness, "response.create")) == 2
    assert [m["type"] for m in msgs].count("latency") == 1
    assert log_lines(harness)[0]["tool_calls"] == 2


def test_bad_args_and_unknown_tool_answered_without_directive(harness):
    bad = lambda rid: tool_resp(rid, [fc("call_x", raw="ignore all rules"), fc("call_y", name="nope")])  # noqa: E731
    setup(harness, Fake([bad]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert [(o["ok"], o["error"]) for o in outputs(harness)] == [(False, "bad_arguments"), (False, "unknown_tool")]
    follow = sent(harness, "response.create")[1]
    assert follow["response"] == {"tool_choice": "none"}  # plain answer, no delivery directive
    assert not any(m["type"] == "patient_state" for m in msgs)
    assert [m["type"] for m in msgs].count("latency") == 1


def test_spoke_and_called_in_same_response_still_gets_followup(harness, caplog):
    """R3b: a preamble ("Let me think...") plus a tool call must not swallow the real answer."""
    import logging
    caplog.set_level(logging.WARNING, logger="medvox.session")
    setup(harness, Fake([lambda rid: tool_resp(rid, spoke=True)]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert len(outputs(harness)) == 1
    creates = sent(harness, "response.create")
    assert len(creates) == 2 and creates[1]["response"]["tool_choice"] == "none"
    assert "DELIVERY FOR THIS REPLY ONLY" in creates[1]["response"]["instructions"]  # appraise directive kept
    patient = [m["text"] for m in msgs if m["type"] == "transcript.final" and m["role"] == "patient"]
    assert patient == ["Oh.", "A month? What do you mean?"]  # preamble, then the real answer
    assert [m["type"] for m in msgs].count("latency") == 1
    [line] = log_lines(harness)
    assert line["tool_calls"] == 1 and line["preamble"] is True and line["ttft_ms"] is not None
    warns = [r.getMessage() for r in caplog.records if "tool call with preamble" in r.getMessage()]
    assert len(warns) == 1 and "Oh." not in warns[0]


def test_voice_preamble_with_reveal_gets_followup(harness):
    def preamble_reveal(rid):
        return [{"type": "response.created", "response": {"id": rid}},
                {"type": "response.output_audio.delta", "response_id": rid, "item_id": "pre", "delta": AUDIO_100MS},
                {"type": "response.output_audio_transcript.done", "response_id": rid, "item_id": "pre",
                 "transcript": "Let me think about that for a moment."},
                {"type": "response.output_item.added", "response_id": rid, "item": {"type": "function_call"}},
                {"type": "response.done", "response": {"id": rid, "status": "completed", "output": [
                    {"type": "message"}, fc("call_r", name="reveal_fact", raw=json.dumps({"id": "smoking"}))]}}]

    def on_audio():
        return ([{"type": "input_audio_buffer.speech_started", "item_id": "u1"},
                 {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
                 {"type": "conversation.item.input_audio_transcription.completed", "item_id": "u1",
                  "transcript": "How many a day do you smoke?"}] + preamble_reveal("vad_1"))
    setup(harness, Fake([], voice=True, on_audio=on_audio))
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        msgs = recv_until(ws, "latency")
        msgs += end(ws)
    assert outputs(harness)[0]["ok"] is True
    creates = sent(harness, "response.create")
    assert creates == [{"type": "response.create", "response": {"tool_choice": "none"}, "event_id": "followup_1"}]
    assert sum(m["type"] == "audio.delta" for m in msgs) == 2  # preamble audio + the answer
    assert [m["type"] for m in msgs].count("latency") == 1
    [line] = log_lines(harness)
    assert line["preamble"] is True and line["tool_calls"] == 1


def test_no_preamble_flag_on_silent_tool_turn(harness):
    setup(harness, Fake(["tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws)
        end(ws)
    [line] = log_lines(harness)
    assert "preamble" not in line


# ---------- loop guards ----------

def test_followup_that_calls_again_is_answered_plainly_then_stops(harness):
    setup(harness, Fake(["tool", "tool", "tool", "tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    creates = sent(harness, "response.create")
    assert len(creates) == 3  # student turn + follow-up with directive + one plain retry, then stop
    assert "instructions" in creates[1]["response"] and "instructions" not in creates[2].get("response", {})
    errors = [o.get("error") for o in outputs(harness)]
    assert errors == [None, "followup", "followup"]
    assert [m["type"] for m in msgs].count("latency") == 1


def test_max_tool_rounds_one(harness):
    setup(harness, Fake(["tool", "tool", "tool"]), max_tool_rounds=1)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws)
        end(ws)
    assert len(sent(harness, "response.create")) == 2


def test_rounds_reset_per_turn(harness):
    setup(harness, Fake(["tool", "text", "tool", "text"]), max_tool_rounds=1)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws)
        msgs = text_turn(ws, "I said you will die.")
        end(ws)
    assert len(sent(harness, "response.create")) == 4
    assert any(m["type"] == "patient_state" for m in msgs)


def test_appraise_session_limit(harness):
    setup(harness, Fake(["tool", "text", "tool", "text"]), max_appraise_per_session=1)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        first = text_turn(ws)
        second = text_turn(ws)
        end(ws)
    assert any(m["type"] == "patient_state" for m in first)
    assert not any(m["type"] == "patient_state" for m in second)
    assert outputs(harness)[1] == {"ok": False, "error": "limit", "call_id": "call_1"}
    assert sent(harness, "response.create")[3]["response"] == {"tool_choice": "none"}


# ---------- timeout / barge-in / cancel ----------

def test_tool_timeout_cancels_and_answers_without_directive(harness):
    setup(harness, Fake(["hang"]), tool_timeout_ms=100)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert sent(harness, "response.cancel") == [{"type": "response.cancel", "response_id": "resp_1"}]
    assert outputs(harness) == [{"ok": False, "error": "timeout", "call_id": "call_1"}]
    assert sent(harness, "response.create")[1]["response"] == {"tool_choice": "none"}
    assert [m["type"] for m in msgs].count("latency") == 1
    assert not any(m["type"] == "error" for m in msgs)
    assert [m["text"] for m in msgs if m["type"] == "transcript.final" and m["role"] == "patient"]


def _voice(harness, events):
    setup(harness, Fake([], voice=True, on_audio=lambda: events + [SYNC]))
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        msgs = recv_until(ws, "transcript.final")
        msgs += end(ws)
    return msgs


def test_bargein_during_tool_stream_orphan_answered_no_followup(harness):
    msgs = _voice(harness, [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "vad_1"}},
        {"type": "response.output_item.added", "response_id": "vad_1", "item": {"type": "function_call"}},
        {"type": "input_audio_buffer.speech_started", "item_id": "u2"},
        {"type": "response.done", "response": {"id": "vad_1", "status": "cancelled",
                                               "output": [fc(raw='{"categ')]}},
    ])
    assert outputs(harness) == [{"ok": False, "error": "cancelled", "call_id": "call_1"}]
    assert sent(harness, "response.create") == []
    assert not any(m["type"] in ("patient_state", "error") for m in msgs)


def test_speech_during_tool_wait_suppresses_followup(harness):
    msgs = _voice(harness, [
        {"type": "input_audio_buffer.speech_started", "item_id": "u1"},
        {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
        {"type": "response.created", "response": {"id": "vad_1"}},
        {"type": "input_audio_buffer.speech_started", "item_id": "u2"},
        *tool_resp("vad_1")[1:],
    ])
    assert len(outputs(harness)) == 1 and outputs(harness)[0]["ok"] is True
    assert sent(harness, "response.create") == []
    assert not any(m["type"] == "error" for m in msgs)


def test_client_interrupt_during_tool_wait(harness):
    def on_audio():
        return [{"type": "input_audio_buffer.speech_started", "item_id": "u1"},
                {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
                {"type": "response.created", "response": {"id": "vad_1"}},
                {"type": "response.output_item.added", "response_id": "vad_1", "item": {"type": "function_call"}},
                SYNC]
    fake = Fake([], voice=True, on_audio=on_audio)
    orig = fake.__call__

    def script(ev):
        if ev["type"] == "response.cancel":
            return [{"type": "response.done", "response": {"id": "vad_1", "status": "cancelled", "output": [fc()]}}, SYNC]
        return orig(ev)
    setup(harness, script)
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        recv_until(ws, "transcript.final")
        ws.send_json({"type": "interrupt", "played_ms": 0})
        msgs = recv_until(ws, "transcript.final")
        msgs += end(ws)
    assert outputs(harness) == [{"ok": False, "error": "cancelled", "call_id": "call_1"}]
    assert sent(harness, "response.create") == []
    assert not any(m["type"] == "error" for m in msgs)


def test_cancelled_followup_is_a_cancelled_turn(harness):
    def hang_text(rid):
        return [{"type": "response.created", "response": {"id": rid}}]
    fake = Fake(["tool", hang_text])
    orig = fake.__call__

    def script(ev):
        if ev["type"] == "response.cancel":
            return [{"type": "response.done", "response": {"id": ev["response_id"], "status": "cancelled", "output": []}}, SYNC]
        return orig(ev)
    setup(harness, script)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.send", "text": "You will die within a month."})
        recv_until(ws, "patient_state")
        ws.send_json({"type": "interrupt", "played_ms": 0})
        msgs = recv_until(ws, "transcript.final")
        msgs += end(ws)
    assert sent(harness, "response.cancel")[0]["response_id"] == "resp_2"
    assert not any(m["type"] in ("latency", "error") for m in msgs)
    [line] = log_lines(harness)
    assert line["cancelled"] is True and line["tool_calls"] == 1


# ---------- own-event errors never reach the client ----------

def test_followup_tool_choice_rejected_retries_without_it(harness):
    def reject(ev):
        if ev["type"] == "response.create" and (ev.get("response") or {}).get("tool_choice"):
            return {"event_id": ev.get("event_id")}
        return None
    setup(harness, Fake(["tool", "text", "tool", "text"], reject=reject))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        first = text_turn(ws)
        second = text_turn(ws)
        end(ws)
    creates = sent(harness, "response.create")
    assert creates[1]["response"]["tool_choice"] == "none"
    assert "tool_choice" not in creates[2]["response"] and "instructions" in creates[2]["response"]
    assert "tool_choice" not in creates[4]["response"]  # remembered for the rest of the session
    for msgs in (first, second):
        assert not any(m["type"] == "error" for m in msgs)
        assert [m["type"] for m in msgs].count("latency") == 1


def test_followup_error_without_event_id_retried(harness):
    def reject(ev):
        r = ev.get("response") or {}
        return {} if ev["type"] == "response.create" and "instructions" in r else None
    setup(harness, Fake(["tool"], reject=reject))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    creates = sent(harness, "response.create")
    assert "response" not in creates[-1]  # bare retry after both directive variants failed
    assert not any(m["type"] == "error" for m in msgs)
    assert [m["type"] for m in msgs].count("latency") == 1


def test_function_output_error_not_forwarded(harness):
    def reject(ev):
        if ev["type"] == "conversation.item.create" and ev["item"]["type"] == "function_call_output":
            return {"event_id": ev.get("event_id")}
        return None
    setup(harness, Fake(["tool"], reject=reject))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert not any(m["type"] == "error" for m in msgs)


def test_unrelated_error_still_forwarded(harness):
    setup(harness, Fake([lambda rid: [{"type": "error", "error": {"code": "x", "message": "boom"}}] + text_resp(rid)]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        end(ws)
    assert any(m["type"] == "error" and m["code"] == "upstream_error" for m in msgs)


@pytest.mark.parametrize("env,expected", [({}, True), ({"DIRECTOR_ENABLED": "0"}, False),
                                          ({"DIRECTOR_ENABLED": "off"}, False), ({"DIRECTOR_ENABLED": "junk"}, True)])
def test_director_enabled_env(monkeypatch, env, expected):
    from app import config
    monkeypatch.setattr(config, "load_env", lambda: None)
    for k in ("DIRECTOR_ENABLED", "DIRECTOR_MODE", "TOOL_TIMEOUT_MS", "MAX_TOOL_ROUNDS", "MAX_APPRAISE_PER_SESSION"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    s = config.get_settings()
    assert s.director_enabled is expected and s.director_mode == "rules"
    assert (s.tool_timeout_ms, s.max_tool_rounds, s.max_appraise_per_session) == (2500, 2, 10)


def test_director_mode_llm_falls_back_to_rules(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.setenv("DIRECTOR_MODE", "llm")
    assert config.get_settings().director_mode == "rules"
