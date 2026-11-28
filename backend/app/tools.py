"""Actor tools: registry, argument validation, dispatch. Pure (no upstream event names, no I/O).

The actor (Realtime model) only ever sends enum values here; every output sent back is server-authored.
Add a tool by calling register(ToolSpec(...)); the relay loop in session.py does not change.
"""
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

from .director import CATEGORIES, Directive, direct


MAX_REVEALS_PER_RESPONSE = 3


@dataclass
class ToolContext:
    """Per-session state the handlers may read/update."""
    persona: str
    max_appraise: int = 10
    appraise_count: int = 0
    director: Callable[[str, str, int], Directive] = direct
    # reveal_fact: locked fact id -> patient_says (never sent to the client), ids revealed so far
    locked: dict[str, str] = field(default_factory=dict)
    revealed: set[str] = field(default_factory=set)
    max_reveals: int = 20
    reveal_calls_this_response: int = 0  # reset by dispatch() for each response.done
    # Latest student input is not English (tools.looks_non_english): reveal_fact fails closed for that turn.
    input_not_english: bool = False
    # Server-side second key: locked fact id -> regexes the student's last line must match.
    # None = gate off (pure unit tests); a session always sets it from the case.
    patterns: dict[str, list[re.Pattern]] | None = None
    last_student_text: str | None = None  # None in voice until the transcript arrives
    first_answers: dict[str, str] = field(default_factory=dict)  # locked fact id -> first_answer (if any)
    offered: set[str] | None = None  # tool names offered this session; None = every registered tool


@dataclass
class ToolResult:
    output: dict                       # sent back to the actor as function_call_output
    directive: Directive | None = None  # delivery for the follow-up reply
    log: dict = field(default_factory=dict)  # enum values only, never actor text
    debug: dict | None = None  # reveal_fact: {fact_id, ok, repeat} for the log line / debug event (ids only)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict | None
    handler: Callable[[dict, ToolContext], ToolResult]
    # Per-session schema (e.g. an enum built from the case); returning None means "not offered this session".
    build: Callable[[ToolContext], dict | None] | None = None

    def parameters_for(self, ctx: ToolContext | None) -> dict | None:
        if self.build is None:
            return self.parameters
        return self.build(ctx) if ctx is not None else None


TOOLS: dict[str, ToolSpec] = {}


def register(spec: ToolSpec, registry: dict[str, ToolSpec] | None = None) -> None:
    (TOOLS if registry is None else registry)[spec.name] = spec


def schemas(registry: dict[str, ToolSpec] | None = None, ctx: ToolContext | None = None,
            names: "set[str] | None" = None) -> list[dict]:
    """Tool schemas for one session: only `names` (if given), only tools whose schema exists for `ctx`."""
    reg = TOOLS if registry is None else registry
    out = []
    for s in reg.values():
        if names is not None and s.name not in names:
            continue
        params = s.parameters_for(ctx)
        if params is not None:
            out.append({"name": s.name, "description": s.description, "parameters": params})
    return out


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
    ctx.reveal_calls_this_response = 0
    out: list[tuple[str, ToolResult]] = []
    for call in calls:
        name = call.get("name") or ""
        spec = reg.get(name)
        if spec is None or (ctx.offered is not None and name not in ctx.offered):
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

# Live runs: the actor said "Let me think about that for a moment." and then called the tool.
SILENT_CALL = ('Call it immediately and silently: say nothing before the call, never "let me think" or '
               '"one moment"; your answer comes after the tool result.')

APPRAISE_DESCRIPTION = (
    "Call this BEFORE answering ONLY when the student states or implies something about your death, a serious "
    "or terminal illness, or a diagnosis or prognosis that frightens you, or when the student blames, lectures, "
    "insults or hurries you. Do NOT call it for routine questions about symptoms, medicines, smoking, "
    "allergies, family or lifestyle. Do NOT call it for questions about mood, sleep, sex or other private "
    "matters. Do NOT call it for kind or reassuring words. Do NOT call it for medical "
    "words you do not know. If unsure, do not call it. " + SILENT_CALL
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


# ---------- reveal_fact (selective disclosure by tool gating) ----------

REVEAL_DESCRIPTION = (
    "Call this BEFORE answering when the student's question clearly matches the reveal_when of one of your "
    "LOCKED facts, or, for a locked fact without reveal_when, when the student asks directly and in plain "
    "everyday words about exactly that thing, or when an emotional cue lists that fact id. Pass that fact's id. "
    "Do NOT call it for a broad question about a whole topic (for example \"any regular medicines?\" or "
    "\"do you smoke?\"), for open questions like \"tell me more\", for greetings, or when the student uses a "
    "medical word you do not know: then ask what it means instead. Never call it on a guess: not when the "
    "student's words are unclear, garbled, not in English, rude or unrelated to that fact. Private topics named in a reveal_when "
    "(sexual health, mood, sleep) still need the call. If you do not call it, you only know the "
    "first_answer. " + SILENT_CALL
)
REVEAL_NOTE = ("This is now what you know and it replaces first_answer: say it now, in your own words, "
               "in character, in at most two short sentences.")
NO_MATCH_NOTE = ("The student has not asked for this exact detail yet. Say only this, in your own words, in "
                 "character. If they ask for the exact detail later, call reveal_fact again then.")
NO_FIRST_ANSWER = "Sorry, what do you mean?"
NOT_ENGLISH_NOTE = ("The student did not speak English and you understand only English. Do not answer the question "
                    "and do not give first_answer. Say only: Sorry, I didn't catch that. Could you say it again "
                    "in English?")


def reveal_parameters(ctx: ToolContext) -> dict | None:
    """Closed enum of this case's locked fact ids; no locked facts -> tool not offered."""
    if not ctx.locked:
        return None
    return {
        "type": "object",
        "properties": {"id": {"type": "string", "enum": list(ctx.locked)}},
        "required": ["id"],
        "additionalProperties": False,
    }


def _reveal_fail(fact_id: str, reason: str) -> ToolResult:
    # Fail closed: the actor gets no content and answers with first_answer (or "Sorry, what do you mean?").
    return ToolResult(output={"ok": False}, debug={"fact_id": fact_id, "ok": False, "repeat": False, "reason": reason})


def _not_asked(ctx: ToolContext, fact_id: str, reason: str) -> ToolResult:
    """Valid id, but the student's words do not ask for it: fail closed with the server-authored vague answer,
    so the actor neither improvises nor mistakes the failure for not understanding the student."""
    failed = _reveal_fail(fact_id, reason)
    failed.output.update(say=ctx.first_answers.get(fact_id) or NO_FIRST_ANSWER, note=NO_MATCH_NOTE)
    return failed


def is_not_latin(text: str) -> bool:
    """True when most letters are not Latin script (Greek, Cyrillic, CJK...). No letters at all -> False."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    latin = sum(1 for c in letters if unicodedata.name(c, "").startswith("LATIN"))
    return latin * 2 < len(letters)


def normalize_student(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").replace("‘", "'").split())


def student_asked(patterns: list[re.Pattern], text: str) -> bool:
    """True if any reveal pattern matches the student's (normalised) line. No patterns -> False."""
    n = normalize_student(text)
    return any(p.search(n) for p in patterns)


# Function words of German, French, Spanish and Italian that are NOT also everyday English words
# (left out on purpose: die, was, an, so, in, will, also, man, hat, bad, kind, arm, still, per, non, ha, me, de, la).
FOREIGN_STOPWORDS = frozenset("""
und ich nicht haben habe hast sie wir ihr der das ist sind ein eine einen einem mit auf fuer für bitte wie
warum wann seit auch schmerzen schmerz brust oder aber sehr mein meine ja nein
je vous avez est les des une pas mais pour avec dans qui que nous mal poitrine êtes suis oui
el los las usted tiene tengo dolor pero por para como está estoy muy sí con del hay pecho qué
sono il della che gli lei molto dove quando perché anche questo dolore petto sei
""".split())
FOREIGN_MIN_DISTINCT = 2
FOREIGN_MIN_SHARE = 0.25


def looks_non_english(text: str) -> bool:
    """Non-Latin script, or a line made of German/French/Spanish/Italian function words: at least
    FOREIGN_MIN_DISTINCT distinct ones that are at least FOREIGN_MIN_SHARE of all words. Cheap, no model call."""
    if is_not_latin(text):
        return True
    words = re.findall(r"[^\W\d_]+", text.lower())
    hits = [w for w in words if w in FOREIGN_STOPWORDS]
    return len(set(hits)) >= FOREIGN_MIN_DISTINCT and len(hits) >= FOREIGN_MIN_SHARE * len(words)


def reveal_fact(args: dict, ctx: ToolContext) -> ToolResult:
    ctx.reveal_calls_this_response += 1
    fact_id = args.get("id")
    valid = set(args) == {"id"} and isinstance(fact_id, str) and fact_id in ctx.locked
    shown_id = fact_id if valid else ""  # never log or forward a free-text id
    if not valid:
        return _reveal_fail(shown_id, "bad_id")
    if ctx.input_not_english:
        # The patient understands only English: a non-English question can never unlock a fact.
        failed = _reveal_fail(shown_id, "not_english")
        failed.output["note"] = NOT_ENGLISH_NOTE
        return failed
    if ctx.reveal_calls_this_response > MAX_REVEALS_PER_RESPONSE:
        return _reveal_fail(shown_id, "per_response_limit")
    repeat = fact_id in ctx.revealed
    # The actor proposes, the server confirms: a first reveal needs the student's own words to match.
    # A repeat is already in the conversation, so it needs no match.
    if not repeat and ctx.patterns is not None:
        if ctx.last_student_text is None:
            return _not_asked(ctx, fact_id, "no_transcript")
        if not student_asked(ctx.patterns.get(fact_id) or [], ctx.last_student_text):
            return _not_asked(ctx, fact_id, "no_match")
    if not repeat and len(ctx.revealed) >= ctx.max_reveals:
        return _reveal_fail(shown_id, "limit")
    ctx.revealed.add(fact_id)
    return ToolResult(output={"ok": True, "say": ctx.locked[fact_id], "note": REVEAL_NOTE},
                      debug={"fact_id": fact_id, "ok": True, "repeat": repeat})


register(ToolSpec("reveal_fact", REVEAL_DESCRIPTION, None, reveal_fact, build=reveal_parameters))
