"""Adapter (M1): function tools, follow-up encoders, response.done function calls. No network."""
import json

from app import realtime_adapter as rt
from app.cases import load_case
from app.config import Settings

S = Settings(openai_api_key="sk-test-not-real", realtime_model="m", transcribe_model="tm")
TOOL = {"name": "appraise", "description": "d", "parameters": {"type": "object", "properties": {}}}


def test_no_tools_by_default():
    s = rt.build_session_update(load_case("case_01"), S, "voice")["session"]
    assert "tools" not in s and "tool_choice" not in s


def test_tools_in_session_update_both_modes():
    for mode in ("voice", "text"):
        s = rt.build_session_update(load_case("case_01"), S, mode, tools=[TOOL])["session"]
        assert s["tools"] == [{"type": "function", "name": "appraise", "description": "d",
                               "parameters": {"type": "object", "properties": {}}}]
        assert s["tool_choice"] == "auto"


def test_instructions_override_and_default():
    case = load_case("case_01")
    default = rt.build_session_update(case, S, "text")["session"]["instructions"]
    assert rt.build_session_update(case, S, "text", instructions=default)["session"]["instructions"] == default
    assert rt.build_session_update(case, S, "text", instructions="X")["session"]["instructions"] == "X"


def test_response_create_variants():
    assert rt.encode_response_create() == {"type": "response.create"}
    ev = rt.encode_response_create(instructions="I", tool_choice="none", event_id="e1")
    assert ev == {"type": "response.create", "response": {"instructions": "I", "tool_choice": "none"}, "event_id": "e1"}


def test_function_output_is_string():
    ev = rt.encode_function_output("call_1", {"ok": False, "error": "limit"})
    assert ev["type"] == "conversation.item.create"
    item = ev["item"]
    assert item["type"] == "function_call_output" and item["call_id"] == "call_1"
    assert isinstance(item["output"], str) and json.loads(item["output"]) == {"ok": False, "error": "limit"}


def test_instructions_update_is_partial():
    ev = rt.encode_instructions_update("NEW", event_id="mood_1")
    assert ev == {"type": "session.update", "session": {"type": "realtime", "instructions": "NEW"}, "event_id": "mood_1"}


def _done(output, status="completed"):
    return {"type": "response.done", "response": {"id": "r1", "status": status, "output": output}}


def test_response_done_function_calls():
    sig = rt.translate(_done([
        {"type": "function_call", "id": "i1", "call_id": "c1", "name": "appraise",
         "arguments": '{"category":"bad_news","severity":3}', "status": "completed"},
        {"type": "function_call", "call_id": "c2", "name": "other", "arguments": "{}"},
    ])).signal
    assert sig.kind == rt.RESPONSE_DONE and sig.spoke is False
    assert sig.function_calls == [
        {"call_id": "c1", "name": "appraise", "arguments": '{"category":"bad_news","severity":3}'},
        {"call_id": "c2", "name": "other", "arguments": "{}"},
    ]


def test_response_done_spoke_and_malformed_output():
    sig = rt.translate(_done([{"type": "message", "role": "assistant"}, "junk", {"type": "function_call", "arguments": 5}])).signal
    assert sig.spoke is True
    assert sig.function_calls == [{"call_id": "", "name": "", "arguments": ""}]
    for out in (None, "x", {}):
        sig = rt.translate(_done(out)).signal
        assert sig.function_calls == [] and sig.spoke is False


def test_tool_arguments_capped_and_not_forwarded():
    tr = rt.translate(_done([{"type": "function_call", "call_id": "c", "name": "appraise", "arguments": "a" * 5000}]))
    assert tr.messages == []  # never reaches the client
    assert len(tr.signal.function_calls[0]["arguments"]) == rt.MAX_TOOL_ARGUMENTS


def test_error_event_id():
    sig = rt.translate({"type": "error", "error": {"code": "x", "message": "m", "event_id": "mood_1"}}).signal
    assert sig.event_id == "mood_1"
    assert rt.translate({"type": "error", "error": {"code": "x"}}).signal.event_id is None


def test_function_call_items_added_are_dropped():
    for item in ({"type": "function_call", "id": "i"}, {"type": "function_call_output", "call_id": "c", "output": "{}"}):
        assert rt.translate({"type": "conversation.item.added", "item": item}).messages == []
