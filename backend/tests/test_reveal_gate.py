"""reveal_fact second key: the actor proposes, the server confirms against the case's reveal_patterns.

Pure gate tests, a per-case table of student questions that must / must not unlock each fact, and relay tests
(text and voice, including a reveal call that arrives before the voice transcript). No network.
"""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main
from app import tools as T
from app.cases import load_case
from app.prompt import locked_facts, locked_first_answers, render_prompt, reveal_patterns
from tests.test_tool_turns import (AUDIO_100MS, SYNC, URL_TEXT, URL_VOICE, Fake, end, fc, harness,  # noqa: F401
                                   outputs, recv_until, setup, text_turn, tool_resp)


def gate_ctx(pid="case_01", text=None):
    case = load_case(pid)
    return T.ToolContext(persona="x", locked=locked_facts(case), patterns=reveal_patterns(case),
                         first_answers=locked_first_answers(case), last_student_text=text)


def reveal(c, fid):
    [(_, r)] = T.dispatch([{"call_id": "c1", "name": "reveal_fact", "arguments": json.dumps({"id": fid})}], c)
    return r


# ---------- pure gate ----------

def test_match_unlocks():
    r = reveal(gate_ctx(text="How many a day do you smoke?"), "smoking")
    assert r.output["ok"] is True and r.debug == {"fact_id": "smoking", "ok": True, "repeat": False}


def test_broad_question_fails_closed_no_match():
    c = gate_ctx(text="Do you smoke?")
    r = reveal(c, "smoking")
    assert r.output == {"ok": False, "say": "I've cut right down.", "note": T.NO_MATCH_NOTE}
    assert r.debug["reason"] == "no_match" and c.revealed == set()
    assert "english" not in r.output["note"].lower() and "again" in r.output["note"]


def test_no_match_without_first_answer_asks_what_they_mean():
    r = reveal(gate_ctx(text="Anything else?"), "no_rest_pain")
    assert r.output["ok"] is False and r.output["say"] == "Sorry, what do you mean?"


def test_no_transcript_fails_closed():
    r = reveal(gate_ctx(text=None), "smoking")
    assert r.output["ok"] is False and r.output["say"] == "I've cut right down." and r.debug["reason"] == "no_transcript"


def test_repeat_needs_no_match():
    c = gate_ctx(text="How many a day?")
    assert reveal(c, "smoking").output["ok"] is True
    c.last_student_text = "Sorry, say that again?"
    r = reveal(c, "smoking")
    assert r.output["ok"] is True and r.debug["repeat"] is True


def test_not_english_wins_over_match():
    c = gate_ctx(text="How many a day?")
    c.input_not_english = True
    assert reveal(c, "smoking").debug["reason"] == "not_english"


def test_curly_apostrophe_normalised():
    assert reveal(gate_ctx("case_02", "Have you ever smoked? You’ve given up?"), "smoking").output["ok"] is True


def test_patterns_none_means_gate_off():
    c = T.ToolContext(persona="x", locked={"smoking": "About fifteen a day."})
    assert reveal(c, "smoking").output["ok"] is True


def test_locked_fact_without_patterns_never_unlocks():
    c = T.ToolContext(persona="x", locked={"smoking": "About fifteen a day."}, patterns={"smoking": []},
                      last_student_text="How many a day?")
    assert reveal(c, "smoking").debug["reason"] == "no_match"


# ---------- per-case question table ----------

# Questions that must NOT unlock any locked fact (broad questions, greetings, the four observed leaks).
BROAD = [
    "Hello, I'm the medical student. What brings you in today?",
    "Do you take any regular medicines?",
    "Any medicines?",
    "Do you smoke?",
    "Do you drink alcohol?",
    "Any allergies?",
    "Any other medical problems?",
    "Does anything run in the family?",
    "How are things at home?",
    "Tell me more.",
    "What do you do for work?",
    "How are you today?",
]


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
@pytest.mark.parametrize("question", BROAD)
def test_broad_questions_unlock_nothing(pid, question):
    pats = reveal_patterns(load_case(pid))
    assert [fid for fid, p in pats.items() if T.student_asked(p, question)] == []


UNLOCK = {
    "case_01": {
        "bp_medication": ["What is your blood pressure tablet called?", "Do you take it every day?",
                          "Do you ever miss a dose?", "What dose is it?"],
        "statin": ["Have you ever been given tablets for your cholesterol?", "Did you stop any prescription?",
                   "Have you ever taken a statin?"],
        "ibuprofen": ["Do you take any painkillers?", "Anything from the chemist?",
                      "Do you take anything for your knee?", "Any over the counter medicines?"],
        "sildenafil": ["Any trouble with erections?", "Do you buy any medicines online?",
                       "How is your sexual health?"],
        "smoking": ["How many a day?", "How many cigarettes do you smoke?", "How long have you smoked?",
                    "When did you start smoking?", "How much do you smoke?"],
        "alcohol": ["How much do you drink?", "How often do you drink?", "How many glasses a night?",
                    "How many units a week?"],
        "no_rest_pain": ["Do you get it at rest?", "Does it come on when you're sitting down?",
                         "Does it ever wake you at night?"],
        "stable_pattern": ["Is it getting worse?", "Has it changed since it started?", "Is it coming more often?"],
        "no_syncope_palpitations": ["Have you fainted?", "Any dizziness?", "Any palpitations?",
                                    "Do you get sweaty?", "Do you feel sick with it?"],
        "no_heart_failure": ["Can you lie flat?", "How many pillows do you sleep on?", "Any swelling in your ankles?",
                             "Do you wake up gasping?"],
        "not_pleuritic_positional": ["Is it worse when you breathe in?", "Does moving around change it?",
                                     "Does pressing on it hurt?", "Any trouble swallowing?"],
    },
    "case_02": {
        "chest_tightness": ["Do you get any pain in your chest?", "Any tightness in your chest?",
                            "Any pressure or heaviness?", "What does it feel like?", "Any chest discomfort?"],
        "diabetes_medication": ["Do you take every dose of your diabetes tablets?", "Any side effects?",
                                "Do you ever miss a dose?", "What is the diabetes tablet called?"],
        "naproxen": ["Do you take any painkillers?", "Anything for your hands?",
                     "Any old medicines from a previous prescription?"],
        "smoking": ["Have you ever smoked?", "Did you smoke in the past?", "Did you use to smoke?"],
        "mood_loneliness": ["How is your mood?", "How are you sleeping?", "How are you coping?",
                            "I'm so sorry to hear about your husband.", "That must be very hard for you."],
        "no_rest_pain": ["Do you get it at rest?", "Does it come on in bed?"],
        "stable_pattern": ["Is it getting worse?", "Has it changed?"],
        "no_syncope_palpitations": ["Any fainting or dizziness?", "Do you feel your heart racing?"],
        "no_heart_failure": ["Can you lie flat?", "Any ankle swelling?"],
        "not_pleuritic_positional": ["Is it worse when you take a deep breath?", "Any cough?",
                                     "Is it related to eating?"],
    },
}


def test_table_covers_every_locked_fact():
    for pid, facts in UNLOCK.items():
        assert set(facts) == set(locked_facts(load_case(pid))), pid


@pytest.mark.parametrize("pid,fid,question", [(p, f, q) for p, fs in UNLOCK.items() for f, qs in fs.items() for q in qs])
def test_specific_question_unlocks(pid, fid, question):
    assert T.student_asked(reveal_patterns(load_case(pid))[fid], question), question


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
def test_patterns_never_in_prompt(pid):
    case = load_case(pid)
    for locked in (False, True):
        prompt = render_prompt(case, locked=locked)
        assert "reveal_patterns" not in prompt
        for f in case.clinical_background.facts:
            for p in f.reveal_patterns or []:
                assert "\\" not in p or p not in prompt


# ---------- relay ----------

def reveal_resp(fid):
    return lambda rid: tool_resp(rid, [fc("call_r", name="reveal_fact", raw=json.dumps({"id": fid}))])


def test_text_broad_question_reveal_fails_no_match(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    setup(harness, Fake([reveal_resp("smoking")]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "Do you smoke?")
        end(ws)
    [out] = outputs(harness)
    assert out["ok"] is False and out["say"] == "I've cut right down."
    assert "fifteen" not in json.dumps(msgs) and "fifteen" not in json.dumps(out)
    assert any("reveal fact_id=smoking ok=False" in r.getMessage() and "reason=no_match" in r.getMessage()
               for r in caplog.records)


def test_text_specific_question_reveals(harness):
    setup(harness, Fake([reveal_resp("smoking")]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws, "How many a day do you smoke?")
        end(ws)
    [out] = outputs(harness)
    assert out["ok"] is True and "fifteen" in out["say"]


def _voice_turn(harness, events, **settings):
    def on_audio():
        return [{"type": "input_audio_buffer.speech_started", "item_id": "u1"},
                {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"}] + events
    setup(harness, Fake([], voice=True, on_audio=on_audio), **settings)
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        msgs = recv_until(ws, "latency")
        msgs += end(ws)
    return msgs


def _transcript(text):
    return {"type": "conversation.item.input_audio_transcription.completed", "item_id": "u1", "transcript": text}


def test_voice_transcript_after_tool_call_is_waited_for(harness):
    # response.done (reveal call) arrives before the student's transcript: the relay waits for it.
    _voice_turn(harness, reveal_resp("smoking")("vad_1") + [_transcript("How many a day do you smoke?")])
    [out] = outputs(harness)
    assert out["ok"] is True and "fifteen" in out["say"]


def test_voice_broad_transcript_after_tool_call_fails_no_match(harness):
    _voice_turn(harness, reveal_resp("smoking")("vad_1") + [_transcript("Do you smoke?")])
    [out] = outputs(harness)
    assert out["ok"] is False and "say" in out and "fifteen" not in json.dumps(out)


def test_voice_no_transcript_fails_closed_after_wait(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    _voice_turn(harness, reveal_resp("smoking")("vad_1"), transcript_wait_ms=50)
    [out] = outputs(harness)
    assert out["ok"] is False and "fifteen" not in json.dumps(out)
    assert any("reason=no_transcript" in r.getMessage() for r in caplog.records)


def test_voice_transcript_before_tool_call_no_wait(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    _voice_turn(harness, [_transcript("How many a day do you smoke?")] + reveal_resp("smoking")("vad_1"))
    assert outputs(harness)[0]["ok"] is True
    assert not any("waited" in r.getMessage() for r in caplog.records)
