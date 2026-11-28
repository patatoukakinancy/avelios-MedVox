"""The voicemail after a consultation: content checks, choice of message, relay, recording script. No network."""
import asyncio
import base64
import logging
import sys
import wave

import pytest
from fastapi.testclient import TestClient

from app import epilogue as ep
from app import main
from app.cases import list_patient_ids, load_case
from app.config import BACKEND_DIR, Settings
from app.prompt import locked_facts
from tests.jargon import DIAGNOSTIC_JARGON
from tests.test_reveal import reveal_resp
from tests.test_tool_turns import (AUDIO_100MS, URL_TEXT, Fake, end, harness, recv_until,  # noqa: F401
                                   setup, text_resp, text_turn)
from tests.test_ws_session import CLOSE, FakeUpstream

sys.path.insert(0, str(BACKEND_DIR / "scripts"))
import make_epilogues  # noqa: E402

PATIENTS = ep.load_epilogues()
MESSAGE_KEYS = {"type", "outcome", "text", "takeaway", "audio", "audio_mime"}  # CONTRACT shape


# ---------- content ----------

def test_every_case_has_epilogues():
    assert sorted(PATIENTS) == list_patient_ids()


@pytest.mark.parametrize("pid", list(PATIENTS))
def test_targets_are_locked_facts(pid):
    """Only locked facts are recorded by reveal_fact: any other id would always count as missed."""
    locked = locked_facts(load_case(pid))
    assert [e.fact_id for e in PATIENTS[pid].missed if e.fact_id not in locked] == []


@pytest.mark.parametrize("pid", list(PATIENTS))
def test_heard_if_words_belong_to_their_fact_only(pid):
    """A word the patient can say without disclosing the fact would hide a miss."""
    case = load_case(pid)
    elsewhere = case.osce_behavior.model_dump_json().lower()
    for entry in PATIENTS[pid].missed:
        for word in (w.lower() for w in entry.heard_if):
            assert word not in elsewhere, (entry.fact_id, word)
            for fact in case.clinical_background.facts:
                assert word not in (fact.first_answer or "").lower(), (entry.fact_id, fact.id, word)
                if fact.id != entry.fact_id:
                    assert word not in fact.patient_says.lower(), (entry.fact_id, fact.id, word)
        said = next(f.patient_says for f in case.clinical_background.facts if f.id == entry.fact_id)
        assert ep.came_out(entry, set(), [said]), entry.fact_id


def test_patient_words_have_no_diagnostic_jargon():
    for _, message in make_epilogues.all_messages().values():
        assert [t for t in DIAGNOSTIC_JARGON if t in message.text.lower()] == []


def test_audio_names_are_unique():
    names = [m.audio for _, m in make_epilogues.all_messages().values()]
    assert len(names) == len(set(names))


# ---------- choice and message ----------

@pytest.mark.parametrize("revealed,lines,outcome,fact_id", [
    ((), (), "missed", "sildenafil"),
    (("sildenafil",), (), "missed", "statin"),
    (("statin",), (), "missed", "sildenafil"),
    (("sildenafil", "statin"), (), "caught", ""),
    ((), ("I get SILDENAFIL online.",), "missed", "statin"),
    (("statin",), ("A bit of Viagra, if you must know.",), "caught", ""),
    (("bp_medication",), ("Nothing else I take.",), "missed", "sildenafil"),
])
def test_choose(revealed, lines, outcome, fact_id):
    assert ep.choose(PATIENTS["case_01"], revealed, lines)[:2] == (outcome, fact_id)


def test_build_without_audio_file(tmp_path):
    message, fact_id = ep.build("case_02", set(), [], audio_dir=tmp_path)
    assert set(message) == MESSAGE_KEYS and message["type"] == "epilogue"
    assert (message["outcome"], fact_id, message["audio"]) == ("missed", "naproxen", None)
    assert message["audio_mime"] == "audio/mpeg"


@pytest.mark.parametrize("suffix,mime", [(".wav", "audio/wav"), (".mp3", "audio/mpeg")])
def test_build_with_audio_file(tmp_path, suffix, mime):
    (tmp_path / f"case_02_naproxen{suffix}").write_bytes(b"sound")
    message, _ = ep.build("case_02", set(), [], audio_dir=tmp_path)
    assert (base64.b64decode(message["audio"]), message["audio_mime"]) == (b"sound", mime)


def test_build_unknown_patient():
    assert ep.build("case_77", set(), []) is None


# ---------- relay (fake upstream) ----------

def consult(harness, plan=(), turns=3, url=URL_TEXT, reject=None, **settings):
    """All messages of a session: `turns` typed questions, then session.end."""
    setup(harness, Fake(list(plan), reject=reject), **settings)
    with TestClient(main.app).websocket_connect(url) as ws:
        msgs = [ws.receive_json()]
        for _ in range(turns):
            msgs += text_turn(ws, "Tell me more.")
        assert not [m for m in msgs if m["type"] == "epilogue"]  # never while the consultation runs
        msgs += end(ws)
    return msgs


def epilogues(msgs):
    return [m for m in msgs if m["type"] == "epilogue"]


def test_sent_once_just_before_session_ended(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    msgs = consult(harness)
    assert [m["type"] for m in msgs][-2:] == ["epilogue", "session.ended"]
    [message] = epilogues(msgs)
    assert message["outcome"] == "missed" and message["text"] == PATIENTS["case_01"].missed[0].text
    assert set(message) == MESSAGE_KEYS
    assert "sildenafil" not in str({k: v for k, v in message.items() if k not in ("text", "takeaway", "audio")})
    [line] = [r.getMessage() for r in caplog.records if " epilogue " in r.getMessage()]
    assert "outcome=missed fact_id=sildenafil" in line
    assert message["text"] not in caplog.text


def test_caught_after_reveals(harness):
    [message] = epilogues(consult(harness, [reveal_resp("sildenafil", "statin")]))
    assert message["outcome"] == "caught" and message["text"] == PATIENTS["case_01"].caught.text


def test_fact_said_without_a_tool_call_counts(harness):
    msgs = consult(harness, [lambda rid: text_resp(rid, "I get sildenafil online.")])
    [message] = epilogues(msgs)
    assert message["text"] == PATIENTS["case_01"].missed[1].text


def test_case_02_gets_its_own_message(harness):
    msgs = consult(harness, [reveal_resp("naproxen")], url="/ws/session?patient_id=case_02&mode=text")
    [message] = epilogues(msgs)
    assert message["text"] == PATIENTS["case_02"].missed[1].text


@pytest.mark.parametrize("kwargs", [
    {"turns": 2},
    {"reveal_tool_enabled": False},
    {"epilogue_enabled": False},
    {"reject": lambda ev: {} if ev["type"] == "session.update" and "tools" in ev["session"] else None},
], ids=["two-turns", "reveal-off", "epilogue-off", "tools-rejected"])
def test_not_sent(harness, kwargs):
    msgs = consult(harness, **kwargs)
    assert epilogues(msgs) == [] and msgs[-1]["type"] == "session.ended"


def test_sent_without_the_director(harness):
    assert len(epilogues(consult(harness, director_enabled=False))) == 1


def test_not_sent_after_an_error(harness):
    setup(harness, Fake(["text", "text", "text", lambda rid: [CLOSE]]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        for _ in range(3):
            text_turn(ws, "Tell me more.")
        ws.send_json({"type": "text.send", "text": "And?"})
        msgs = recv_until(ws, "session.ended")
    assert epilogues(msgs) == [] and msgs[-1]["reason"] == "error"


@pytest.mark.parametrize("reason,settings,expected", [
    ("timeout", {"max_session_seconds": 1.5}, 1),
    ("idle", {"idle_timeout_seconds": 1.0}, 0),
])
def test_end_reasons(harness, reason, settings, expected):
    setup(harness, Fake([]), **settings)
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        for _ in range(3):
            text_turn(ws, "Tell me more.")
        msgs = recv_until(ws, "session.ended")
    assert msgs[-1]["reason"] == reason and len(epilogues(msgs)) == expected


def test_a_failure_never_blocks_session_ended(harness, monkeypatch, caplog):
    def boom(*a, **kw):
        raise RuntimeError("hidden text")

    monkeypatch.setattr(ep, "build", boom)
    msgs = consult(harness)
    assert epilogues(msgs) == [] and msgs[-1]["type"] == "session.ended"
    assert "epilogue failed: RuntimeError" in caplog.text and "hidden text" not in caplog.text


def test_env_flag(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.delenv("EPILOGUE_ENABLED", raising=False)
    assert config.get_settings().epilogue_enabled is True
    monkeypatch.setenv("EPILOGUE_ENABLED", "0")
    assert config.get_settings().epilogue_enabled is False


# ---------- recording script ----------

def recording_upstream(said, status="completed"):
    def script(ev):
        if ev["type"] == "session.update":
            return [{"type": "session.updated", "session": ev["session"]}]
        if ev["type"] == "response.create":
            return [{"type": "response.output_audio.delta", "response_id": "r", "item_id": "i", "delta": AUDIO_100MS},
                    {"type": "response.output_audio_transcript.done", "response_id": "r", "item_id": "i",
                     "transcript": said},
                    {"type": "response.done", "response": {"id": "r", "status": status, "output": []}}]
        return []

    ups = []

    async def connect(url, headers):
        ups.append(FakeUpstream(script))
        return ups[-1]

    return connect, ups


SETTINGS = Settings(openai_api_key="sk-test-not-real", realtime_model="fake-model")


def run_script(tmp_path, said, **kw):
    connect, ups = recording_upstream(said, **kw)
    code = asyncio.run(make_epilogues.run(["case_02:naproxen"], SETTINGS, audio_dir=tmp_path, connect=connect))
    return code, ups


def test_script_writes_a_wav_in_the_patients_voice(tmp_path, capsys):
    code, [up] = run_script(tmp_path, PATIENTS["case_02"].missed[0].text)
    assert code == 0 and "WARNING" not in capsys.readouterr().out
    with wave.open(str(tmp_path / "case_02_naproxen.wav")) as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()) == (1, 2, 24000, 2400)
    session = up.sent[0]["session"]
    assert session["audio"]["output"]["voice"] == load_case("case_02").osce_behavior.voice.voice_id
    assert session["max_output_tokens"] == make_epilogues.MAX_OUTPUT_TOKENS and "tools" not in session
    assert up.closed
    message, _ = ep.build("case_02", set(), [], audio_dir=tmp_path)
    assert message["audio"] and message["audio_mime"] == "audio/wav"


def test_script_warns_when_the_words_differ(tmp_path, capsys):
    run_script(tmp_path, "Hello dear, it's only me.")
    assert "differs from the text" in capsys.readouterr().out


def test_script_failure_writes_nothing_and_hides_the_key(tmp_path, capsys):
    code, _ = run_script(tmp_path, "x", status="failed")
    out = capsys.readouterr().out
    assert code == 1 and "FAILED case_02:naproxen" in out and "sk-test" not in out
    assert list(tmp_path.iterdir()) == []
