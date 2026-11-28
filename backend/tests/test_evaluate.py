"""POST /evaluate, offline: fake model call (main.evaluate_call) and httpx.MockTransport for the adapter."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import eval_adapter, main
from app import evaluate as ev
from app.cases import load_case
from app.config import Settings

SETTINGS = Settings(openai_api_key="sk-test-not-real", eval_model="fake-eval-model", eval_timeout_seconds=2)

TRANSCRIPT = [
    {"role": "user", "text": "Hello, what brings you in today?"},                     # 0
    {"role": "patient", "text": "Just some indigestion, I smoke a bit."},              # 1
    {"role": "user", "text": "When did it start, and do you smoke?"},                 # 2
    {"role": "patient", "text": "A couple of months ago. Yes, I do."},                 # 3
    {"role": "user", "text": "Any allergies to medicines?"},                          # 4
    {"role": "patient", "text": "None."},                                              # 5
]


class Fake:
    def __init__(self, raw=None, exc=None, delay=0.0):
        self.raw, self.exc, self.delay, self.calls = raw, exc, delay, []

    async def __call__(self, settings, instructions, content, schema):
        self.calls.append({"instructions": instructions, "content": content, "schema": schema})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return self.raw, {"input_tokens": 10, "output_tokens": 5}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "settings_provider", lambda: SETTINGS)
    return TestClient(main.app)


def post(client, monkeypatch, fake, body=None, settings=None):
    monkeypatch.setattr(main, "evaluate_call", fake)
    if settings is not None:
        monkeypatch.setattr(main, "settings_provider", lambda: settings)
    return client.post("/evaluate", json=body if body is not None else {"patient_id": "case_01", "transcript": TRANSCRIPT})


def turns(res):
    return {i["item_id"]: i["turn"] for i in res.json()["items"]}


# ---------- rubric ----------

def test_real_rubric_valid():
    rubric = ev.load_rubric()
    assert len(rubric) == 18 and len({i.item_id for i in rubric}) == 18
    assert all(i.section in ev.SECTIONS and i.label and i.hint for i in rubric)
    assert {i.item_id for i in rubric if i.critical} >= {"onset", "allergies", "smoking", "concerns"}


def test_rubric_labels_hold_no_patient_info():
    text = json.dumps([i.model_dump() for i in ev.load_rubric()]).lower()
    for pid in ("case_01", "case_02"):
        case = load_case(pid)
        for name in case.public_card.display_name.lower().split():
            assert name not in text
        for f in case.clinical_background.facts:
            assert f.truth.lower() not in text and f.patient_says.lower() not in text
    for word in ("atorvastatin", "metformin", "sildenafil", "stent", "grandson", "restaurant", "teacher"):
        assert word not in text


@pytest.mark.parametrize("items, msg", [
    ([{"item_id": "a", "section": "allergy", "label": "x", "critical": True}] * 2, "duplicate"),
    ([{"item_id": "a", "section": "nope", "label": "x", "critical": True}], "section"),
    ([{"item_id": "a", "section": "allergy", "label": "x", "critical": True, "extra": 1}], "extra"),
    ([], "non-empty"),
])
def test_bad_rubric_rejected(tmp_path, items, msg):
    p = tmp_path / "rubric.json"
    p.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")
    with pytest.raises(ValueError):
        ev.load_rubric(p)


# ---------- happy path ----------

def test_all_items_correct_turns(client, monkeypatch):
    fake = Fake({**{i.item_id: None for i in ev.get_rubric()}, "onset": 2, "smoking": 2, "allergies": 4})
    res = post(client, monkeypatch, fake)
    assert res.status_code == 200
    body = res.json()
    assert body["patient_id"] == "case_01"
    assert [i["item_id"] for i in body["items"]] == [i.item_id for i in ev.get_rubric()]
    t = turns(res)
    assert (t["onset"], t["smoking"], t["allergies"], t["family"]) == (2, 2, 4, None)
    smoking = next(i for i in body["items"] if i["item_id"] == "smoking")
    assert smoking == {"item_id": "smoking", "section": "social_history", "label": "Asked about smoking",
                       "critical": True, "turn": 2}


def test_model_input_has_transcript_and_rubric_but_no_case_data(client, monkeypatch):
    fake = Fake({})
    post(client, monkeypatch, fake)
    call = fake.calls[0]
    content = json.loads(call["content"])
    assert content["transcript"][2] == {"turn": 2, "role": "user", "text": TRANSCRIPT[2]["text"]}
    assert {c["item_id"] for c in content["checklist"]} == {i.item_id for i in ev.get_rubric()}
    assert all(c["hint"] for c in content["checklist"])
    case = load_case("case_01")
    blob = call["instructions"] + call["content"]
    for f in case.clinical_background.facts:
        assert f.truth not in blob and f.patient_says not in blob
    assert case.public_card.display_name not in blob
    schema = call["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"]) == {i.item_id for i in ev.get_rubric()}


# ---------- sanitising ----------

@pytest.mark.parametrize("bad", [1, 3, 5, -1, 6, 99, True, "2", 2.0, [2], {"t": 2}])
def test_invalid_turn_becomes_null(client, monkeypatch, bad):
    res = post(client, monkeypatch, Fake({"onset": bad, "smoking": 2}))
    assert res.status_code == 200
    assert turns(res)["onset"] is None and turns(res)["smoking"] == 2


def test_unknown_ignored_missing_null(client, monkeypatch):
    res = post(client, monkeypatch, Fake({"smoking": 0, "diagnosis": 2, "truth": 4, "unknown_x": 0}))
    t = turns(res)
    assert res.status_code == 200 and len(t) == 18
    assert "diagnosis" not in t and "unknown_x" not in t
    assert t["smoking"] == 0 and sum(v is not None for v in t.values()) == 1


def test_duplicate_item_in_model_text_yields_one_item():
    rubric = ev.get_rubric()
    raw, _ = eval_adapter.parse_response(_api_body('{"smoking": 0, "smoking": 2}'))
    lines = [ev.EvalLine(**l) for l in TRANSCRIPT]
    items = ev.build_items(raw, lines, rubric)
    assert [i["item_id"] for i in items].count("smoking") == 1
    assert next(i for i in items if i["item_id"] == "smoking")["turn"] == 2


def test_response_has_no_hidden_fields(client, monkeypatch):
    res = post(client, monkeypatch, Fake({i.item_id: 0 for i in ev.get_rubric()}))
    text = res.text.lower()
    for word in ("truth", "first_answer", "reveal_when", "patient_says", "hint", "diagnosis", "angina"):
        assert word not in text
    for f in load_case("case_01").clinical_background.facts:
        assert f.truth.lower() not in text
    assert all(set(i) == {"item_id", "section", "label", "critical", "turn"} for i in res.json()["items"])


# ---------- 502 ----------

@pytest.mark.parametrize("fake", [
    Fake(exc=eval_adapter.EvalFailed("output is not JSON")),
    Fake(exc=eval_adapter.EvalFailed("model timeout")),
    Fake({}, delay=5),  # beyond eval_timeout_seconds
])
def test_model_failures_502(client, monkeypatch, fake):
    s = Settings(openai_api_key="sk-test-not-real", eval_model="fake-eval-model", eval_timeout_seconds=0.2)
    res = post(client, monkeypatch, fake, settings=s)
    assert res.status_code == 502
    assert res.json()["error"]["code"] == "evaluation_failed"
    assert "smoke" not in res.text and "sk-test" not in res.text


@pytest.mark.parametrize("settings", [
    Settings(openai_api_key="sk-test-not-real", eval_model=""),
    Settings(openai_api_key="", eval_model="fake-eval-model"),
])
def test_not_configured_502_without_call(client, monkeypatch, settings):
    fake = Fake({})
    res = post(client, monkeypatch, fake, settings=settings)
    assert res.status_code == 502 and res.json()["error"]["code"] == "evaluation_failed"
    assert fake.calls == []


# ---------- 400 / 404 ----------

LONG = "x" * (ev.MAX_CHARS + 1)


@pytest.mark.parametrize("body", [
    {},
    {"patient_id": "case_01"},
    {"patient_id": "case_01", "transcript": []},
    {"patient_id": "case_01", "transcript": "hi"},
    {"patient_id": "case_01", "transcript": [{"role": "doctor", "text": "hi"}]},
    {"patient_id": "case_01", "transcript": [{"role": "user", "text": "   "}]},
    {"patient_id": "case_01", "transcript": [{"role": "user", "text": "…"}]},
    {"patient_id": "case_01", "transcript": [{"role": "user"}]},
    {"patient_id": "case_01", "transcript": [{"role": "user", "text": LONG}]},
    {"patient_id": "case_01", "transcript": [{"role": "user", "text": "hi"}] * (ev.MAX_LINES + 1)},
    {"patient_id": "case_01", "transcript": [{"role": "user", "text": "hi", "x": 1}]},
    {"patient_id": 1, "transcript": [{"role": "user", "text": "hi"}]},
    {"patient_id": "../cases/case_01", "transcript": [{"role": "user", "text": "hi"}]},
    {"patient_id": "CASE_01", "transcript": [{"role": "user", "text": "hi"}]},
    [1, 2],
])
def test_bad_request_400_not_422(client, monkeypatch, body):
    fake = Fake({})
    res = post(client, monkeypatch, fake, body=body)
    assert res.status_code == 400, res.text
    assert res.json()["error"]["code"] == "bad_request" and "detail" not in res.json()
    assert fake.calls == []


def test_non_json_body_400(client, monkeypatch):
    monkeypatch.setattr(main, "evaluate_call", Fake({}))
    res = client.post("/evaluate", content=b"not json", headers={"content-type": "application/json"})
    assert res.status_code == 400 and res.json()["error"]["code"] == "bad_request"


def test_limits_exactly_ok(client, monkeypatch):
    body = {"patient_id": "case_01", "transcript": [{"role": "user", "text": "y" * ev.MAX_CHARS}] * ev.MAX_LINES}
    assert post(client, monkeypatch, Fake({}), body=body).status_code == 200


def test_unknown_patient_404_with_error(client, monkeypatch):
    res = post(client, monkeypatch, Fake({}), body={"patient_id": "case_99", "transcript": TRANSCRIPT})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


def test_error_message_never_echoes_transcript(client, monkeypatch):
    secret = "zebra-marker-text"
    res = post(client, monkeypatch, Fake({}), body={"patient_id": "case_01",
                                                    "transcript": [{"role": "nurse", "text": secret}]})
    assert res.status_code == 400 and secret not in res.text


# ---------- CORS ----------

def test_cors_preflight_post():
    c = TestClient(main.app)
    h = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    ok = c.options("/evaluate", headers={"Origin": main.CORS_ORIGINS[0], **h})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == main.CORS_ORIGINS[0]
    assert "POST" in ok.headers["access-control-allow-methods"]
    bad = c.options("/evaluate", headers={"Origin": "http://evil.example", **h})
    assert "access-control-allow-origin" not in bad.headers


# ---------- adapter (MockTransport, no network) ----------

def _api_body(text, status="completed", part_type="output_text"):
    part = {"type": part_type, ("refusal" if part_type == "refusal" else "text"): text}
    return {"status": status, "output": [{"type": "reasoning", "summary": []},
                                         {"type": "message", "content": [part]}],
            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}}


def _run_adapter(handler, settings=SETTINGS):
    return asyncio.run(eval_adapter.call(settings, "inst", "content", {"type": "object"},
                                         transport=httpx.MockTransport(handler)))


def test_adapter_request_shape_and_parse():
    seen = {}

    def handler(req):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json=_api_body('{"smoking": 2}'))

    raw, usage = _run_adapter(handler)
    assert raw == {"smoking": 2} and usage == {"input_tokens": 100, "output_tokens": 20}
    assert seen["url"] == eval_adapter.RESPONSES_URL and seen["auth"] == "Bearer sk-test-not-real"
    b = seen["body"]
    assert b["model"] == "fake-eval-model" and b["store"] is False and b["input"] == "content"
    assert b["text"]["format"] == {"type": "json_schema", "name": eval_adapter.SCHEMA_NAME,
                                   "schema": {"type": "object"}, "strict": True}
    assert b["reasoning"] == {"effort": "low"} and "temperature" not in b


def test_adapter_effort_none_omits_reasoning():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=_api_body("{}"))

    _run_adapter(handler, Settings(openai_api_key="k", eval_model="m", eval_reasoning_effort=None))
    assert "reasoning" not in seen["body"]


@pytest.mark.parametrize("response", [
    httpx.Response(500, json={"error": {"message": "boom sk-secret"}}),
    httpx.Response(401, json={}),
    httpx.Response(200, content=b"<html>"),
    httpx.Response(200, json=_api_body("not json")),
    httpx.Response(200, json=_api_body("[1, 2]")),
    httpx.Response(200, json=_api_body("{}", status="incomplete")),
    httpx.Response(200, json=_api_body("I can't help", part_type="refusal")),
    httpx.Response(200, json={"status": "completed", "output": []}),
])
def test_adapter_failures(response):
    with pytest.raises(eval_adapter.EvalFailed) as e:
        _run_adapter(lambda req: response)
    assert "sk-secret" not in str(e.value) and "boom" not in str(e.value)


def test_adapter_timeout():
    def handler(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(eval_adapter.EvalFailed, match="timeout"):
        _run_adapter(handler)
