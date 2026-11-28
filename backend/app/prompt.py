"""Build the patient system prompt from schema/patient_system_prompt.md.

Deterministic: same case in -> byte-identical prompt out (prompt-cache friendly).
Never includes fact `truth`.
"""
import json
import logging
from pathlib import Path

from .cases import REPO_ROOT
from .models import PatientCase
from .personas import persona_line

log = logging.getLogger(__name__)

TEMPLATE_PATH = REPO_ROOT / "schema" / "patient_system_prompt.md"
REACTIONS_PATH = Path(__file__).resolve().parent / "reactions_block.md"
REACTIONS_PLACEHOLDER = "{reactions}"
_warned_no_reactions = False
FACT_KEYS = ("id", "category", "patient_says", "disclosure", "first_answer", "reveal_when")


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


def render_reactions(patient_id: str) -> str:
    """REACTIONS block + newline + the patient's persona line (none for the generic persona)."""
    line = persona_line(patient_id)
    block = load_reactions()
    return f"{block}\n{line}" if line else block


def render_reply_instructions(base: str, delivery: str, content_hint: str = "") -> str:
    """Per-response instructions for a directed reply. response.create instructions REPLACE the session ones,
    so this is always the full rendered prompt + a delivery block (spike-validated wording)."""
    hint = f" {content_hint}" if content_hint else ""
    return (f"{base}\n\nDELIVERY FOR THIS REPLY ONLY: {delivery}.{hint} {REPLY_RULES}")


REPLY_RULES = ("Never name your feeling and never describe what your voice or body is doing; just speak. "
               "At most two short sentences, under 20 words in total. Stay the patient.")


def render_prompt(case: PatientCase, template: str | None = None) -> str:
    template = load_template() if template is None else template
    card = case.public_card
    bg = case.clinical_background
    behavior = case.osce_behavior.model_dump(exclude={"voice"})
    facts = [
        {k: v for k, v in f.model_dump().items() if k in FACT_KEYS and v is not None}
        for f in bg.facts
    ]
    replacements = [
        ("{display_name}", card.display_name),
        ("{age}", str(card.age)),
        ("{sex}", card.sex),
        ("{setting}", card.setting),
        ("{occupation}", bg.occupation),
        ("{social_context}", bg.social_context),
        ("{tone_instructions}", case.osce_behavior.voice.tone_instructions),
        ("{osce_behavior}", _compact(behavior)),
        ("{facts}", _compact(facts)),
    ]
    if REACTIONS_PLACEHOLDER in template:
        replacements.append((REACTIONS_PLACEHOLDER, render_reactions(case.patient_id)))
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
