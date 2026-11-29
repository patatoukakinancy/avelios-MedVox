"""Phase D adapter encoders (spec 4.2, items 20-21). No network."""
from app import realtime_adapter as rt


def test_encode_system_note_exact():  # 20
    assert rt.encode_system_note("N", "mood_note_1") == {
        "type": "conversation.item.create",
        "item": {"type": "message", "role": "system", "content": [{"type": "input_text", "text": "N"}]},
        "event_id": "mood_note_1",
    }


def test_encode_system_note_without_event_id():  # extra: event_id only if given
    ev = rt.encode_system_note("N")
    assert "event_id" not in ev and ev["item"]["role"] == "system"


def test_encode_speed_update_minimal():  # 21
    ev = rt.encode_speed_update(0.9)
    assert ev == {"type": "session.update", "session": {"type": "realtime", "audio": {"output": {"speed": 0.9}}}}
    s = ev["session"]
    assert "instructions" not in s and "voice" not in s["audio"]["output"] and "format" not in s["audio"]["output"]
    assert "input" not in s["audio"] and "tools" not in s


def test_encode_speed_update_with_event_id():  # extra
    ev = rt.encode_speed_update(1.08, "mood_speed_3")
    assert ev["event_id"] == "mood_speed_3" and ev["session"]["audio"]["output"] == {"speed": 1.08}


def test_system_item_added_not_forwarded():  # extra: spec 4.2 translate() unchanged -> no client message
    msgs = rt.translate({"type": "conversation.item.added",
                         "item": {"id": "it", "type": "message", "role": "system",
                                  "content": [{"type": "input_text", "text": "NOTE FOR YOUR NEXT ANSWERS"}]}})
    assert msgs.messages == []
