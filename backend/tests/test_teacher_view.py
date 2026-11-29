"""GET /cases/{patient_id}, the teacher's patient file. No network."""
import pytest
from fastapi.testclient import TestClient

from app import cases as cases_mod
from app import main


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.mark.parametrize("patient_id", ["case_01", "case_02"])
def test_only_the_listed_fields_leave_the_server(client, patient_id):
    res = client.get(f"/cases/{patient_id}")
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


def test_bad_and_unknown_ids(client):
    for patient_id, status, code in (("rubric", 400, "bad_request"), ("case_98", 404, "not_found")):
        res = client.get(f"/cases/{patient_id}")
        assert res.status_code == status
        assert res.json()["error"]["code"] == code


def test_patient_list_stays_public(client):
    body = client.get("/patients").text
    for forbidden in ("clinical_background", "osce_behavior", "truth"):
        assert forbidden not in body


def test_file_content_is_not_logged(client, caplog):
    caplog.set_level("INFO", logger="medvox.evaluate")
    client.get("/cases/case_01")
    own = "".join(r.getMessage() for r in caplog.records if r.name.startswith("medvox"))
    assert "case_01" in own
    assert cases_mod.load_case("case_01").clinical_background.facts[0].truth not in own
