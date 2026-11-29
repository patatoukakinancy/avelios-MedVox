"""Build the patient system prompt from schema/patient_system_prompt.md.

Deterministic: same case in -> byte-identical prompt out (prompt-cache friendly).
Never includes fact `truth`.
"""
import json
import logging
import re
from pathlib import Path

from .cases import REPO_ROOT
from .models import PatientCase
from .personas import PERSONA_LINES, VOICE_ONLY, case_persona, persona_line, persona_voice_range

log = logging.getLogger(__name__)

TEMPLATE_PATH = REPO_ROOT / "schema" / "patient_system_prompt.md"
REACTIONS_PATH = Path(__file__).resolve().parent / "reactions_block.md"
REACTIONS_PLACEHOLDER = "{reactions}"
_warned_no_reactions = False
FACT_KEYS = ("id", "category", "patient_says", "disclosure", "first_answer", "reveal_when")


# osce_behavior fields that never go into the patient prompt (grading / lint / persona selection).
BACKEND_ONLY_BEHAVIOR = ("persona", "avoid_terms", "rubric_extra")


def _compact(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def load_template(path: Path = TEMPLATE_PATH) -> str:
    """Text of the first fenced block under '## Template'."""
    lines = path.read_text(encoding="utf-8").splitlines()
    try:
        start = lines.index("## Template")
    except ValueError:
        raise ValueError("'## Template' heading not found") from None
    block: list[str] = []
    inside = False
    for line in lines[start + 1 :]:
        if not inside:
            if line.startswith("```"):
                inside = True
            continue
        if line.startswith("```"):
            return "\n".join(block)
        block.append(line)
    raise ValueError("fenced template block not found or not closed")


def load_reactions(path: Path = REACTIONS_PATH) -> str:
    return path.read_text(encoding="utf-8").strip()


def render_reactions(patient_id: str, persona: str | None = None) -> str:
    """REACTIONS block + newline + the patient's persona line (none for the generic persona).
    persona (a case's own osce_behavior.persona, already resolved) wins over the id-based built-in table."""
    line = PERSONA_LINES[persona] if persona in PERSONA_LINES else persona_line(patient_id)
    block = load_reactions()
    return f"{block}\n{line}" if line else block


def render_reply_instructions(base: str, delivery: str, content_hint: str = "", vocal: str = "") -> str:
    """Per-response instructions for a directed reply. response.create instructions REPLACE the session ones,
    so this is always the full rendered prompt + a delivery block (spike-validated wording).
    vocal (voice-only channel) goes before REPLY_RULES; vocal="" gives the pre-vocal output byte for byte."""
    hint = f" {content_hint}" if content_hint else ""
    voice = f" {VOICE_ONLY}{vocal}." if vocal else ""
    return (f"{base}\n\nDELIVERY FOR THIS REPLY ONLY: {delivery}.{hint}{voice} {REPLY_RULES}")


REPLY_RULES = ("Never name your feeling and never describe what your voice or body is doing; just speak. "
               "Never say stage words like 'pause' or 'long pause': just leave the silence. "
               "At most two short sentences, under 20 words in total. Stay the patient.")


LOCKED_KEYS = ("id", "first_answer", "reveal_when")
LOCKED_RULES = (
    "For a locked fact you know only its first_answer. first_answer is your complete answer to any general "
    "question about that topic (for example 'do you smoke?', 'any medicines?', 'any pain?'). Call reveal_fact "
    "with its id only when the student asks for the exact detail named in its reveal_when (or, for a fact "
    "without reveal_when, asks plainly about exactly that thing), then say what it returns. Call it immediately "
    "and silently: say nothing before the call, never \"let me think\". If you do not call it, or it returns ok "
    "false, give "
    "its first_answer and nothing more. For a locked fact without first_answer, if you do not call reveal_fact "
    "or the call fails, say only: Sorry, what do you mean? Never invent or deny a symptom, and never work out "
    "a locked fact from its id."
)


def is_locked(fact) -> bool:
    """Facts only reveal_fact can disclose: specific_follow_up facts and pertinent negatives."""
    return fact.disclosure == "specific_follow_up" or fact.category == "pertinent_negative"


def locked_facts(case: PatientCase) -> dict[str, str]:
    """Locked fact id -> patient_says (backend-only; given to the actor only through reveal_fact)."""
    return {f.id: f.patient_says for f in case.clinical_background.facts if is_locked(f)}


def locked_first_answers(case: PatientCase) -> dict[str, str]:
    """Locked fact id -> first_answer, for locked facts that have one (server-authored reply when not asked)."""
    return {f.id: f.first_answer for f in case.clinical_background.facts if is_locked(f) and f.first_answer}


def reveal_patterns(case: PatientCase) -> dict[str, list[re.Pattern]]:
    """Locked fact id -> compiled reveal_patterns (backend-only). A locked fact without patterns maps to []
    and can then never be unlocked (fail closed; tests require every locked fact to have patterns)."""
    return {f.id: [re.compile(p, re.IGNORECASE) for p in (f.reveal_patterns or [])]
            for f in case.clinical_background.facts if is_locked(f)}


def render_prompt(case: PatientCase, template: str | None = None, locked: bool = False) -> str:
    """locked=False: byte-identical to the pre-reveal prompt (all facts). locked=True: locked facts appear
    only as id/first_answer/reveal_when in a LOCKED FACTS block after the other facts."""
    template = load_template() if template is None else template
    card = case.public_card
    bg = case.clinical_background
    behavior = case.osce_behavior.model_dump(exclude={"voice", *BACKEND_ONLY_BEHAVIOR})
    shown = [f for f in bg.facts if not (locked and is_locked(f))]
    facts = [
        {k: v for k, v in f.model_dump().items() if k in FACT_KEYS and v is not None}
        for f in shown
    ]
    facts_value = _compact(facts)
    if locked:
        hidden = [{k: v for k, v in f.model_dump().items() if k in LOCKED_KEYS and v is not None}
                  for f in bg.facts if is_locked(f)]
        if hidden:
            facts_value += (f"\nLOCKED FACTS (you do not know these details yet): {_compact(hidden)}. "
                            f"{LOCKED_RULES}")
    tone = case.osce_behavior.voice.tone_instructions
    voice_range = persona_voice_range(case_persona(case))
    if voice_range:
        tone = f"{tone} {voice_range}"
    replacements = [
        ("{display_name}", card.display_name),
        ("{age}", str(card.age)),
        ("{sex}", card.sex),
        ("{setting}", card.setting),
        ("{occupation}", bg.occupation),
        ("{social_context}", bg.social_context),
        ("{tone_instructions}", tone),
        ("{osce_behavior}", _compact(behavior)),
        ("{facts}", facts_value),
    ]
    if REACTIONS_PLACEHOLDER in template:
        replacements.append((REACTIONS_PLACEHOLDER, render_reactions(case.patient_id, case_persona(case))))
    else:
        global _warned_no_reactions
        if not _warned_no_reactions:
            _warned_no_reactions = True
            log.warning("prompt template has no %s placeholder; rendering without the REACTIONS block",
                        REACTIONS_PLACEHOLDER)
    out = template
    for placeholder, value in replacements:
        out = out.replace(placeholder, value)
    return out
