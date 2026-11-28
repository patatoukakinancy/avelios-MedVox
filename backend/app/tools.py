"""Actor tools: registry, argument validation, dispatch. Pure (no upstream event names, no I/O).

The actor (Realtime model) only ever sends enum values here; every output sent back is server-authored.
Add a tool by calling register(ToolSpec(...)); the relay loop in session.py does not change.
"""
import json
from dataclasses import dataclass, field
from typing import Callable

from .director import CATEGORIES, Directive, direct


@dataclass
class ToolContext:
    """Per-session state the handlers may read/update."""
    persona: str
    max_appraise: int = 10
    appraise_count: int = 0
    director: Callable[[str, str, int], Directive] = direct


@dataclass
class ToolResult:
    output: dict                       # sent back to the actor as function_call_output
    directive: Directive | None = None  # delivery for the follow-up reply
    log: dict = field(default_factory=dict)  # enum values only, never actor text


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict, ToolContext], ToolResult]


TOOLS: dict[str, ToolSpec] = {}


def register(spec: ToolSpec, registry: dict[str, ToolSpec] | None = None) -> None:
    (TOOLS if registry is None else registry)[spec.name] = spec


def schemas(registry: dict[str, ToolSpec] | None = None) -> list[dict]:
    reg = TOOLS if registry is None else registry
    return [{"name": s.name, "description": s.description, "parameters": s.parameters} for s in reg.values()]


def fail(error: str) -> ToolResult:
    return ToolResult(output={"ok": False, "error": error})


def parse_args(raw: str) -> dict | None:
    try:
        args = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return args if isinstance(args, dict) else None


def dispatch(calls: list[dict], ctx: ToolContext, registry: dict[str, ToolSpec] | None = None) -> list[tuple[str, ToolResult]]:
    """[(call_id, result)] for every call, in order. Never raises on bad actor input."""
    reg = TOOLS if registry is None else registry
    out: list[tuple[str, ToolResult]] = []
    for call in calls:
        spec = reg.get(call.get("name") or "")
        if spec is None:
            out.append((call.get("call_id") or "", fail("unknown_tool")))
            continue
        args = parse_args(call.get("arguments") or "")
        if args is None:
            out.append((call.get("call_id") or "", fail("bad_arguments")))
            continue
        try:
            result = spec.handler(args, ctx)
        except Exception:  # a handler bug must not kill the session
            result = fail("tool_error")
        out.append((call.get("call_id") or "", result))
    return out


# ---------- appraise ----------

APPRAISE_DESCRIPTION = (
    "Call this BEFORE answering ONLY when the student states or implies something about your death, a serious "
    "or terminal illness, or a diagnosis or prognosis that frightens you, or when the student blames, lectures, "
    "insults or hurries you. Do NOT call it for routine questions about symptoms, medicines, smoking, "
    "allergies, family or lifestyle. Do NOT call it for kind or reassuring words. Do NOT call it for medical "
    "words you do not know. If unsure, do not call it."
)
APPRAISE_PARAMETERS = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "severity": {"type": "integer", "enum": [1, 2, 3]},
    },
    "required": ["category", "severity"],
    "additionalProperties": False,
}


def appraise(args: dict, ctx: ToolContext) -> ToolResult:
    if set(args) != {"category", "severity"}:
        return fail("bad_arguments")
    category, severity = args["category"], args["severity"]
    if not isinstance(category, str) or category not in CATEGORIES or type(severity) is not int or severity not in (1, 2, 3):
        return fail("bad_arguments")
    if ctx.appraise_count >= ctx.max_appraise:
        return fail("limit")
    ctx.appraise_count += 1
    d = ctx.director(ctx.persona, category, severity)
    return ToolResult(
        output=d.actor_output(),  # speech style only; the emotion label never reaches the actor
        directive=d,
        log={"category": category, "severity": severity, "emotion": d.emotion, "intensity": d.intensity},
    )


register(ToolSpec("appraise", APPRAISE_DESCRIPTION, APPRAISE_PARAMETERS, appraise))
