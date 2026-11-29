"""Per-case feedback items (osce_behavior.rubric_extra) and per-case jargon (osce_behavior.avoid_terms).

Both are backend-only: never in the patient prompt, never sent to the frontend.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import cases as cases_mod
from app import evaluate as ev
from app import main
from app import prompt as prompt_mod
from app.case_lint import lint_case
from app.cases import CASES_DIR, load_case
from app.config import Settings
from app.models import PatientCase
from tests.test_case_generator import FakeCall, base_case, client, post_generate  # noqa: F401  (client is a fixture)


def make_case(**behavior_changes) -> PatientCase:
    data = base_case()
    data["osce_behavior"].update(behavior_changes)
    return PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"})


# ---------- backend-only fields: prompt, schema, validation ----------

def test_backend_only_fields_never_reach_the_patient_prompt():
    with_fields = make_case()
    without = make_case(avoid_terms=None, rubric_extra=None)
    for locked in (False, True):
        text = prompt_mod.render_prompt(with_fields, locked=locked)
        assert text == prompt_mod.render_prompt(without, locked=locked)
        assert "bronchospasm" not in text and "worse_at_night" not in text and '"persona"' not in text


def test_existing_prompts_have_no_null_persona():
    for pid in cases_mod.list_patient_ids():
        assert '"persona"' not in prompt_mod.render_prompt(load_case(pid))


def test_schema_file_documents_the_new_fields():
    text = (CASES_DIR.parent / "schema" / "patient_case.schema.json").read_text(encoding="utf-8")
    json.loads(text)
    assert '"avoid_terms"' in text and '"rubric_extra"' in text


def item(i, section="allergy"):
    return {"id": i, "section": section, "label": "x", "critical": False}


@pytest.mark.parametrize("changes", [
    {"avoid_terms": ["asthma", "Asthma"]},
    {"avoid_terms": ["  "]},
    {"avoid_terms": []},
    {"rubric_extra": [item("a", "nonsense")]},
    {"rubric_extra": [item("Bad Id")]},
    {"rubric_extra": [item("a"), item("a")]},
    {"rubric_extra": [item(f"i{n}") for n in range(13)]},
])
def test_invalid_backend_only_fields_rejected(changes):
    with pytest.raises(Exception):
        make_case(**changes)


# ---------- rubric per case ----------

def test_rubric_for_case_adds_extras_after_core():
    core = ev.get_rubric()
    merged = ev.rubric_for_case(make_case())
    assert merged[: len(core)] == core
    assert [i.item_id for i in merged[len(core):]] == ["worse_at_night", "inhaler_use"]
    assert merged[len(core)].critical is True and merged[len(core)].section == "presenting_complaint"


def test_rubric_for_case_without_extras_is_the_core_and_collisions_are_skipped():
    assert ev.rubric_for_case(load_case("case_01")) == ev.get_rubric()
    clash = make_case(rubric_extra=[{**item("onset"), "critical": True}])
    assert ev.rubric_for_case(clash) == ev.get_rubric()
    assert any("collides" in p for p in lint_case(clash))


def test_evaluate_uses_case_extras_and_sends_only_questions_to_the_model(monkeypatch, tmp_path):
    data = {**base_case(), "patient_id": "case_00", "schema_version": "1.0"}
    (tmp_path / "case_00.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(main, "load_case", lambda pid: load_case(pid, tmp_path))
    monkeypatch.setattr(main, "settings_provider",
                        lambda: Settings(openai_api_key="sk-test-not-real", eval_model="fake", eval_timeout_seconds=2))
    seen = {}

    async def fake(settings, instructions, content, schema):
        seen.update(content=content, schema=schema)
        return {"worse_at_night": 0, "onset": 0}, {}

    monkeypatch.setattr(main, "evaluate_call", fake)
    transcript = [{"role": "user", "text": "Is it worse at night when you lie down, and when did it start?"},
                  {"role": "patient", "text": "Yes, a bit."}]
    res = TestClient(main.app).post("/evaluate", json={"patient_id": "case_00", "transcript": transcript})
    assert res.status_code == 200
    items = {i["item_id"]: i for i in res.json()["items"]}
    assert len(items) == len(ev.get_rubric()) + 2
    assert items["worse_at_night"]["turn"] == 0 and items["worse_at_night"]["critical"] is True
    assert items["inhaler_use"]["turn"] is None
    assert set(items["worse_at_night"]) == {"item_id", "section", "label", "critical", "turn"}  # hint stays model-only
    assert "worse_at_night" in seen["schema"]["required"]
    for fact in data["clinical_background"]["facts"]:
        assert fact["truth"] not in seen["content"]  # the grading model never sees case facts


# ---------- jargon per case ----------

def test_lint_flags_case_avoid_terms_in_symptom_lines_but_not_in_told_by_doctor_facts():
    data = base_case()
    facts = data["clinical_background"]["facts"]
    symptom = next(f for f in facts if f["category"] in ("presenting_complaint", "associated_symptom"))
    symptom["patient_says"] = "I get a bit of bronchospasm at night."
    history = next(f for f in facts if f["category"] == "past_medical_history")
    history["patient_says"] = "My doctor said I have asthma."
    data["osce_behavior"]["opening_line"] = "Probably just my asthma playing up."
    problems = lint_case(PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"}))
    text = "\n".join(problems)
    assert f"fact {symptom['id']}" in text and "bronchospasm" in text
    assert "opening_line" in text and "asthma" in text
    assert f"fact {history['id']}" not in text


def test_lint_generic_jargon_without_avoid_terms():
    data = base_case()
    data["osce_behavior"].pop("avoid_terms")
    fact = next(f for f in data["clinical_background"]["facts"] if f["category"] == "associated_symptom")
    fact["patient_says"] = "I get dyspnoea and some tonsillitis."
    problems = lint_case(PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"}))
    assert any("dyspnoea" in p and "tonsillitis" in p for p in problems)


def test_lint_require_extras_asks_for_both_fields():
    case = make_case(avoid_terms=None, rubric_extra=None)
    assert lint_case(case) == []
    text = "\n".join(lint_case(case, require_extras=True))
    assert "avoid_terms is missing" in text and "rubric_extra is missing" in text


def test_generator_asks_for_the_new_fields_and_retries_when_missing(client, monkeypatch):  # noqa: F811
    bare = base_case()
    bare["osce_behavior"].pop("avoid_terms")
    bare["osce_behavior"].pop("rubric_extra")
    fake = FakeCall(bare, base_case())
    res = post_generate(client, monkeypatch, fake)
    assert res.status_code == 200 and res.json()["problems"] == []
    assert "avoid_terms" in fake.calls[0][0] and "rubric_extra" in fake.calls[0][0]
    assert "avoid_terms is missing" in fake.calls[1][1]
    assert res.json()["case"]["osce_behavior"]["avoid_terms"]


def test_save_does_not_require_the_extras(client):  # noqa: F811
    bare = base_case()
    bare["osce_behavior"].pop("avoid_terms")
    bare["osce_behavior"].pop("rubric_extra")
    assert client.post("/cases", json=bare).status_code == 201


def test_behavior_check_jargon_uses_case_avoid_terms(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import behavior_check as bc

    records = [{"say": "How is the breathing?", "reply": "It is a bit of bronchospasm.", "checks": [],
                "latency": None, "error": None}]
    monkeypatch.setattr(bc, "case_avoid_terms", lambda patient: ["bronchospasm"])
    rows = bc.evaluate("case_01", {}, records, opening_line="Probably just indigestion.")
    jargon = [r for r in rows if r["check"] == "jargon"]
    assert len(jargon) == 1 and jargon[0]["status"] != bc.PASS and "bronchospasm" in jargon[0]["detail"]
    monkeypatch.setattr(bc, "case_avoid_terms", lambda patient: [])
    rows = bc.evaluate("case_01", {}, records, opening_line="Probably just indigestion.")
    assert [r for r in rows if r["check"] == "jargon"][0]["status"] == bc.PASS
