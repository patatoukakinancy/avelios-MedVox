"""Consistency ledger: numbers, medicines and locked facts in the patient's replies. Pure + relay log tests."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main
from app.cases import load_case
from app.ledger import build_ledger, drugs_in, numbers_in
from app.prompt import is_locked
from tests.test_tool_turns import Fake, URL_TEXT, end, harness, setup, text_turn, text_resp  # noqa: F401


@pytest.mark.parametrize("text,expected", [
    ("about fifteen a day", {15}), ("since I was twenty", {20}), ("fifty-two", {52}), ("twenty five", {25}),
    ("Three or four times a week", {3, 4}), ("5 mg", {5}), ("one of those days, that one", set()),
    ("a couple of months", set()), ("Perhaps four out of ten", {4, 10}),
])
def test_numbers_in(text, expected):
    assert numbers_in(text) == expected


def test_drugs_in():
    assert drugs_in("Amlodipine, and some Ibuprofen from the chemist.") == {"amlodipine", "ibuprofen"}
    assert drugs_in("blood pressure tablet") == set()


def led(pid="case_01"):
    return build_ledger(load_case(pid))


def test_locked_leaks_detected_then_allowed_after_reveal():
    l = led()
    said = "Amlodipine, five milligrams. Honestly, I forget it two or three times a week."
    v = l.check(said, "Do you take any regular medicines?", set())
    # "five" also appears elsewhere in the case (5/10), so that number alone would not flag this; the name does
    got = {(x.kind, x.value, x.fact_id) for x in v}
    assert ("locked_drug", "amlodipine", "bp_medication") in got
    assert ("locked_number", "5", "bp_medication") not in got
    assert all(x.kind.startswith("locked") and x.fact_id == "bp_medication" for x in v)
    assert l.leaks == len(v) and l.turns == 1
    assert l.check(said, "What is the tablet called?", {"bp_medication"}) == []


def test_smoking_number_is_a_leak_only_before_reveal():
    l = led()
    assert [x.kind for x in l.check("About fifteen a day.", "Do you smoke?", set())] == ["locked_number"]
    assert l.check("About fifteen a day.", "How many a day?", {"smoking"}) == []


def test_invented_number_and_drug():
    l = led()
    v = l.check("I take lisinopril, 40 milligrams.", "Any medicines?", set())
    assert {(x.kind, x.value) for x in v} == {("invented_drug", "lisinopril"), ("invented_number", "40")}
    assert all(x.fact_id is None for x in v)


def test_student_echo_is_exempt():
    l = led()
    assert l.check("Naproxen? I'm not sure what that is.", "Do you take naproxen?", set()) == []
    assert l.check("Sorry, 40? I don't follow.", "Is your pressure 140 over 40?", set()) == []


def test_public_card_and_persona_numbers_allowed():
    l = led()
    assert l.check("I'm fifty-eight.", "How old are you?", set()) == []


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
def test_no_false_positives_on_our_own_lines(pid):
    case = load_case(pid)
    l = build_ledger(case)
    revealed = {f.id for f in case.clinical_background.facts if is_locked(f)}
    for f in case.clinical_background.facts:
        for text in (f.patient_says, f.first_answer):
            if text:
                assert l.check(text, "", revealed) == [], (f.id, text)
    assert l.check(case.osce_behavior.opening_line, "", set()) == []
    # first answers are allowed with nothing revealed
    for f in case.clinical_background.facts:
        if is_locked(f) and f.first_answer:
            assert l.check(f.first_answer, "", set()) == [], f.id


def test_relay_logs_violation_and_summary(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    setup(harness, Fake([lambda rid: text_resp(rid, "Amlodipine, five milligrams, every day.")]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws, "Do you take any regular medicines?")
        end(ws)
    lines = [r.getMessage() for r in caplog.records]
    assert any("ledger locked_drug value=amlodipine fact_id=bp_medication" in m for m in lines)
    assert any("ledger replies=1 violations=1 locked_leaks=1" in m for m in lines)
    # log only: the reply still reaches the client untouched
    assert any(m["type"] == "transcript.final" and m["role"] == "patient" and "Amlodipine" in m["text"] for m in msgs)
    assert "Amlodipine" not in "\n".join(r.getMessage() for r in caplog.records if "ledger" in r.getMessage())


def test_relay_clean_reply_logs_zero(harness, caplog):
    caplog.set_level(logging.INFO, logger="medvox.session")
    setup(harness, Fake([lambda rid: text_resp(rid, "Just a blood pressure tablet.")]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        text_turn(ws, "Do you take any regular medicines?")
        end(ws)
    lines = [r.getMessage() for r in caplog.records]
    assert any("ledger replies=1 violations=0 locked_leaks=0" in m for m in lines)
    assert not any("ledger locked" in m or "ledger invented" in m for m in lines)
