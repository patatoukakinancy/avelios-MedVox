"""Consistency ledger (no database, no model call): cheap post-hoc checks on what the patient said.

After each patient reply the relay asks the ledger whether
  1. every number in the reply exists in something the patient is allowed to know,
  2. every medicine name (small lexicon) exists in that knowledge, and
  3. nothing from a locked fact that has not been revealed was said.
"Allowed" = everything that is in the prompt (public card, background, osce_behavior, unlocked facts, first
answers) plus the locked facts the server has revealed so far. Words the student just said are exempt (echo).
In voice the audio has already been heard, so violations are only logged (counts for the demo: "0 in N turns").
Pure module: no I/O, no upstream names.
"""
import re
from dataclasses import dataclass, field

from .models import PatientCase
from .prompt import is_locked

# Medicines that could plausibly come up in these cases. A name outside the case is "invented".
DRUG_LEXICON = frozenset("""
amlodipine atorvastatin simvastatin rosuvastatin statin statins ramipril lisinopril losartan metformin gliclazide
naproxen ibuprofen diclofenac paracetamol aspirin codeine morphine sildenafil viagra tadalafil clopidogrel
bisoprolol atenolol metoprolol omeprazole lansoprazole gaviscon warfarin insulin nitroglycerin
""".split())

_UNITS = {"zero": 0, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
# "one" is not counted: "that one", "one of those days" are speech, not quantities ("a" is ignored too).
_SMALL = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TOKEN_RE = re.compile(r"\d+|[a-z]+")


def numbers_in(text: str) -> set[int]:
    """Quantities in a text: digits and number words ("fifteen", "fifty-two", "twenty five"). "one" is ignored."""
    toks = _TOKEN_RE.findall(text.lower().replace("’", "'"))
    out: set[int] = set()
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isdigit():
            out.add(int(t))
        elif t in _TENS:
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            if nxt in _SMALL:
                out.add(_TENS[t] + _SMALL[nxt])
                i += 1
            else:
                out.add(_TENS[t])
        elif t in _UNITS:
            out.add(_UNITS[t])
        i += 1
    return out


def drugs_in(text: str) -> set[str]:
    return {w for w in _TOKEN_RE.findall(text.lower()) if w in DRUG_LEXICON}


def _strings(value) -> list[str]:
    """Every string inside a nested dict/list/str."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return []


@dataclass(frozen=True)
class Violation:
    kind: str    # locked_number | locked_drug | invented_number | invented_drug
    value: str   # the number or medicine name (never free text)
    fact_id: str | None = None  # locked fact it came from (locked_*)


@dataclass
class Ledger:
    base_text: str                      # always allowed (lower case)
    locked_text: dict[str, str]         # locked fact id -> patient_says (allowed only once revealed)
    turns: int = 0
    violations: list[Violation] = field(default_factory=list)

    def check(self, reply: str, student: str, revealed: set[str]) -> list[Violation]:
        """Violations in one patient reply; also counted in self.turns / self.violations."""
        allowed = [self.base_text, student.lower()] + [t.lower() for f, t in self.locked_text.items() if f in revealed]
        known_nums = set().union(*(numbers_in(t) for t in allowed))
        known_drugs = set().union(*(drugs_in(t) for t in allowed))
        pending = {f: t for f, t in self.locked_text.items() if f not in revealed}
        found: list[Violation] = []
        for n in sorted(numbers_in(reply) - known_nums):
            src = next((f for f, t in pending.items() if n in numbers_in(t)), None)
            found.append(Violation("locked_number" if src else "invented_number", str(n), src))
        for d in sorted(drugs_in(reply) - known_drugs):
            src = next((f for f, t in pending.items() if d in drugs_in(t)), None)
            found.append(Violation("locked_drug" if src else "invented_drug", d, src))
        self.turns += 1
        self.violations.extend(found)
        return found

    @property
    def leaks(self) -> int:
        return sum(v.kind.startswith("locked") for v in self.violations)


def build_ledger(case: PatientCase) -> Ledger:
    """Allowed knowledge = what the prompt contains (locked facts' real wording excluded)."""
    bg = case.clinical_background
    texts = [bg.occupation, bg.social_context, str(case.public_card.age), case.public_card.presenting_complaint]
    texts += _strings(case.osce_behavior.model_dump(exclude={"voice"}))
    locked: dict[str, str] = {}
    for f in bg.facts:
        if is_locked(f):
            locked[f.id] = f.patient_says
            if f.first_answer:
                texts.append(f.first_answer)
        else:
            texts += [f.patient_says] + ([f.first_answer] if f.first_answer else [])
    return Ledger(base_text="\n".join(texts).lower(), locked_text=locked)
