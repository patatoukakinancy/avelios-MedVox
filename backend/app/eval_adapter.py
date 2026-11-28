"""OpenAI Responses API for POST /evaluate. All OpenAI request/response shapes for evaluation live ONLY here.

Checked against developers.openai.com (api/reference/resources/responses/methods/create,
docs/guides/structured-outputs, docs/guides/reasoning) on 2026-11-28:
- POST /v1/responses with model, instructions, input (string = one user message), max_output_tokens (counts
  reasoning tokens too), store, reasoning {"effort"}, text {"format": {"type": "json_schema", name, schema, strict}}.
- Output text: output[] item type "message" -> content[] part type "output_text" .text; refusal part type "refusal".
- status "completed" | "incomplete" (+ incomplete_details.reason); usage input_tokens / output_tokens.
No temperature: not documented as supported by every reasoning model; low reasoning effort + strict schema instead.
"""
import json
from typing import Any

import httpx

from .config import Settings
from .realtime_adapter import auth_headers

RESPONSES_URL = "https://api.openai.com/v1/responses"
SCHEMA_NAME = "rubric_coverage"


class EvalFailed(Exception):
    """Fixed, content-free reason (never a response body, transcript or key)."""


def build_request(model: str, instructions: str, content: str, schema: dict,
                  max_output_tokens: int, effort: str | None) -> dict:
    body: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": content,
        "max_output_tokens": max_output_tokens,
        "store": False,
        "text": {"format": {"type": "json_schema", "name": SCHEMA_NAME, "schema": schema, "strict": True}},
    }
    if effort:
        body["reasoning"] = {"effort": effort}
    return body


def parse_response(data: Any) -> tuple[dict, dict]:
    """-> (parsed JSON object, usage {input_tokens, output_tokens}). Raises EvalFailed."""
    if not isinstance(data, dict):
        raise EvalFailed("response is not an object")
    status = data.get("status")
    if status != "completed":
        reason = (data.get("incomplete_details") or {}).get("reason") if isinstance(data.get("incomplete_details"), dict) else None
        raise EvalFailed(f"response status {status!r}" + (f" ({reason})" if isinstance(reason, str) else ""))
    texts: list[str] = []
    for item in data.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "refusal":
                raise EvalFailed("model refused")
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if not texts:
        raise EvalFailed("no output text")
    try:
        parsed = json.loads("".join(texts))
    except json.JSONDecodeError:
        raise EvalFailed("output is not JSON") from None
    if not isinstance(parsed, dict):
        raise EvalFailed("output is not a JSON object")
    raw_usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    usage = {k: raw_usage.get(k) for k in ("input_tokens", "output_tokens") if isinstance(raw_usage.get(k), int)}
    return parsed, usage


async def call(settings: Settings, instructions: str, content: str, schema: dict,
               transport: httpx.AsyncBaseTransport | None = None) -> tuple[dict, dict]:
    """One request, no retries. Every failure -> EvalFailed with a fixed reason."""
    body = build_request(settings.eval_model, instructions, content, schema,
                         settings.eval_max_output_tokens, settings.eval_reasoning_effort)
    try:
        async with httpx.AsyncClient(timeout=settings.eval_timeout_seconds, transport=transport) as client:
            res = await client.post(RESPONSES_URL, json=body, headers=auth_headers(settings.openai_api_key))
    except httpx.TimeoutException:
        raise EvalFailed("model timeout") from None
    except httpx.HTTPError as exc:
        raise EvalFailed(f"transport error {type(exc).__name__}") from None
    if res.status_code != 200:
        raise EvalFailed(f"model http {res.status_code}")
    try:
        data = res.json()
    except ValueError:
        raise EvalFailed("response is not JSON") from None
    return parse_response(data)
