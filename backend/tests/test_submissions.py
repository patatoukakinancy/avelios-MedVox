"""/submissions: a student's recording and the teacher's comment. No network. Files only in tmp_path."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import main
from app import submissions as subs

MEDIA = b"not really a video, only bytes " * 20
WEBM = {"content-type": "video/webm;codecs=vp8,opus"}


@pytest.fixture
def store(monkeypatch, tmp_path):
    folder = tmp_path / "submissions"
    monkeypatch.setattr(main, "submissions_dir", folder)
    return folder


@pytest.fixture
def client(store):
    return TestClient(main.app)


def send(client, content=MEDIA, headers=WEBM, **params):
    query = {"patient_id": "case_01", "kind": "video", "seconds": 65, **params}
    return client.post("/submissions", params=query, content=content, headers=headers)


def test_send_list_play_and_comment(client, store):
    res = send(client, student_name="  Ελένη  ")
    assert res.status_code == 201
    made = res.json()
    assert set(made) == set(subs.PUBLIC_FIELDS)
    assert made["student_name"] == "Ελένη" and made["patient_name"] and made["comment"] is None
    assert made["bytes"] == len(MEDIA) and made["seconds"] == 65
    assert sorted(p.suffix for p in store.iterdir()) == [".json", ".webm"]
    assert client.get("/submissions").json() == [made]

    played = client.get(f"/submissions/{made['id']}/media")
    assert played.content == MEDIA
    assert played.headers["content-type"] == "video/webm"
    assert played.headers["x-content-type-options"] == "nosniff"
    part = client.get(f"/submissions/{made['id']}/media", headers={"Range": "bytes=4-9"})
    assert part.status_code == 206 and part.content == MEDIA[4:10]

    reviewed = client.put(f"/submissions/{made['id']}/comment", json={"comment": " Good opening question. "})
    assert reviewed.status_code == 200
    assert reviewed.json()["comment"] == "Good opening question."
    assert reviewed.json()["commented_at"]
    assert client.get("/submissions").json() == [reviewed.json()]


def test_name_is_optional_and_audio_is_accepted(client, store):
    res = send(client, headers={"content-type": "audio/mp4"}, kind="audio")
    assert res.status_code == 201 and res.json()["student_name"] is None
    assert sorted(p.suffix for p in store.iterdir()) == [".json", ".m4a"]


def test_newest_first(client, monkeypatch):
    times = iter(["2026-01-01T10:00:00.000+00:00", "2026-01-02T10:00:00.000+00:00"])
    monkeypatch.setattr(subs, "_now", lambda: next(times))
    first, second = send(client).json(), send(client).json()
    assert [s["id"] for s in client.get("/submissions").json()] == [second["id"], first["id"]]


def test_nothing_sent_yet(client, store):
    assert client.get("/submissions").json() == []
    assert not store.exists()


@pytest.mark.parametrize("params, headers", [
    ({"kind": "image"}, WEBM),
    ({"kind": "audio"}, WEBM),  # does not match the media type
    ({}, {"content-type": "text/html"}),
    ({}, {}),
    ({"seconds": "soon"}, WEBM),
    ({"seconds": -1}, WEBM),
    ({"student_name": "x" * 61}, WEBM),
    ({"patient_id": "../case_01"}, WEBM),
])
def test_bad_requests_store_nothing(client, store, params, headers):
    res = send(client, headers=headers, **params)
    assert res.status_code == 400 and res.json()["error"]["code"] == "bad_request"
    assert not store.exists()


def test_unknown_patient(client, store):
    res = send(client, patient_id="case_98")
    assert res.status_code == 404 and not store.exists()


def test_too_large_and_empty_leave_no_file(client, monkeypatch, store):
    monkeypatch.setattr(main, "submission_max_bytes", len(MEDIA) - 1)
    res = send(client)
    assert res.status_code == 413 and res.json()["error"]["code"] == "too_large"
    assert send(client, content=b"").status_code == 400
    assert list(store.iterdir()) == []


def test_cut_off_upload_leaves_no_file(tmp_path):
    async def chunks():
        yield b"first part"
        raise ConnectionError("client went away")

    with pytest.raises(ConnectionError):
        asyncio.run(subs.save(chunks(), patient_id="case_01", patient_name="A", student_name=None, kind="video",
                              mime="video/webm", seconds=1, directory=tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_limit(client, monkeypatch):
    monkeypatch.setattr(subs, "MAX_SUBMISSIONS", 1)
    assert send(client).status_code == 201
    res = send(client)
    assert res.status_code == 409 and res.json()["error"]["code"] == "submission_limit"


@pytest.mark.parametrize("sid", ["0" * 32, "abc", "..%5C..%5Crubric", "rubric"])
def test_unknown_or_bad_id_is_404(client, sid):
    assert client.get(f"/submissions/{sid}/media").status_code == 404
    assert client.put(f"/submissions/{sid}/comment", json={"comment": "x"}).status_code == 404


@pytest.mark.parametrize("body", [{}, {"comment": "   "}, {"comment": 3}, {"comment": "x" * 2001}, ["x"]])
def test_bad_comment(client, body):
    sid = send(client).json()["id"]
    assert client.put(f"/submissions/{sid}/comment", json=body).status_code == 400
    assert client.get("/submissions").json()[0]["comment"] is None


def test_broken_file_is_left_out_without_logging_its_content(client, store, caplog):
    made = send(client).json()
    (store / f"{'a' * 32}.json").write_text('{"comment": "private words', encoding="utf-8")
    assert [s["id"] for s in client.get("/submissions").json()] == [made["id"]]
    assert "private words" not in caplog.text


def test_name_and_comment_are_not_logged(client, caplog):
    caplog.set_level("INFO", logger="medvox.submissions")
    sid = send(client, student_name="Nikos").json()["id"]
    client.put(f"/submissions/{sid}/comment", json={"comment": "private words"})
    own = "".join(r.getMessage() for r in caplog.records if r.name.startswith("medvox"))
    assert sid in own and "Nikos" not in own and "private words" not in own


def test_cors_allows_put():
    headers = {"Origin": main.CORS_ORIGINS[0], "Access-Control-Request-Method": "PUT"}
    res = TestClient(main.app).options(f"/submissions/{'0' * 32}/comment", headers=headers)
    assert res.status_code == 200
    assert "PUT" in res.headers["access-control-allow-methods"]
