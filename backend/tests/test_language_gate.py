"""English-only gate (P3): cheap server-side language check, deterministic reply in text mode, transcript lag.
No network."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app import tools as T
from app.cases import load_case
from app.prompt import load_reactions, render_prompt
from app.session import NOT_ENGLISH_REPLY
from tests.test_tool_turns import (AUDIO_100MS, URL_TEXT, URL_VOICE, Fake, end, harness,  # noqa: F401
                                   log_lines, recv_until, sent, setup, text_turn)


@pytest.mark.parametrize("text", [
    "Haben Sie Schmerzen in der Brust?",
    "Ich habe eine Frage: rauchen Sie?",
    "Seit wann haben Sie das?",
    "Est-ce que vous avez mal à la poitrine?",
    "Vous fumez? Depuis quand?  Je ne sais pas",
    "¿Tiene usted dolor en el pecho?",
    "¿Fuma usted? Tengo una pregunta",
    "Ha dolore al petto? Sono preoccupato",
    "Καπνίζετε;",
    "Вы курите?",
])
def test_foreign_detected(text):
    assert T.looks_non_english(text) is True


@pytest.mark.parametrize("text", [
    "Am I going to die?",
    "I also have a kind of pain in my arm, still.",
    "Are you a non-smoker? How many per day?",
    "Is Peter your husband? Was he ill?",
    "Do you manage to take every dose of your diabetes tablets, and do they give you any side effects?",
    "What is your blood pressure tablet called, and do you take it every day?",
    "Do you take any painkillers, or anything for your hands?",
    "Is it angina?",
    "Do you drink a café latte or eat paella?",
    "",
    "???",
])
def test_english_not_flagged(text):
    assert T.looks_non_english(text) is False


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
def test_case_lines_are_english(pid):
    # every patient line and first answer reads as English to the gate (no false positives on our own data)
    case = load_case(pid)
    for f in case.clinical_background.facts:
        for text in (f.patient_says, f.first_answer):
            if text:
                assert T.looks_non_english(text) is False, text


def test_text_non_english_gets_server_decided_reply(harness):
    setup(harness, Fake([]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws, "Haben Sie Schmerzen in der Brust?")
        text_turn(ws, "Do you get any pain in your chest?")
        end(ws)
    first, second = sent(harness, "response.create")
    assert first["response"]["instructions"].endswith(NOT_ENGLISH_REPLY)
    assert first["response"]["instructions"].startswith(render_prompt(load_case("case_01"), locked=True))
    assert first["response"]["tool_choice"] == "none"
    assert "response" not in second  # English: plain response.create, the session prompt applies


def test_not_english_reply_rejected_tool_choice_retries_bare(harness):
    fake = Fake([], reject=lambda ev: {"event_id": ev.get("event_id")}
                if ev["type"] == "response.create" and ev.get("response", {}).get("tool_choice") else None)
    setup(harness, fake)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "Haben Sie Schmerzen in der Brust?")
        end(ws)
    creates = sent(harness, "response.create")
    assert len(creates) == 2 and "tool_choice" not in creates[1]["response"]
    assert creates[1]["response"]["instructions"].endswith(NOT_ENGLISH_REPLY)
    assert not any(m["type"] == "error" for m in msgs)


def test_prompt_language_wording():
    p = render_prompt(load_case("case_02"), locked=True)
    assert "A long, two-part or medical question in English is English: answer it normally." in p
    assert p.count("say it in English") + p.count("say it again in English") == 1  # said once, not three times
    assert "another language" not in load_reactions()


def test_voice_transcript_lag_logged(harness):
    def on_audio():
        return [{"type": "input_audio_buffer.speech_started", "item_id": "u1"},
                {"type": "input_audio_buffer.speech_stopped", "item_id": "u1"},
                {"type": "input_audio_buffer.committed", "item_id": "u1"},
                {"type": "response.created", "response": {"id": "vad_1"}},
                {"type": "conversation.item.input_audio_transcription.completed", "item_id": "u1",
                 "transcript": "Do you smoke?"},
                {"type": "response.output_audio.delta", "response_id": "vad_1", "item_id": "m1", "delta": AUDIO_100MS},
                {"type": "response.output_audio_transcript.done", "response_id": "vad_1", "item_id": "m1",
                 "transcript": "I've cut right down."},
                {"type": "response.done", "response": {"id": "vad_1", "status": "completed",
                                                       "output": [{"type": "message"}]}}]
    setup(harness, Fake([], voice=True, on_audio=on_audio))
    with TestClient(main.app).websocket_connect(URL_VOICE) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio.append", "audio": AUDIO_100MS})
        recv_until(ws, "latency")
        end(ws)
    [line] = log_lines(harness)
    assert isinstance(line["transcript_lag_ms"], int) and line["transcript_lag_ms"] >= 0
