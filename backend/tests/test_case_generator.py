"""Case creator: POST /generate-case and POST /cases, the lint rules, the persona field. No network, no real files."""
import asyncio
import copy
import json
from functools import partial
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import case_generator as gen
from app import cases as cases_mod
from app import gen_adapter, main
from app.case_lint import lint_case
from app.cases import CASES_DIR, load_case, next_patient_id, save_case
from app.config import Settings
from app.models import PatientCase
from app.personas import PERSONAS, case_persona

SETTINGS = Settings(openai_api_key="sk-test-not-real", generate_model="fake-gen-model", generate_timeout_seconds=2)
VIGNETTE = "A 34 year old nurse with asthma, wheezy at night, who keeps skipping her preventer inhaler."


def base_case() -> dict:
    """A valid case without id/version: case_01 with a different disease's wording is not needed for these checks."""
    data = json.loads((CASES_DIR / "case_02.json").read_text(encoding="utf-8"))
    data.pop("patient_id")
    data.pop("schema_version")
    data["osce_behavior"]["avoid_terms"] = ["asthma", "bronchospasm", "wheeze", "dyspnoea"]
    data["osce_behavior"]["rubric_extra"] = [
        {"id": "worse_at_night", "section": "presenting_complaint", "label": "Asked whether it is worse at night",
         "critical": True, "hint": "Any question about symptoms at night or when lying down."},
        {"id": "inhaler_use", "section": "medication", "label": "Asked how often a reliever is needed",
         "critical": False, "hint": "Asks how often the patient needs a reliever inhaler."},
    ]
    return data


class FakeCall:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def __call__(self, settings, instructions, content):
        self.calls.append((instructions, content))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, {"input_tokens": 100, "output_tokens": 50}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "settings_provider", lambda: SETTINGS)
    monkeypatch.setattr(main, "save_case", partial(save_case, cases_dir=tmp_path))
    return TestClient(main.app)


def post_generate(client, monkeypatch, fake, body=None, settings=None):
    monkeypatch.setattr(main, "generate_call", fake)
    if settings is not None:
        monkeypatch.setattr(main, "settings_provider", lambda: settings)
    return client.post("/generate-case", json=body if body is not None else {"vignette": VIGNETTE})


# ---------- persona field ----------

def test_builtin_personas_unchanged():
    assert case_persona(load_case("case_01")) == "stoic_downplayer"
    assert case_persona(load_case("case_02")) == "anxious_talker"


def test_case_persona_wins_and_unknown_id_is_generic():
    data = base_case()
    case = PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"})
    assert case_persona(case) == "generic"
    data["osce_behavior"]["persona"] = "anxious_talker"
    case = PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"})
    assert case_persona(case) == "anxious_talker"


def test_persona_literal_matches_personas_table():
    allowed = set(PatientCase.model_json_schema()["$defs"]["OsceBehavior"]["properties"]["persona"]["anyOf"][0]["enum"])
    assert allowed == set(PERSONAS)
    schema = json.loads((CASES_DIR.parent / "schema" / "patient_case.schema.json").read_text(encoding="utf-8"))
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "persona" in node.get("properties", {}):
                found.append(set(node["properties"]["persona"]["enum"]))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    assert found == [set(PERSONAS)]


# ---------- lint ----------

def test_existing_cases_pass_lint():
    for pid in cases_mod.list_patient_ids():
        assert lint_case(load_case(pid)) == [], pid


def test_lint_finds_problems():
    data = base_case()
    facts = data["clinical_background"]["facts"]
    locked = next(f for f in facts if f["disclosure"] == "specific_follow_up")
    locked.pop("reveal_patterns", None)
    facts[0]["patient_says"] = "One. Two. Three sentences here."
    data["osce_behavior"]["voice"]["voice_id"] = "not_a_voice"
    problems = lint_case(PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"}))
    text = "\n".join(problems)
    assert f"fact {locked['id']}: locked fact has no reveal_patterns" in text
    assert "3 sentences" in text
    assert "not_a_voice" in text


# ---------- ids and saving ----------

def test_next_id_fills_first_gap(tmp_path):
    for n in (0, 1, 3):
        (tmp_path / f"case_{n:02d}.json").write_text("{}")
    assert next_patient_id(tmp_path) == "case_02"


def test_next_id_exhausted(tmp_path):
    for n in range(100):
        (tmp_path / f"case_{n:02d}.json").write_text("{}")
    with pytest.raises(cases_mod.CaseLimitReached):
        next_patient_id(tmp_path)


def test_save_case_assigns_id_ignores_given_id_and_never_overwrites(tmp_path):
    data = {**base_case(), "patient_id": "case_01"}
    first = save_case(data, tmp_path)
    second = save_case(data, tmp_path)
    assert (first.patient_id, second.patient_id) == ("case_00", "case_01")
    assert load_case("case_00", tmp_path).public_card == first.public_card


def test_save_that_fails_while_writing_leaves_no_file(monkeypatch, tmp_path):
    real_open = Path.open

    class DiskFull:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, chunk):
            self.f.write(chunk[:5])
            raise OSError("no space left on device")

    def failing_open(path, mode="r", *args, **kwargs):
        f = real_open(path, mode, *args, **kwargs)
        return DiskFull(f) if "x" in mode else f

    monkeypatch.setattr(Path, "open", failing_open)
    with pytest.raises(OSError):
        save_case(base_case(), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_list_patients_skips_a_broken_file_without_logging_its_content(tmp_path, caplog):
    good = save_case(base_case(), tmp_path)
    (tmp_path / "case_07.json").write_text('{"truth": "secret fact', encoding="utf-8")
    (tmp_path / "case_08.json").write_text('{"truth": "secret fact"}', encoding="utf-8")
    assert [p["patient_id"] for p in cases_mod.list_patients(tmp_path)] == [good.patient_id]
    assert "case_07" in caplog.text and "case_08" in caplog.text
    assert "secret fact" not in caplog.text
    assert next_patient_id(tmp_path) != "case_07"


# ---------- /generate-case ----------

def test_generate_ok_returns_draft_and_writes_nothing(client, monkeypatch, tmp_path):
    fake = FakeCall(base_case())
    res = post_generate(client, monkeypatch, fake)
    assert res.status_code == 200
    body = res.json()
    assert body["problems"] == []
    assert body["case"]["patient_id"].startswith("case_") and body["case"]["schema_version"] == "1.0"
    assert "not medically reviewed" in body["notice"]
    assert list(tmp_path.iterdir()) == []
    assert len(fake.calls) == 1


def test_generate_sends_vignette_and_requirements_not_a_key(client, monkeypatch):
    fake = FakeCall(base_case())
    post_generate(client, monkeypatch, fake, {"vignette": VIGNETTE, "age": 34, "sex": "female", "persona": "anxious_talker"})
    instructions, content = fake.calls[0]
    assert VIGNETTE in content and "age 34" in content and "persona anxious_talker" in content
    assert "sk-test-not-real" not in instructions + content
    assert "JSON" in instructions


def test_generate_retries_once_with_the_problems(client, monkeypatch):
    broken = base_case()
    broken["public_card"]["sex"] = "robot"
    fake = FakeCall(broken, base_case())
    res = post_generate(client, monkeypatch, fake)
    assert res.status_code == 200 and res.json()["problems"] == []
    assert len(fake.calls) == 2
    assert "sex" in fake.calls[1][1] and "Previous JSON" in fake.calls[1][1]


def test_generate_invalid_twice_is_422_with_problems(client, monkeypatch):
    broken = base_case()
    broken["public_card"]["sex"] = "robot"
    res = post_generate(client, monkeypatch, FakeCall(broken, copy.deepcopy(broken)))
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "invalid_case" and any("sex" in p for p in err["problems"])


def test_generate_lint_problems_stay_in_the_draft(client, monkeypatch):
    bad = base_case()
    bad["osce_behavior"]["voice"]["voice_id"] = "not_a_voice"
    res = post_generate(client, monkeypatch, FakeCall(bad, copy.deepcopy(bad)))
    assert res.status_code == 200
    assert any("not_a_voice" in p for p in res.json()["problems"])


def lint_failing_case() -> dict:
    """Schema-valid, but it breaks a quality rule, so generate() asks the model again."""
    data = base_case()
    data["osce_behavior"]["voice"]["voice_id"] = "not_a_voice"
    return data


def test_generate_failed_retry_keeps_the_first_valid_draft(client, monkeypatch):
    fake = FakeCall(lint_failing_case(), gen_adapter.GenerationFailed("model http 500"))
    res = post_generate(client, monkeypatch, fake)
    assert res.status_code == 200 and len(fake.calls) == 2
    assert any("not_a_voice" in p for p in res.json()["problems"])


def test_generate_slow_retry_keeps_the_first_valid_draft(client, monkeypatch):
    calls = []

    async def slow_retry(settings, instructions, content):
        calls.append(content)
        if len(calls) > 1:
            await asyncio.sleep(30)
        return lint_failing_case(), {"input_tokens": 1, "output_tokens": 1}

    quick = Settings(openai_api_key="sk-test-not-real", generate_model="m", generate_timeout_seconds=0.2)
    res = post_generate(client, monkeypatch, slow_retry, settings=quick)
    assert res.status_code == 200 and len(calls) == 2
    assert any("not_a_voice" in p for p in res.json()["problems"])


def test_generate_failed_retry_without_a_valid_draft_is_502(client, monkeypatch):
    broken = base_case()
    broken["public_card"]["sex"] = "robot"
    res = post_generate(client, monkeypatch, FakeCall(broken, gen_adapter.GenerationFailed("model http 500")))
    assert res.status_code == 502 and res.json()["error"]["code"] == "generation_failed"


def test_generate_model_ids_are_overridden(client, monkeypatch):
    out = {**base_case(), "patient_id": "case_99", "schema_version": "9.9"}
    res = post_generate(client, monkeypatch, FakeCall(out))
    assert res.json()["case"]["patient_id"] != "case_99" and res.json()["case"]["schema_version"] == "1.0"


@pytest.mark.parametrize("body", [{}, {"vignette": "too short"}, {"vignette": VIGNETTE, "sex": "x"},
                                  {"vignette": VIGNETTE, "extra": 1}, {"vignette": "x" * 4001}])
def test_generate_bad_request_400(client, monkeypatch, body):
    res = post_generate(client, monkeypatch, FakeCall(base_case()), body)
    assert res.status_code == 400 and res.json()["error"]["code"] == "bad_request"


def test_generate_not_configured_502(client, monkeypatch):
    res = post_generate(client, monkeypatch, FakeCall(), settings=Settings())
    assert res.status_code == 502 and res.json()["error"]["code"] == "generation_failed"


def test_generate_model_failure_502_without_details(client, monkeypatch):
    res = post_generate(client, monkeypatch, FakeCall(gen_adapter.GenerationFailed("model http 500")))
    assert res.status_code == 502
    assert "500" not in json.dumps(res.json())


# ---------- /cases ----------

def test_save_ok_then_served(client, monkeypatch, tmp_path):
    res = client.post("/cases", json={**base_case(), "patient_id": "case_55"})
    assert res.status_code == 201
    assert res.json()["patient_id"] == "case_00"
    assert res.json()["public_card"]["display_name"]
    assert (tmp_path / "case_00.json").is_file()
    assert load_case("case_00", tmp_path).osce_behavior.voice.voice_id


@pytest.mark.parametrize("terms, stored", [
    (["asthma", "asthma"], ["asthma"]),
    (["Asthma", " asthma ", "bronchospasm", "wheeze"], ["asthma", "bronchospasm"]),  # "wheeze": an everyday word
    ([], None),
])
def test_save_stores_the_cleaned_avoid_terms(client, tmp_path, terms, stored):
    data = base_case()
    data["osce_behavior"]["avoid_terms"] = terms
    res = client.post("/cases", json=data)
    assert res.status_code == 201
    assert load_case(res.json()["patient_id"], tmp_path).osce_behavior.avoid_terms == stored


def test_save_rejects_invalid_and_lint_problems_and_writes_nothing(client, tmp_path):
    bad = base_case()
    bad["osce_behavior"]["voice"]["voice_id"] = "not_a_voice"
    assert client.post("/cases", json=bad).status_code == 422
    broken = base_case()
    del broken["osce_behavior"]
    res = client.post("/cases", json=broken)
    assert res.status_code == 422 and res.json()["error"]["problems"]
    assert client.post("/cases", json=[1]).status_code == 400
    assert list(tmp_path.iterdir()) == []


# ---------- adapter ----------

def test_adapter_request_shape_and_parse():
    body = gen_adapter.build_request("m", "instr", "content", 5000, "low")
    assert body["text"] == {"format": {"type": "json_object"}} and body["store"] is False
    assert body["reasoning"] == {"effort": "low"} and body["max_output_tokens"] == 5000
    assert "reasoning" not in gen_adapter.build_request("m", "i", "c", 5000, None)


def test_adapter_call_parses_output_and_maps_errors():
    def ok(request):
        assert request.headers["authorization"].startswith("Bearer ")
        return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "{\"a\": 1}"}]}], "usage": {"input_tokens": 3, "output_tokens": 2}})

    parsed, usage = asyncio.run(gen_adapter.call(SETTINGS, "i", "c", transport=httpx.MockTransport(ok)))
    assert parsed == {"a": 1} and usage == {"input_tokens": 3, "output_tokens": 2}
    with pytest.raises(gen_adapter.GenerationFailed):
        asyncio.run(gen_adapter.call(SETTINGS, "i", "c", transport=httpx.MockTransport(lambda r: httpx.Response(500))))


def test_case_persona_reaches_the_prompt():
    from app import prompt as prompt_mod
    from app.personas import PERSONA_LINES

    data = base_case()
    data["osce_behavior"]["persona"] = "stoic_downplayer"
    case = PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"})
    text = prompt_mod.render_prompt(case)
    assert PERSONA_LINES["stoic_downplayer"] in text
    data["osce_behavior"].pop("persona")
    plain = PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"})
    assert PERSONA_LINES["stoic_downplayer"] not in prompt_mod.render_prompt(plain)
