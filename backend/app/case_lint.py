"""Quality rules a case must satisfy, checked on generated cases before they are returned or saved.

Same rules as tests/test_case_lint.py (every locked fact has reveal_patterns; patient_says / first_answer fit one
spoken turn: <= 2 sentences, <= 25 words), plus a voice check. Medical correctness cannot be linted: a teacher
reviews every generated case.
"""
import re

from .evaluate import get_rubric
from .models import PatientCase
from .personas import PERSONAS
from .prompt import is_locked
from .tools import student_asked

MAX_SENTENCES = 2
MAX_WORDS = 25
SHORT_FRAGMENT_WORDS = 2  # a "?"/"!" fragment of this many words or fewer is not a sentence ("Pain?")
# Realtime voices, from memory and NOT yet checked against the current OpenAI docs: verify before relying on it.
VOICES = ("alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar")
_WORD_RE = re.compile(r"\w+(?:'\w+)?")

# Lay-language check, independent of the disease. The patient's own words about their symptoms must not contain
# medical vocabulary: words from the case's own avoid_terms, plus these general markers. A teacher still reviews.
# Facts the patient reports as told by a doctor (history, medicines, allergies, family) may name diagnoses.
TOLD_BY_DOCTOR = ("past_medical_history", "medication", "allergy", "family_history")
GENERIC_JARGON = ("dyspnoea", "dyspnea", "syncope", "tachycardia", "bradycardia", "ischaemia", "ischemia", "pyrexia",
                  "oedema", "edema", "nocturnal", "bilateral", "paroxysmal", "exertional", "radiating", "pruritus")
JARGON_SUFFIX_RE = re.compile(r"\b\w{3,}(?:itis|pnoea|pnea|algia|aemia|opathy|ectomy|plasty)\b", re.IGNORECASE)


# A specific_follow_up fact must not be unlocked by a plain opening or "tell me more" question. Follow-up questions such
# as "how long" or "describe it" are NOT listed: the hand-written cases use them on purpose, because a pattern is only
# the server's second key (the actor model first has to ask for the fact after a relevant question).
BROAD_QUESTIONS = (
    "What brings you in today?", "What seems to be the problem?", "Can you tell me more about it?",
    "Tell me more.", "Any other symptoms?", "Is there anything else?", "How are you feeling?",
    "Do you have any other problems?", "Hello, how can I help you?",
)


def broad_matches(patterns: list[str]) -> list[tuple[str, str]]:
    """[(pattern, broad question it matches)]; patterns that do not compile are ignored (the model rejects them)."""
    hits = []
    for p in patterns:
        try:
            rx = re.compile(p, re.IGNORECASE)
        except re.error:
            continue
        for q in BROAD_QUESTIONS:
            if student_asked([rx], q):
                hits.append((p, q))
                break
    return hits


# Everyday words a real patient does say. They are dropped from a generated avoid_terms list (the model often lists them),
# otherwise the lint and behavior_check would flag perfectly natural lines such as "I keep being sick".
EVERYDAY_WORDS = frozenset({
    "tired", "tiredness", "cough", "coughing", "pain", "ache", "headache", "fever", "weight", "cold", "sick", "dizzy",
    "dizziness", "vomiting", "vomit", "nausea", "diarrhoea", "diarrhea", "constipation", "constipated", "sleep",
    "insomnia", "depressed", "anxious", "worried", "stress", "stressed", "swelling", "rash", "itch", "itchy",
    "thirsty", "thirst", "bleeding", "blood", "breathless", "breathlessness", "wheeze", "wheezing", "heartburn",
    "indigestion", "fatigue", "weakness", "numbness", "tingling", "cramp", "cramps",
})


def clean_avoid_terms(terms: list[str] | None) -> list[str]:
    """Lowercased, de-duplicated, without everyday words (a multi-word phrase is kept)."""
    out: list[str] = []
    for t in terms or []:
        t = " ".join(str(t).lower().split())
        if t and t not in EVERYDAY_WORDS and t not in out:
            out.append(t)
    return out


def count_sentences(text: str) -> int:
    t = re.sub(r"\s+", " ", text or "").strip().replace("...", ", ").replace("…", ", ")
    n = 0
    for part in re.split(r"(?<=[.!?])\s+", t):
        if not re.search(r"\w", part):
            continue
        if part.rstrip("\"'”’)").endswith(("?", "!")) and len(re.findall(r"\w+", part)) <= SHORT_FRAGMENT_WORDS:
            continue
        n += 1
    return n


def _term_re(term: str) -> re.Pattern:
    return re.compile(r"\b" + re.escape(term.strip().lower()) + r"\b", re.IGNORECASE)


def jargon_in(text: str, extra_terms: list[str]) -> list[str]:
    """Medical words found in a patient line: the case's avoid_terms, the general list and common suffixes."""
    found = [t for t in list(extra_terms) + list(GENERIC_JARGON) if _term_re(t).search(text)]
    found += [m.group(0).lower() for m in JARGON_SUFFIX_RE.finditer(text)]
    return sorted(set(found))


def lint_case(case: PatientCase, require_extras: bool = False) -> list[str]:
    """Human-readable problems; an empty list means the case passes.

    require_extras: also demand avoid_terms and rubric_extra (used for generated cases, so the retry asks for them)."""
    problems: list[str] = []
    behavior = case.osce_behavior
    terms = behavior.avoid_terms or []
    for f in case.clinical_background.facts:
        if f.category in TOLD_BY_DOCTOR:
            continue
        for field in ("patient_says", "first_answer"):
            text = getattr(f, field)
            hits = jargon_in(text, terms) if text else []
            if hits:
                problems.append(f"fact {f.id}: {field} uses medical words {hits}; say it in everyday words")
    hits = jargon_in(behavior.opening_line, terms)
    if hits:
        problems.append(f"opening_line uses medical words {hits}; say it in everyday words")
    if require_extras:
        if not terms:
            problems.append("avoid_terms is missing: list the medical words this patient must never say")
        if not behavior.rubric_extra:
            problems.append("rubric_extra is missing: add 3 to 8 disease-specific checklist items")
    core_ids = {i.item_id for i in get_rubric()}
    for e in behavior.rubric_extra or []:
        if e.id in core_ids:
            problems.append(f"rubric_extra id {e.id!r} collides with a general rubric item; use another id")
    for f in case.clinical_background.facts:
        if is_locked(f) and not f.reveal_patterns:
            problems.append(f"fact {f.id}: locked fact has no reveal_patterns (it could never be unlocked)")
        if f.disclosure == "specific_follow_up" and f.reveal_patterns:
            for p, q in broad_matches(f.reveal_patterns):
                problems.append(f"fact {f.id}: reveal pattern {p!r} also matches the broad question {q!r}; "
                                "a plain opening question must not unlock the fact")
        for field in ("patient_says", "first_answer"):
            text = getattr(f, field)
            if not text:
                continue
            n_s, n_w = count_sentences(text), len(_WORD_RE.findall(text.lower()))
            if n_s > MAX_SENTENCES or n_w > MAX_WORDS:
                problems.append(f"fact {f.id}: {field} has {n_s} sentences, {n_w} words "
                                f"(max {MAX_SENTENCES} sentences, {MAX_WORDS} words)")
    voice = case.osce_behavior.voice.voice_id
    if voice not in VOICES:
        problems.append(f"voice_id {voice!r} is not one of {', '.join(VOICES)}")
    persona = case.osce_behavior.persona
    if persona is not None and persona not in PERSONAS:
        problems.append(f"persona {persona!r} is unknown")
    return problems
