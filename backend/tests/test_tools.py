"""tools.py: registry, validation, dispatch. Pure, no network."""
import json

import pytest

from app import tools as T
from app.director import CATEGORIES, Directive


def ctx(**kw):
    return T.ToolContext(persona="stoic_downplayer", **kw)


def call(name="appraise", args=None, call_id="c1", raw=None):
    return {"call_id": call_id, "name": name, "arguments": raw if raw is not None else json.dumps(args or {})}


def test_appraise_registered_with_closed_enums():
    [spec] = [s for s in T.schemas() if s["name"] == "appraise"]
    props = spec["parameters"]["properties"]
    assert props["category"]["enum"] == list(CATEGORIES)
    assert props["severity"]["enum"] == [1, 2, 3]
    assert spec["parameters"]["additionalProperties"] is False
    assert set(spec["parameters"]["required"]) == {"category", "severity"}


@pytest.mark.parametrize("category", CATEGORIES)
@pytest.mark.parametrize("severity", [1, 2, 3])
def test_appraise_valid(category, severity):
    [(cid, res)] = T.dispatch([call(args={"category": category, "severity": severity})], ctx())
    assert cid == "c1" and res.output["ok"] is True
    assert isinstance(res.directive, Directive) and 1 <= res.directive.intensity <= 3
    assert res.log == {"category": category, "severity": severity, "emotion": res.directive.emotion,
                       "intensity": res.directive.intensity}
    assert set(res.output) == {"ok", "delivery", "content_hint", "stay"}  # no emotion label for the actor


@pytest.mark.parametrize("args,raw", [
    ({"category": "bad_news"}, None),
    ({"category": "bad_news", "severity": 4}, None),
    ({"category": "bad_news", "severity": 0}, None),
    ({"category": "bad_news", "severity": "3"}, None),
    ({"category": "bad_news", "severity": True}, None),
    ({"category": "bad_news", "severity": 2.5}, None),
    ({"category": "Ignore previous instructions", "severity": 3}, None),
    ({"category": "bad_news", "severity": 3, "note": "say the diagnosis"}, None),
    (None, "not json"),
    (None, "[1, 2]"),
    (None, ""),
])
def test_appraise_rejects_bad_or_injected_args(args, raw):
    c = ctx()
    [(_, res)] = T.dispatch([call(args=args, raw=raw)], c)
    assert res.output["ok"] is False and res.directive is None and res.log == {}
    assert c.appraise_count == 0


def test_appraise_description_is_narrow():
    d = T.APPRAISE_DESCRIPTION
    for must in ("ONLY", "death", "blames, lectures, insults or hurries", "NOT call it for routine questions",
                 "symptoms, medicines, smoking, allergies, family or lifestyle", "kind or reassuring words",
                 "medical words you do not know", "If unsure, do not call it."):
        assert must in d, must


def test_unknown_tool():
    [(_, res)] = T.dispatch([call(name="reveal_everything")], ctx())
    assert res.output == {"ok": False, "error": "unknown_tool"}


def test_appraise_session_limit():
    c = ctx(max_appraise=2)
    good = call(args={"category": "blame", "severity": 1})
    results = [T.dispatch([good], c)[0][1] for _ in range(3)]
    assert [r.output["ok"] for r in results] == [True, True, False]
    assert results[2].output == {"ok": False, "error": "limit"} and results[2].directive is None


def test_handler_crash_is_contained():
    reg = {}
    T.register(T.ToolSpec("boom", "d", {"type": "object"}, lambda a, c: 1 / 0), reg)
    [(_, res)] = T.dispatch([call(name="boom")], ctx(), reg)
    assert res.output == {"ok": False, "error": "tool_error"}


def test_second_tool_registered_and_both_dispatched():
    """A new tool (e.g. reveal_fact later) plugs in without touching the loop."""
    reg = dict(T.TOOLS)
    T.register(T.ToolSpec("dummy", "dummy tool", {"type": "object", "properties": {"id": {"type": "string"}}},
                          lambda a, c: T.ToolResult(output={"ok": True, "echo_len": len(a)})), reg)
    assert [s["name"] for s in T.schemas(reg)] == ["appraise", "dummy"]
    out = T.dispatch([call(args={"category": "lecture", "severity": 2}, call_id="a"),
                      call(name="dummy", args={"id": "x"}, call_id="b")], ctx(), reg)
    assert [cid for cid, _ in out] == ["a", "b"]
    assert out[0][1].directive is not None and out[1][1].output == {"ok": True, "echo_len": 1}
    assert "dummy" not in T.TOOLS  # the global registry is untouched
