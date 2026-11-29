"""Draft a new patient case from a teacher's description. Provider-agnostic: the model call is injected.

Pipeline: model -> JSON -> PatientCase (pydantic) -> lint rules (app/case_lint.py). One retry that feeds the problems
back. The server sets schema_version and patient_id; nothing is written here (cases.save_case does that, after
the teacher has reviewed and edited the draft). Medical correctness is the teacher's responsibility.
"""
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .case_lint import VOICES, clean_avoid_terms, lint_case
from .cases import CASES_DIR, next_patient_id
from .config import Settings
from .models import PatientCase

log = logging.getLogger("medvox.generate")

# async (settings, instructions, content) -> (parsed JSON object, usage)
GenerateCall = Callable[[Settings, str, str], Awaitable[tuple[dict, dict]]]


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vignette: str = Field(min_length=20, max_length=4000)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    sex: Optional[Literal["female", "male"]] = None
    persona: Optional[Literal["stoic_downplayer", "anxious_talker", "generic"]] = None
    difficulty: Optional[Literal["easy", "medium", "hard"]] = None


@dataclass
class Draft:
    case: dict
    problems: list[str]  # lint problems left after the retry; the teacher must fix them before saving
    usage: dict = field(default_factory=dict)


class DraftInvalid(Exception):
    """The model never produced a schema-valid case."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


RULES = f"""You write one standardized-patient case for medical students practising history-taking, as a single JSON object.
Output ONLY the JSON object (this is JSON mode). Same keys and shapes as the example below; do not add keys.
Omit schema_version and patient_id (the server sets them).

The teacher's description decides the disease, age, sex, setting and story; the example is only a format guide, so do not
copy its disease, wording or names. Invent no extra clinical facts beyond what the description needs, and keep every fact
medically plausible and consistent with the others (medicines match the history, ages and dates add up).

Rules for the data:
- public_card: display_name, age, sex (female|male), setting, presenting_complaint (the patient's own plain words, no
  diagnosis), difficulty (easy|medium|hard), estimated_minutes (>= 1).
- clinical_background.facts: 12 to 20 facts covering presenting complaint, associated symptoms, 2-4 pertinent negatives,
  past medical history, medications (exact names and doses), allergies, family history and social history.
  Each fact: id (lowercase letters, digits, underscore, unique), category (one of presenting_complaint,
  associated_symptom, pertinent_negative, past_medical_history, medication, allergy, family_history, social_history),
  truth (clinical wording, may use medical terms), patient_says (what the patient actually says), disclosure
  (spontaneous | open_question | direct_question | specific_follow_up).
- patient_says and first_answer: everyday lay English, at most 2 sentences and 25 words, NO medical or diagnostic words.
  The patient does not know or say the diagnosis unless a doctor already told them.
- Locked facts are every specific_follow_up fact and every pertinent_negative fact. A specific_follow_up fact also needs
  first_answer (a vague, true, short answer to a broad question that does not give the fact away) and reveal_when (one
  sentence: what the student must ask). Every locked fact needs reveal_patterns: 3 to 6 case-insensitive Python regexes
  that match how a student would really ask for it (for example "smok", "cigarett|tobacco", "how many .* a day"). reveal_when is only
  allowed on specific_follow_up facts.
- Use specific_follow_up for the facts a student should have to ask for specifically (smoking quantity, drinking,
  forgotten tablets, family history, red-flag symptoms); spontaneous only for the one or two things the patient volunteers.
- osce_behavior: personality, speaking_style, emotional_state, voice {{voice_id (one of {", ".join(VOICES)}), tone_instructions}},
  opening_line (what the patient says first, vague, at most 2 sentences), ideas_concerns_expectations {{ideas, concerns,
  expectations}}, emotional_cues (list of {{trigger, reaction, reveals_fact_ids}}; reveals_fact_ids must be ids of locked
  facts), question_for_doctor, reaction_to_plan, unknown_question_response, persona (stoic_downplayer | anxious_talker |
  generic: stoic_downplayer minimises and gives short answers, anxious_talker worries and talks a lot),
  and the two backend-only fields below.
- avoid_terms: 8 to 20 medical words or phrases this patient must NEVER say about their own symptoms: the diagnosis, its
  medical synonyms, and clinical names for the symptoms (for example for asthma: asthma, bronchospasm, wheeze, dyspnoea).
  Lowercase. None of them may appear in opening_line, or in patient_says / first_answer of symptom facts.
- rubric_extra: 3 to 8 checklist items that a good student should ask for THIS disease, beyond the general history items.
  Mostly the characteristic symptoms of this disease (one item per symptom, e.g. feeling the cold, constipation, weight
  change for an underactive thyroid) and its red flags or risks; do not repeat the general history items
  (onset, character, medicines, allergies, family history, smoking, alcohol and worries are already covered).
  Each: id (lowercase snake_case, unique, not one of onset, character, radiation, triggers, relief, duration,
  associated_symptoms), section (one of presenting_complaint, associated_symptom, pertinent_negative, past_medical_history,
  medication, allergy, family_history, social_history, ideas_concerns_expectations), label (starts with "Asked", about the
  QUESTION only, e.g. "Asked whether it is worse at night"), critical (true only for red-flag or must-ask items, at most
  3), hint (one sentence telling a grader what counts as asking it). Labels and hints describe the question and NEVER state
  this patient's answer or any fact.
- Both avoid_terms and rubric_extra are REQUIRED keys of osce_behavior: output them in every case.
- avoid_terms must hold only words an ordinary patient would not say. Do NOT list everyday words (tired, cold, cough,
  constipated, weight, pain, breathless): the patient is allowed to say those.
- Two patients with the same disease must feel different: give this one a distinct personality and way of speaking.
"""


def _example() -> str:
    path = CASES_DIR / "case_01.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    # case_01 predates the two backend-only keys; show them in the example so the model includes them.
    data["osce_behavior"]["avoid_terms"] = ["angina", "ischaemia", "coronary artery disease", "myocardial infarction", "cardiac"]
    data["osce_behavior"]["rubric_extra"] = [
        {"id": "exertion_link", "section": "presenting_complaint", "critical": True,
         "label": "Asked whether it comes on with exertion",
         "hint": "Any question about whether walking, stairs or effort brings it on."},
        {"id": "cardiac_risk_drugs", "section": "medication", "critical": False,
         "label": "Asked about blood pressure or cholesterol tablets",
         "hint": "Asks about medicines for blood pressure, cholesterol or the heart."},
    ]
    data.pop("patient_id", None)
    data.pop("schema_version", None)
    return json.dumps(data, ensure_ascii=False)


def build_instructions() -> str:
    example = _example()
    return RULES + (f"\nExample of the format (a different disease; format guide only):\n{example}\n" if example else "")


def build_content(req: GenerateRequest) -> str:
    lines = ["Teacher's description of the patient:", req.vignette.strip()]
    wanted = []
    if req.age is not None:
        wanted.append(f"age {req.age}")
    if req.sex:
        wanted.append(f"sex {req.sex}")
    if req.difficulty:
        wanted.append(f"difficulty {req.difficulty}")
    if req.persona:
        wanted.append(f"persona {req.persona}")
    if wanted:
        lines.append("Required: " + ", ".join(wanted) + ".")
    lines.append("Return the case as one JSON object.")
    return "\n".join(lines)


def _plain(msg: str) -> str:
    """Pydantic's wording in plain words, for the teacher's screen."""
    if "at least 1 character" in msg or "at least 1 item" in msg:
        return "must not be empty"
    if msg == "Field required":
        return "is required"
    if msg.startswith("Input should be "):
        return "must be " + msg[len("Input should be "):]
    if msg.startswith("Value error, "):
        return msg[len("Value error, "):]
    return msg


def _describe(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors()[:15]:
        where = ".".join(str(p) for p in e["loc"]) or "case"
        out.append(f"{where}: {_plain(e['msg'])}")
    return out


def check(raw: dict, patient_id: str, require_extras: bool = True) -> tuple[PatientCase | None, list[str]]:
    """Validate a model output. -> (case or None, problems). problems may be non-empty with a valid case (lint).
    require_extras: demand avoid_terms and rubric_extra (a generated draft must have them; a saved case need not)."""
    candidate = {k: v for k, v in raw.items() if k not in ("patient_id", "schema_version")}
    behavior = candidate.get("osce_behavior")
    if isinstance(behavior, dict) and isinstance(behavior.get("avoid_terms"), list):
        behavior = {**behavior, "avoid_terms": clean_avoid_terms(behavior["avoid_terms"]) or None}
        candidate = {**candidate, "osce_behavior": {k: v for k, v in behavior.items() if v is not None}}
    try:
        case = PatientCase.model_validate({**candidate, "schema_version": "1.0", "patient_id": patient_id})
    except ValidationError as exc:
        return None, _describe(exc)
    return case, lint_case(case, require_extras=require_extras)


async def generate(req: GenerateRequest, settings: Settings, call: GenerateCall,
                   cases_dir: Path = CASES_DIR) -> Draft:
    """Raises DraftInvalid when no schema-valid case came out after one retry. A failure of `call` propagates, unless
    it is the retry that fails and the first draft is schema-valid: then that draft is returned with its problems."""
    started = time.monotonic()
    pid = next_patient_id(cases_dir)  # preview only; save_case assigns the final id
    instructions = build_instructions()
    content = build_content(req)
    raw, usage = await call(settings, instructions, content)
    case, problems = check(raw, pid)
    if problems:
        retry = (content + "\n\nYour previous JSON had these problems. Return the corrected full JSON object.\n- "
                 + "\n- ".join(problems) + "\n\nPrevious JSON:\n" + json.dumps(raw, ensure_ascii=False))
        # Time for two calls in all. The caller's own limit is a little longer, so this one ends first.
        left = settings.generate_timeout_seconds * 2 - (time.monotonic() - started)
        try:
            raw2, usage2 = await asyncio.wait_for(call(settings, instructions, retry), timeout=max(0.0, left))
        except Exception as exc:
            if case is None:
                raise
            log.warning("generate-case retry failed (%s), keeping the first draft", type(exc).__name__)
        else:
            usage = {k: (usage.get(k) or 0) + (usage2.get(k) or 0) for k in ("input_tokens", "output_tokens")}
            case2, problems2 = check(raw2, pid)
            # keep the retry if it is valid, or if the first one was not valid at all
            if case2 is not None or case is None:
                case, problems = case2, problems2
    if case is None:
        raise DraftInvalid(problems)
    return Draft(case=case.model_dump(exclude_none=True), problems=problems, usage=usage)
