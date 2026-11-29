"""DELETE /cases/{patient_id}. No network. Every delete here is pointed at tmp_path, never at the real cases."""
from functools import partial

import pytest
from fastapi.testclient import TestClient

from app import cases as cases_mod
from app import main


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "delete_case", partial(cases_mod.delete_case, cases_dir=tmp_path))
    return TestClient(main.app)


def touch(folder, name):
    path = folder / name
    path.write_text("{}", encoding="utf-8")
    return path


def test_delete_removes_only_that_case(client, tmp_path):
    gone, kept = touch(tmp_path, "case_03.json"), touch(tmp_path, "case_04.json")
    res = client.delete("/cases/case_03")
    assert res.status_code == 204 and res.content == b""
    assert not gone.exists() and kept.exists()


def test_delete_works_for_a_file_that_cannot_be_loaded(client, tmp_path):
    broken = touch(tmp_path, "case_05.json")
    assert client.delete("/cases/case_05").status_code == 204
    assert not broken.exists()


@pytest.mark.parametrize("patient_id", sorted(cases_mod.PROTECTED_CASE_IDS))
def test_built_in_patients_are_refused(client, tmp_path, patient_id):
    path = touch(tmp_path, f"{patient_id}.json")
    res = client.delete(f"/cases/{patient_id}")
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "protected_case"
    assert path.exists()


def test_unknown_id_is_404(client):
    res = client.delete("/cases/case_42")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("patient_id", ["case_3", "case_003", "rubric", "case_03.json", "..%5Ccase_03"])
def test_bad_id_is_400_and_deletes_nothing(client, tmp_path, patient_id):
    path = touch(tmp_path, "case_03.json")
    res = client.delete(f"/cases/{patient_id}")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "bad_request"
    assert path.exists()


def test_list_marks_only_saved_cases_as_deletable():
    flags = {p["patient_id"]: p["deletable"] for p in cases_mod.list_patients()}
    assert flags["case_01"] is False and flags["case_02"] is False
    assert all(flag for pid, flag in flags.items() if pid not in cases_mod.PROTECTED_CASE_IDS)


def test_cors_allows_delete():
    headers = {"Origin": main.CORS_ORIGINS[0], "Access-Control-Request-Method": "DELETE"}
    res = TestClient(main.app).options("/cases/case_03", headers=headers)
    assert res.status_code == 200
    assert "DELETE" in res.headers["access-control-allow-methods"]
