"""Phase D mood relay (spec 4.4, items 22-33) against the FAKE upstream from test_tool_turns. No network.

Written from the spec, not from the implementation. Tests marked "extra" go beyond the spec's test plan.

Clock for barge-in bursts: instead of depending on how session.py reads the time (SessionRelay._now may or may not
exist), we wrap the public Mood.on_barge_in(now) and replace `now` with a fake clock that advances 5 s per call
(> BARGE_DEDUP_S, well inside BARGE_WINDOW_S). That relies only on the spec's Mood interface.

Ordering in voice tests: the Fake only queues an upstream event when the relay forwards the matching
audio.append, so "sent after response.done" is checked as "index in up.sent after the audio.append that released
response.done". Each voice step ends with a user transcript "SYNC" (unique item id) that the test waits for, so the
relay has handled every earlier upstream event before the test looks at up.sent.
"""
import json
import logging

from fastapi.testclient import TestClient

from app import main
from app import mood as mood_mod
from app.cases import load_case
from app.mood import BASELINE_BODY, NOTE_PREFIX
from app.prompt import render_prompt
from app.session import NOT_ENGLISH_REPLY
from tests.test_tool_turns import (AUDIO_100MS, URL_TEXT, URL_VOICE, Fake, end, harness,  # noqa: F401
                                   recv_until, sent, setup, text_turn)

URL_TEXT_02 = "/ws/session?patient_id=case_02&mode=text"
EMPATHY = "I'm so sorry to hear about your husband."
BAD_NEWS = "I'm afraid you will die within a month."


# ---------- helpers ----------

def ups(harness):
    return harness["ups"][-1].sent


def after_setup(harness):
    """Upstream events after the initial session.update(s)."""
    evs = ups(harness)
    i = 0
    while i < len(evs) and evs[i]["type"] == "session.update":
        i += 1
    return evs[i:]


def is_note(ev):
    return ev["type"] == "conversation.item.create" and ev["item"].get("role") == "system"


def notes(harness):
    return [e for e in ups(harness) if is_note(e)]


def note_text(ev):
    return ev["item"]["content"][0]["text"]


def is_speed(ev):
    return ev["type"] == "session.update" and "speed" in (ev["session"].get("audio", {}).get("output") or {})


def speeds(harness):
    return [e for e in ups(harness) if is_speed(e)]


def states(msgs):
    return [(m["emotion"], m["intensity"], m["trigger"]) for m in msgs if m["type"] == "patient_state"]


def idx(evs, pred, start=0):
    return next(i for i in range(start, len(evs)) if pred(evs[i]))


def fake_clock(monkeypatch, step=5.0):
    orig = mood_mod.Mood.on_barge_in
    t = [0.0]

    def on_barge_in(self, now=None):
        cur = t[0]
        t[0] += step
        return orig(self, cur)
    monkeypatch.setattr(mood_mod.Mood, "on_barge_in", on_barge_in)


class Steps:
    """on_audio: each audio.append releases the next batch, with a SYNC user transcript appended."""

    def __init__(self, batches):
        self.batches = [list(b) for b in batches]
        self.i = 0

    def __call__(self):
        if not self.batches:
            return []
        self.i += 1
        return self.batches.pop(0) + [{"type": "conversation.item.input_audio_transcription.completed",
                                       "item_id": f"sync_{self.i}", "transcript": "SYNC"}]


def recv_sync(ws, limit=60):
    seen = []
    for _ in range(limit):
        m = ws.receive_json()
        seen.append(m)
        if m["type"] == "transcript.final" and m.get("role") == "user" and m.get("text") == "SYNC":
            return seen
    raise AssertionError(f"SYNC not received: {seen}")


def run_voice(harness, batches, url=URL_VOICE, reject=None, **settings):
    setup(harness, Fake([], voice=True, on_audio=Steps(batches), reject=reject), **settings)
    per_step = []
    with TestClient(main.app).websocket_connect(url) as ws:
        ws.receive_json()
        for _ in batches:
            ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
            per_step.append(recv_sync(ws))
        per_step.append(end(ws))
    return per_step


def appends(harness):
    return [i for i, e in enumerate(ups(harness)) if e["type"] == "input_audio_buffer.append"]


def user_turn_start(item="u1"):
    return [{"type": "input_audio_buffer.speech_started", "item_id": item},
            {"type": "input_audio_buffer.speech_stopped", "item_id": item},
            {"type": "input_audio_buffer.committed", "item_id": item}]


def transcript(text, item="u1"):
    return {"type": "conversation.item.input_audio_transcription.completed", "item_id": item, "transcript": text}


def created(rid):
    return {"type": "response.created", "response": {"id": rid}}


def audio(rid):
    return {"type": "response.output_audio.delta", "response_id": rid, "item_id": f"m_{rid}", "delta": AUDIO_100MS}


def done(rid, status="completed", text="Not really."):
    out = []
    if status == "completed":
        out.append({"type": "response.output_audio_transcript.done", "response_id": rid, "item_id": f"m_{rid}",
                    "transcript": text})
    return out + [{"type": "response.done", "response": {"id": rid, "status": status, "output": [{"type": "message"}],
                                                         "usage": {"total_tokens": 5}}}]


def worries_during_reply(rid="vad_1", item="u1", text="What worries you?"):
    """Step 1: student turn, reply starts streaming, the transcript arrives mid-reply. Step 2: reply done."""
    return ([*user_turn_start(item), created(rid), audio(rid), transcript(text, item)], done(rid))


# ---------- text ----------

def test_text_empathy_note_before_response_create(harness):  # 22
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        msgs = text_turn(ws, EMPATHY)
        text_turn(ws, "Where is the pain?")  # sync turn: everything from turn 1 is handled
        end(ws)
    evs = after_setup(harness)
    first3 = evs[:3]
    assert [e["type"] for e in first3] == ["conversation.item.create", "conversation.item.create", "response.create"]
    assert first3[0]["item"]["role"] == "user" and is_note(first3[1])
    assert "slower and softer" in note_text(first3[1]) and note_text(first3[1]).startswith(NOTE_PREFIX)
    assert first3[1]["event_id"].startswith("mood_note_")
    types = [m["type"] for m in msgs]
    assert {"type": "patient_state", "emotion": "warm", "intensity": 2, "trigger": "student"} in msgs
    assert types.index("patient_state") < types.index("latency")
    assert states(msgs)[0] == ("warm", 2, "student")


def test_text_neutral_question_no_note(harness):  # 23
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "Where is the pain?")
        msgs += text_turn(ws, "Do you smoke?")
        msgs += end(ws)
    evs = after_setup(harness)
    assert [e["type"] for e in evs[:2]] == ["conversation.item.create", "response.create"]
    assert evs[0]["item"]["role"] == "user"
    assert notes(harness) == [] and states(msgs) == []


def test_text_appraise_note_between_output_and_followup(harness):  # 24
    setup(harness, Fake(["tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, BAD_NEWS)
        msgs += end(ws)
    assert states(msgs) == [("shocked", 3, "appraise")]  # carried follow-up only ticks hold (3 holds 2 replies)
    evs = ups(harness)
    i_out = idx(evs, lambda e: e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")
    i_note = idx(evs, is_note)
    i_follow = idx(evs, lambda e: e["type"] == "response.create" and "instructions" in (e.get("response") or {}))
    assert i_out < i_note < i_follow
    base = evs[0]["session"]["instructions"]
    assert evs[i_follow]["response"]["instructions"].startswith(base)
    assert len(notes(harness)) == 1  # extra: the carried follow-up only ticks hold, no new note yet


def test_text_decay_over_five_turns(harness):  # 25
    setup(harness, Fake(["tool", "text", "text", "text", "text"]))
    lines = [BAD_NEWS, "Where is the pain?", "Do you smoke?", "Anything else about the pain?",
             "Do you have any allergies?", "When did it start?"]  # last one: sync turn
    msgs = []
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        for line in lines:
            msgs += text_turn(ws, line)
        msgs += end(ws)
    assert states(msgs) == [("shocked", 3, "appraise"), ("shocked", 2, "decay"), ("shocked", 1, "decay"),
                            ("neutral", 0, "decay")]
    # position: which turn's latency precedes each decay state
    lat_seen, where = 0, []
    for m in msgs:
        if m["type"] == "latency":
            lat_seen += 1
        elif m["type"] == "patient_state":
            where.append(lat_seen)
    assert where == [0, 2, 4, 6]  # appraise before turn 1 latency; decay after turns 2, 4 and 6 (HOLD 2 each)
    last = note_text(notes(harness)[-1])
    assert "speak in your usual way again." in last
    assert last == f"{NOTE_PREFIX}{BASELINE_BODY} {mood_mod.NOTE_RULES}"  # nothing left over (no once/open clause)
    assert speeds(harness) == []  # text mode: never a speed update


def test_mood_disabled(harness):  # 26
    setup(harness, Fake(["tool"]), mood_enabled=False)
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        msgs = text_turn(ws, BAD_NEWS)
        for line in (EMPATHY, "What worries you?", "Where is the pain?"):
            msgs += text_turn(ws, line)
        msgs += end(ws)
    assert notes(harness) == [] and speeds(harness) == []
    assert states(msgs) == [("shocked", 3, "appraise")]


def test_mood_disabled_voice(harness):  # 26 (voice: no speed update either)
    s1, s2 = worries_during_reply()
    steps = run_voice(harness, [s1, s2], mood_enabled=False)
    assert notes(harness) == [] and speeds(harness) == []
    assert states([m for st in steps for m in st]) == []


def test_mood_speed_disabled_voice_still_notes(harness):  # extra: MOOD_SPEED kill switch only
    s1, s2 = worries_during_reply()
    run_voice(harness, [s1, s2], mood_speed_enabled=False)
    assert len(notes(harness)) == 1 and speeds(harness) == []


def test_prompt_cache_instructions_set_once(harness):  # 27
    s1, s2 = worries_during_reply()
    run_voice(harness, [s1, s2])
    with_instr = [e for e in ups(harness) if e["type"] == "session.update" and "instructions" in e["session"]]
    assert len(with_instr) == 1 and with_instr[0] is ups(harness)[0]
    assert with_instr[0]["session"]["instructions"] == render_prompt(load_case("case_01"), locked=True)
    sp = speeds(harness)
    assert sp, "scenario should produce a speed update"
    for e in sp:
        assert e["session"] == {"type": "realtime", "audio": {"output": {"speed": e["session"]["audio"]["output"]["speed"]}}}


def test_text_prompt_cache_instructions_set_once(harness):  # 27 (text)
    setup(harness, Fake(["tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        for line in (BAD_NEWS, EMPATHY, "What worries you?"):
            text_turn(ws, line)
        end(ws)
    updates = [e for e in ups(harness) if e["type"] == "session.update"]
    assert len(updates) == 1 and updates[0]["session"]["instructions"] == render_prompt(load_case("case_02"),
                                                                                         locked=True)


# ---------- voice ----------

def test_voice_transcript_mid_reply_affects_next_reply(harness, caplog):  # 28
    caplog.set_level(logging.INFO, logger="medvox.session")
    s1, s2 = worries_during_reply()
    st1, st2, tail = run_voice(harness, [s1, s2])
    assert states(st1) == [("worried", 2, "student")]
    a = appends(harness)
    assert all(not (is_note(e) or is_speed(e)) for e in ups(harness)[:a[1]])  # nothing while vad_1 streams
    [n] = notes(harness)
    [sp] = speeds(harness)
    evs = ups(harness)
    assert evs.index(n) > a[1] and evs.index(sp) > a[1]
    assert "speak slower and quieter" in note_text(n)
    assert sp["session"]["audio"]["output"]["speed"] == 0.92
    assert sp["event_id"].startswith("mood_speed_") and n["event_id"].startswith("mood_note_")
    all_msgs = st1 + st2 + tail
    assert not any(s[2] == "decay" for s in states(all_msgs))  # vad_1 was not carried
    # extra: logs carry enums only, never the student's words; the note never reaches the client
    assert not any("worries you" in r.getMessage() for r in caplog.records)
    assert any("mood emotion=worried intensity=2 trigger=student" in r.getMessage() for r in caplog.records)
    assert NOTE_PREFIX not in json.dumps(all_msgs) and "slower and quieter" not in json.dumps(all_msgs)


def test_voice_carried_reply_decays_next(harness):  # extra: the NEXT reply carries the mood and ticks decay
    s1, s2 = worries_during_reply()
    st = run_voice(harness, [s1, s2, [*user_turn_start("u2"), created("vad_2"), audio("vad_2"),
                                      transcript("Where is the pain?", "u2")], done("vad_2"),
                             [*user_turn_start("u3"), created("vad_3"), audio("vad_3"),
                              transcript("Does it spread anywhere?", "u3")], done("vad_3")])
    all_msgs = [m for s in st for m in s]
    assert states(all_msgs) == [("worried", 2, "student"), ("worried", 1, "decay")]
    assert [e["session"]["audio"]["output"]["speed"] for e in speeds(harness)] == [0.92, 0.96]
    assert len(notes(harness)) == 2


def test_voice_transcript_while_idle_flushes_now(harness):  # extra: transcript after response.done
    st = run_voice(harness, [[*user_turn_start(), created("vad_1"), audio("vad_1"), *done("vad_1")],
                             [transcript("What worries you?")]])
    assert states(st[1]) == [("worried", 2, "student")]
    a = appends(harness)
    [n] = notes(harness)
    assert ups(harness).index(n) > a[1]


def test_voice_barge_burst(harness, monkeypatch):  # 29
    fake_clock(monkeypatch)
    step1 = [*user_turn_start("u1"), created("vad_1"), audio("vad_1"),
             {"type": "input_audio_buffer.speech_started", "item_id": "u2"},   # barge-in 1
             *done("vad_1", "cancelled"),
             {"type": "input_audio_buffer.speech_stopped", "item_id": "u2"},
             {"type": "input_audio_buffer.committed", "item_id": "u2"},
             created("vad_2"), audio("vad_2"),
             transcript("Sorry, how long has this been going on?", "u2"),       # live order: lags vad_2; counts
             {"type": "input_audio_buffer.speech_started", "item_id": "u3"}]   # barge-in 2
    step2 = [*done("vad_2", "cancelled"),
             {"type": "input_audio_buffer.speech_stopped", "item_id": "u3"},
             {"type": "input_audio_buffer.committed", "item_id": "u3"},
             transcript("Sorry, can I just ask about your smoking?", "u3")]     # real -> burst
    st1, st2, tail = run_voice(harness, [step1, step2])
    assert states(st1) == [] and states(st2) == [("defensive", 1, "barge_in")]
    a = appends(harness)
    assert all(not is_note(e) for e in ups(harness)[:a[1]])  # vad_2 still active: no note yet
    [n] = notes(harness)
    assert ups(harness).index(n) > a[1] and "drier" in note_text(n)
    assert not any(m["type"] == "error" for m in st1 + st2 + tail)


def test_voice_single_barge_in_no_state(harness, monkeypatch):  # extra
    fake_clock(monkeypatch)
    step1 = [*user_turn_start("u1"), created("vad_1"), audio("vad_1"),
             {"type": "input_audio_buffer.speech_started", "item_id": "u2"}, *done("vad_1", "cancelled")]
    st = run_voice(harness, [step1])
    assert states([m for s in st for m in s]) == [] and notes(harness) == []


def test_voice_speed_rejected_disables_speed(harness):  # 30
    def reject(ev):
        eid = ev.get("event_id") or ""
        return {"event_id": eid} if eid.startswith("mood_speed_") else None
    s1, s2 = worries_during_reply()
    st = run_voice(harness, [s1, s2, [*user_turn_start("u2"), created("vad_2"), audio("vad_2"),
                                      transcript("Where is the pain?", "u2")], done("vad_2"),
                             [*user_turn_start("u3"), created("vad_3"), audio("vad_3"),
                              transcript("Does it spread anywhere?", "u3")], done("vad_3")], reject=reject)
    all_msgs = [m for s in st for m in s]
    assert not any(m["type"] == "error" for m in all_msgs)
    assert ("worried", 1, "decay") in states(all_msgs)  # a second speed change would have been due
    assert len(speeds(harness)) == 1  # only the rejected one
    assert len(notes(harness)) == 2   # notes keep working


def test_text_note_rejected_disables_notes(harness):  # 31
    def reject(ev):
        eid = ev.get("event_id") or ""
        return {"event_id": eid} if eid.startswith("mood_note_") else None
    setup(harness, Fake([], reject=reject))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        msgs = text_turn(ws, EMPATHY)
        msgs += text_turn(ws, "What worries you?")
        msgs += text_turn(ws, "Where is the pain?")
        msgs += end(ws)
    assert not any(m["type"] == "error" for m in msgs)
    assert len(notes(harness)) == 1
    assert ("worried", 2, "student") in states(msgs)  # patient_state still works
    # replies still requested every turn
    assert len(sent(harness, "response.create")) == 3


def test_text_not_english_no_mood(harness):  # 32
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "sorry to hear, ich habe nicht und das ist")
        msgs += text_turn(ws, "Where is the pain?")
        msgs += end(ws)
    assert notes(harness) == [] and states(msgs) == []
    first = sent(harness, "response.create")[0]
    assert first["response"]["instructions"].endswith(NOT_ENGLISH_REPLY)


def test_text_barge_burst(harness, monkeypatch):  # 33
    fake_clock(monkeypatch)

    def hang_text(rid):
        return [created(rid), {"type": "response.output_text.delta", "response_id": rid, "item_id": f"m_{rid}",
                               "delta": f"part {rid}"}]
    fake = Fake([hang_text, hang_text, hang_text])
    orig = fake.__call__

    def script(ev):
        if ev["type"] == "response.cancel":
            return [{"type": "response.done", "response": {"id": ev["response_id"], "status": "cancelled",
                                                           "output": []}}]
        return orig(ev)
    setup(harness, script)

    def wait_delta(ws, rid):
        seen = []
        for _ in range(60):
            m = ws.receive_json()
            seen.append(m)
            if m["type"] == "transcript.delta" and rid in m.get("text", ""):
                return seen
        raise AssertionError(seen)
    with TestClient(main.app).websocket_connect("/ws/session?patient_id=case_01&mode=text") as ws:
        ws.receive_json()
        ws.send_json({"type": "text.send", "text": "Where is the pain?"})
        msgs = wait_delta(ws, "resp_1")
        ws.send_json({"type": "text.send", "text": "Do you smoke?"})          # barge-in 1
        msgs += wait_delta(ws, "resp_2")
        ws.send_json({"type": "text.send", "text": "Any allergies?"})         # barge-in 2 -> burst
        msgs += recv_until(ws, "patient_state")
        msgs += end(ws)
    assert states(msgs) == [("defensive", 1, "barge_in")]
    assert any("drier" in note_text(n) for n in notes(harness))
    assert not any(m["type"] == "error" for m in msgs)


# ---------- extra ----------

def test_max_notes_cap(harness):  # extra: MAX_NOTES per session
    setup(harness, Fake([]))
    lines = ["Sorry to keep you waiting.", "What worries you?"] * 23  # every turn changes the mood
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        for line in lines:
            text_turn(ws, line)
        end(ws)
    assert len(notes(harness)) == mood_mod.MAX_NOTES
    ids = [n["event_id"] for n in notes(harness)]
    assert len(set(ids)) == len(ids)  # unique event ids


def test_patient_state_shape(harness):  # extra: only enums, no text
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        msgs = text_turn(ws, EMPATHY)
        msgs += text_turn(ws, "Where is the pain?")
        msgs += end(ws)
    ps = [m for m in msgs if m["type"] == "patient_state"]
    assert ps and all(set(m) == {"type", "emotion", "intensity", "trigger"} for m in ps)
    assert all(m["emotion"] in mood_mod.EMOTIONS and m["trigger"] in mood_mod.STATE_TRIGGERS for m in ps)
    assert NOTE_PREFIX not in json.dumps(msgs)


def test_note_never_unlocks_reveal(harness):  # extra: opened_up adds only OPEN_CLAUSE, reveal gate untouched
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT_02) as ws:
        ws.receive_json()
        text_turn(ws, EMPATHY)
        end(ws)
    n = notes(harness)[0]  # later notes may follow from decay after the carried reply
    assert mood_mod.OPEN_CLAUSE in note_text(n)
    for w in ("fifteen", "ramipril", "metformin", "atorvastatin"):
        assert w not in note_text(n).lower()


# ---------- extra (orchestrator): a line typed in a voice session is classified once, not twice ----------

def test_typed_line_in_voice_session_classified_once(harness):
    from tests.test_tool_turns import URL_VOICE as _URL_VOICE
    setup(harness, Fake([], voice=True))
    with TestClient(main.app).websocket_connect(_URL_VOICE.replace("case_01", "case_02")) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.send", "text": "I'm so sorry to hear about your husband."})
        msgs = recv_until(ws, "latency")
        msgs += end(ws)
    states = [m for m in msgs if m["type"] == "patient_state" and m["trigger"] == "student"]
    assert len(states) == 1 and states[0]["emotion"] == "warm"
