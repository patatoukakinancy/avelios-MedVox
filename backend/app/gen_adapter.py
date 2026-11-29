"""OpenAI Responses API for POST /generate-case. All request shapes for case generation live ONLY here.

Same endpoint and response parsing as eval_adapter.py (verified there against developers.openai.com on 2026-11-28);
the only difference is `text.format = {"type": "json_object"}` (plain JSON mode: the strict json_schema mode cannot
express this schema's optional fields). Nothing is trusted from the output: app/case_generator.py validates it with
the PatientCase model and the lint rules. NOT yet run against the live API.
"""
from typing import Any

import httpx

from .config import Settings
from .eval_adapter import RESPONSES_URL, EvalFailed, parse_response
from .realtime_adapter import auth_headers


class GenerationFailed(Exception):
    """Fixed, content-free reason (never a response body, prompt or key)."""


def build_request(model: str, instructions: str, content: str, max_output_tokens: int, effort: str | None) -> dict:
    body: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": content,  # must mention JSON for json_object mode; the instructions do
        "max_output_tokens": max_output_tokens,
        "store": False,
        "text": {"format": {"type": "json_object"}},
    }
    if effort:
        body["reasoning"] = {"effort": effort}
    return body


async def call(settings: Settings, instructions: str, content: str,
               transport: httpx.AsyncBaseTransport | None = None) -> tuple[dict, dict]:
    """One request, no retries (case_generator retries). -> (parsed JSON object, usage)."""
    body = build_request(settings.generate_model, instructions, content,
                         settings.generate_max_output_tokens, settings.generate_reasoning_effort)
    try:
        async with httpx.AsyncClient(timeout=settings.generate_timeout_seconds, transport=transport) as client:
            res = await client.post(RESPONSES_URL, json=body, headers=auth_headers(settings.openai_api_key))
    except httpx.TimeoutException:
        raise GenerationFailed("model timeout") from None
    except httpx.HTTPError as exc:
        raise GenerationFailed(f"transport error {type(exc).__name__}") from None
    if res.status_code != 200:
        raise GenerationFailed(f"model http {res.status_code}")
    try:
        data = res.json()
    except ValueError:
        raise GenerationFailed("response is not JSON") from None
    try:
        return parse_response(data)
    except EvalFailed as exc:
        raise GenerationFailed(str(exc)) from None
