"""GET /cases/{patient_id}, the teacher's patient file. No network. It must be shut unless it is switched on."""
import pytest
from fastapi.testclient import TestClient

from app import cases as cases_mod
from app import config, main


def client_with(monkeypatch, **settings):
    monkeypatch.setattr(main, "settings_provider", lambda: config.Settings(**settings))
    return TestClient(main.app)


@pytest.fixture
def switched_on(monkeypatch):
    return client_with(monkeypatch, teacher_view_enabled=True)


def test_off_by_default_and_reads_no_case(monkeypatch):
    assert config.Settings().teacher_view_enabled is False

    def must_not_read(*args, **kwargs):
        raise AssertionError("a case was read while the switch is off")

    monkeypatch.setattr(main, "load_case", must_not_read)
    for patient_id in ("case_01", "case_98", "rubric"):  # the answer does not say which ids exist
        res = client_with(monkeypatch).get(f"/cases/{patient_id}")
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "teacher_view_off"
        assert set(res.json()) == {"error"}


@pytest.mark.parametrize("raw, expected", [(None, False), ("", False), ("0", False), ("maybe", False), ("1", True)])
def test_switch_is_read_from_the_environment(monkeypatch, raw, expected):
    monkeypatch.setattr(config, "load_env", lambda: None)  # never the real .env
    if raw is None:
        monkeypatch.delenv("TEACHER_VIEW", raising=False)
    else:
        monkeypatch.setenv("TEACHER_VIEW", raw)
    assert config.get_settings().teacher_view_enabled is expected


@pytest.mark.parametrize("patient_id", ["case_01", "case_02"])
def test_only_the_listed_fields_leave_the_server(switched_on, patient_id):
    res = switched_on.get(f"/cases/{patient_id}")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    assert set(body) == {"patient_id", "public_card", "clinical_background", "osce_behavior"}
    assert set(body["clinical_background"]) == {"occupation", "social_context", "facts"}
    assert set(body["osce_behavior"]) == cases_mod.FILE_BEHAVIOUR_FIELDS
    case = cases_mod.load_case(patient_id)
    facts = body["clinical_background"]["facts"]
    assert [f["id"] for f in facts] == [f.id for f in case.clinical_background.facts]
    for fact in facts:
        assert set(fact) <= cases_mod.FILE_FACT_FIELDS
        assert {"category", "truth", "patient_says", "disclosure"} <= set(fact)
    for kept_back in ("reveal_patterns", "voice_id", "tone_instructions", "emotional_cues", "avoid_terms",
                      "rubric_extra"):
        assert kept_back not in res.text


def test_bad_and_unknown_ids(switched_on):
    assert switched_on.get("/cases/rubric").status_code == 400
    assert switched_on.get("/cases/case_98").status_code == 404


def test_patient_list_stays_public_when_switched_on(switched_on):
    body = switched_on.get("/patients").text
    for forbidden in ("clinical_background", "osce_behavior", "truth"):
        assert forbidden not in body


def test_file_content_is_not_logged(switched_on, caplog):
    caplog.set_level("INFO", logger="medvox.evaluate")
    switched_on.get("/cases/case_01")
    own = "".join(r.getMessage() for r in caplog.records if r.name.startswith("medvox"))
    assert "case_01" in own
    assert cases_mod.load_case("case_01").clinical_background.facts[0].truth not in own
