"""Server-side mood: a pure state machine (no I/O, no LLM).

Fed by appraise directives, a regex classifier of the student's line, barge-ins and decay over carried replies.
session.py turns a changed note() into ONE append-only system message ("NOTE FOR YOUR NEXT ANSWERS ...") and, in
voice, a speed() change into an output-speed session.update between turns. Session instructions never change.
Deliveries describe only HOW TO SPEAK: no emotion names, no voice or body descriptions, never a fact. The mood
never unlocks facts (the reveal gate is untouched); opened_up only adds OPEN_CLAUSE to the note.
"""
import re
from dataclasses import dataclass, field

from .director import Directive, INTENSITY_STYLE
from .personas import VOICE_ONLY, persona_delivery, persona_vocal
from .tools import normalize_student

EMOTIONS = ("neutral", "shocked", "defensive", "hurt", "worried", "relieved", "warm", "embarrassed")  # CONTRACT patient_state
NEGATIVE = frozenset({"shocked", "defensive", "hurt", "worried", "embarrassed"})
TRIGGERS = ("rushed", "empathy", "reassurance", "apology", "worries", "loss", "embarrassing", "closing")  # precedence order
SOFTENERS = frozenset({"empathy", "reassurance", "apology"})
STATE_TRIGGERS = ("appraise", "student", "barge_in", "decay")  # CONTRACT patient_state.trigger
HOLD = {1: 2, 2: 2, 3: 2}          # carried replies at a level before dropping one level
TOPIC_BOUND = frozenset({"embarrassed"})  # straight to neutral after one carried reply
BARGE_WINDOW_S = 30.0
BARGE_BURST = 2
BARGE_DEDUP_S = 1.5
BARGE_MIN_WORDS = 3                # a real barge-in has >= 3 words, >= 2 of them not fillers (is_real_barge)
FILLER_WORDS = frozenset({
    "eh", "uh", "um", "umm", "uhm", "er", "erm", "ah", "oh", "hm", "hmm", "mm", "i", "sorry", "ok", "okay",
    "yes", "yeah", "yep", "no", "right", "what", "pardon", "so", "well", "wait", "just", "the", "a", "and",
})
SPEED_MIN, SPEED_MAX = 0.85, 1.15
MAX_NOTES = 40                     # per session; enforced in session.py
NOTE_PREFIX = "NOTE FOR YOUR NEXT ANSWERS (never mention or read out this note): "
BASELINE_BODY = "speak in your usual way again."
OPEN_CLAUSE = ("This student has been kind to you: if they ask how you are coping or what worries you, "
               "answer a little more openly.")
NOTE_RULES = ("This changes only how you speak, never the facts or what you reveal. Never name a feeling or "
              "describe your voice, and never say stage words like 'pause' or 'long pause': just leave the "
              "silence; at most two short sentences.")
FADE = ", but less than before"


def _p(*patterns: str) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in patterns)


TRIGGER_PATTERNS: dict[str, tuple[re.Pattern, ...]] = {
    "rushed": _p(
        r"\bjust (?:answer|tell me)\b", r"\byes or no\b", r"\bget to the point\b",
        r"\bhurry\b|\bin a hurry\b|\bshort on time\b",
        r"\b(?:we|i) (?:don'?t|do not) have (?:much |a lot of )?time\b", r"\bkeep it short\b",
        r"\bquick(?:ly)?,? please\b",
    ),
    "empathy": _p(
        r"\bsorry to hear\b", r"\bsorry (?:about|for) your (?:loss|husband|wife|father|dad)\b",
        r"\bthat (?:must|sounds?) (?:be |have been )?(?:really |very |so )?"
        r"(?:hard|difficult|tough|awful|lonely|frightening|scary|worrying|a lot)\b",
        r"\bmust (?:be|have been|feel) (?:really |very |so )?(?:hard|difficult|tough|lonely|frightening|scary|worrying)\b",
        r"\bi (?:completely |totally |can )?understand\b", r"\bi can (?:only )?imagine\b",
        r"\bit'?s (?:understandable|normal|natural) to (?:feel|be|worry)\b",
        r"\bhow are you (?:coping|holding up|managing)\b",
    ),
    "reassurance": _p(
        r"\b(?:please )?(?:don'?t|do not) worry\b",
        r"\bnothing to (?:worry|be (?:embarrassed|ashamed|sorry)) about\b",
        r"\byou'?re in the right place\b", r"\bwe(?:'ll| will) (?:look after|take (?:good )?care of|help) you\b",
        r"\b(?:you did|it was) the right thing\b|\bright to come\b|\bglad you came\b",
        r"\b(?:no need|you don'?t need) to (?:apologi[sz]e|be sorry|worry)\b",
        r"\byou'?re not (?:a burden|wasting (?:my|our) time)\b",
        r"\btake your time\b",
    ),
    "apology": _p(
        r"\bsorry (?:to keep you|for (?:the|your) wait(?:ing)?|for keeping you|about the wait|for the delay)\b",
        r"\bsorry (?:to|for) (?:interrupt|interrupting|cut you off|cutting you off|rush(?:ing)? you)\b",
        r"\bi apologi[sz]e\b",
    ),
    "worries": _p(
        r"\bwhat (?:worries|concerns|scares|frightens) you\b",
        r"\b(?:are|were) you (?:worried|concerned|scared|afraid|frightened)\b",
        r"\bany (?:worries|concerns|fears)\b",
        r"\bwhat (?:are|were) you (?:most )?(?:worried|concerned|afraid) (?:about|of|might)\b",
    ),
    "loss": _p(
        r"\bhusband\b|\bpeter\b|\bwidow|\bpassed away\b|\bbereave|\bfuneral\b", r"\byour (?:father|dad)\b",
    ),
    "embarrassing": _p(
        r"erect|impoten|viagra|\bsex(?:ual(?:ly)?)?\b|\bbedroom\b|intimac|\blibido\b",
        r"\bbowels?\b|\burin|\bwaterworks\b|\bincontinen",
        r"\b(?:your )?weight\b|\boverweight\b",
        r"\bmood\b|\bdepress|\blonel|\bin (?:low )?spirits\b",
    ),
    "closing": _p(
        r"\bis there anything else (?:you(?:'d| would)? (?:like|want) to|i can)\b",
        r"\bdo you have any (?:other )?questions\b|\bany questions (?:for me|before)\b",
        r"\bbefore (?:you go|we finish)\b", r"\bnext steps?\b",
        r"\bi(?:'d like to|'m going to|'ll| will) (?:arrange|refer|order|book|organi[sz]e)\b",
        r"\bthank you for (?:coming|your time)\b",
    ),
}


@dataclass(frozen=True)
class Reaction:
    emotion: str
    intensity: int
    delivery: str
    once: str = ""


_RAMBLE_ONCE = ("Begin this answer with a quick apology for going on, in your own words, for example: "
                "Sorry, I'm rambling.")

# persona -> (TRIGGERS + "barge_burst") -> Reaction; an unknown persona uses "generic".
PERSONA_REACTIONS: dict[str, dict[str, Reaction]] = {
    "stoic_downplayer": {
        "rushed": Reaction("defensive", 1, "dry and clipped, in as few words as possible"),
        "empathy": Reaction("relieved", 1, "a touch less guarded and a little slower, one honest sentence instead of a joke"),
        "reassurance": Reaction("relieved", 1, "easier and unhurried, a dry joke is fine again"),
        "apology": Reaction("warm", 1, "gruff but friendly, brushing it off in a few words"),
        "worries": Reaction("worried", 2, "slower and quieter, with a pause before you answer and no jokes"),
        "loss": Reaction("worried", 1, "quieter and slower, fewer words"),
        "embarrassing": Reaction("embarrassed", 2,
                                 "quieter and hesitant, a short pause and very few words, maybe a dry deflection first"),
        "closing": Reaction("worried", 1, "a little slower and more serious, no jokes"),
        "barge_burst": Reaction("defensive", 1, "drier and shorter, plain words, no jokes"),
    },
    "anxious_talker": {
        "rushed": Reaction("hurt", 1, "small and quiet, shorter answers, apologising"),
        "empathy": Reaction("warm", 2, "slower and softer, a small pause, then a little more open"),
        "reassurance": Reaction("relieved", 2, "lighter and a little quicker, with a small thankful phrase"),
        "apology": Reaction("warm", 1, "quick and kind, telling them it is quite all right"),
        "worries": Reaction("worried", 2, "slower and softer, words trailing off a little"),
        "loss": Reaction("worried", 1, "slower and fragile, with small pauses"),
        "embarrassing": Reaction("embarrassed", 2, "quick little broken phrases, a quick apology, quieter"),
        "closing": Reaction("worried", 1, "quick, pitch going up a little at the end"),
        "barge_burst": Reaction("hurt", 1, "shorter and quicker", once=_RAMBLE_ONCE),
    },
    "generic": {
        "rushed": Reaction("hurt", 1, "quiet and flat, few words"),
        "empathy": Reaction("relieved", 1, "a little easier and slower"),
        "reassurance": Reaction("relieved", 1, "a little easier and slower"),
        "apology": Reaction("warm", 1, "friendly and brief"),
        "worries": Reaction("worried", 2, "slower and quieter"),
        "loss": Reaction("worried", 1, "quieter and slower"),
        "embarrassing": Reaction("embarrassed", 2, "hesitant, a short pause, few words"),
        "closing": Reaction("worried", 1, "a little slower and more serious"),
        "barge_burst": Reaction("hurt", 1, "shorter and plainer"),
    },
}

# persona -> emotion -> output speed at intensity >= 2 (missing = 1.0)
SPEED: dict[str, dict[str, float]] = {
    "stoic_downplayer": {"shocked": 0.88, "hurt": 0.92, "worried": 0.92, "embarrassed": 0.92},
    "anxious_talker": {"defensive": 1.08, "hurt": 0.92, "worried": 1.06, "embarrassed": 1.08, "warm": 0.95},
    "generic": {"shocked": 0.9},
}


@dataclass
class MoodState:
    emotion: str = "neutral"
    intensity: int = 0
    hold: int = 0
    delivery: str = ""
    source: str = ""          # "appraise" | trigger name | "barge_burst" | ""
    once: str = ""
    opened_up: bool = False
    barge_times: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class MoodChange:
    emotion: str
    intensity: int
    trigger: str  # one of STATE_TRIGGERS


def classify(text: str) -> str | None:
    """First trigger (TRIGGERS order) with any matching pattern on the normalised student line, else None."""
    n = normalize_student(text or "")
    for t in TRIGGERS:
        if any(p.search(n) for p in TRIGGER_PATTERNS[t]):
            return t
    return None


def is_real_barge(text: str) -> bool:
    """True if a voice line that cut the patient off is a real interruption: >= BARGE_MIN_WORDS words, of which
    >= 2 are not FILLER_WORDS. Noise and fragments ("Eh?", "I...", "Sorry, sorry, sorry.") are not."""
    words = re.findall(r"[a-z']+", normalize_student(text or "").lower())
    if len(words) < BARGE_MIN_WORDS:
        return False
    return sum(1 for w in words if w not in FILLER_WORDS) >= 2


class Mood:
    def __init__(self, persona: str):
        self.persona = persona
        self.state = MoodState()
        self.version = 0

    # ---------- internals ----------
    def _table(self) -> dict[str, Reaction]:
        return PERSONA_REACTIONS.get(self.persona, PERSONA_REACTIONS["generic"])

    def _set(self, r: Reaction, source: str) -> None:
        s = self.state
        s.emotion, s.intensity, s.delivery, s.once, s.source = r.emotion, r.intensity, r.delivery, r.once, source
        s.hold = HOLD.get(r.intensity, 0)
        self.version += 1

    def _decayed_delivery(self) -> str:
        s = self.state
        if s.source == "appraise":
            return f"{persona_delivery(self.persona, s.emotion)}; {INTENSITY_STYLE[s.intensity]}"
        return s.delivery if s.delivery.endswith(FADE) else s.delivery + FADE

    def _to_neutral(self) -> None:
        s = self.state
        s.emotion, s.intensity, s.hold, s.delivery, s.source = "neutral", 0, 0, "", ""

    # ---------- inputs ----------
    def on_student_text(self, text: str) -> MoodChange | None:
        t = classify(text)
        if t is None:
            return None
        s = self.state
        r = self._table()[t]
        before = (s.emotion, s.intensity)
        if t in SOFTENERS:
            s.opened_up = True
            if s.emotion in NEGATIVE and s.intensity >= 2:
                s.intensity -= 1
                s.hold = HOLD[s.intensity]
                s.delivery = self._decayed_delivery()
                self.version += 1
                return MoodChange(s.emotion, s.intensity, "student")
            self._set(r, t)
        else:
            opened_changed = False
            if t == "rushed" and s.opened_up:
                s.opened_up = False
                opened_changed = True
            if s.emotion not in NEGATIVE or r.intensity >= s.intensity:
                self._set(r, t)
            else:
                if opened_changed:
                    self.version += 1
                return None
        if (s.emotion, s.intensity) != before:
            return MoodChange(s.emotion, s.intensity, "student")
        return None

    def on_directive(self, d: Directive) -> MoodChange:
        self._set(Reaction(d.emotion, d.intensity, d.delivery), "appraise")
        if d.emotion in ("defensive", "hurt"):
            self.state.opened_up = False
        return MoodChange(d.emotion, d.intensity, "appraise")

    def on_barge_in(self, now: float) -> MoodChange | None:
        s = self.state
        if s.barge_times and now - s.barge_times[-1] < BARGE_DEDUP_S:
            return None
        s.barge_times.append(now)
        s.barge_times = [t for t in s.barge_times if now - t <= BARGE_WINDOW_S]
        if len(s.barge_times) < BARGE_BURST:
            return None
        s.barge_times = []
        s.opened_up = False
        self._set(self._table()["barge_burst"], "barge_burst")
        return MoodChange(s.emotion, s.intensity, "barge_in")

    def on_reply_done(self, carried: bool) -> MoodChange | None:
        """One patient reply finished. Only a carried reply (spoken with the current note) ticks decay.
        Decay does not bump version (the reply already carried this state)."""
        if not carried:
            return None
        s = self.state
        s.once = ""
        if s.emotion == "neutral":
            return None
        if s.emotion in TOPIC_BOUND:
            self._to_neutral()
            return MoodChange("neutral", 0, "decay")
        s.hold -= 1
        if s.hold > 0:
            return None
        s.intensity -= 1
        if s.intensity <= 0:
            self._to_neutral()
        else:
            s.hold = HOLD[s.intensity]
            s.delivery = self._decayed_delivery()
        return MoodChange(s.emotion, s.intensity, "decay")

    # ---------- outputs ----------
    def note(self) -> str:
        s = self.state
        if s.emotion == "neutral":
            body = BASELINE_BODY
        else:
            vocal = persona_vocal(self.persona, s.emotion, s.intensity)
            body = f"speak {s.delivery}." + (f" {VOICE_ONLY}{vocal}." if vocal else "")
        parts = [NOTE_PREFIX + body] + ([s.once] if s.once else []) + ([OPEN_CLAUSE] if s.opened_up else []) + [NOTE_RULES]
        return " ".join(parts)

    def speed(self) -> float:
        s = self.state
        if s.emotion == "neutral":
            return 1.0
        sp = SPEED.get(self.persona, SPEED["generic"]).get(s.emotion, 1.0)
        if s.intensity == 1:
            sp = 1 + (sp - 1) / 2
        return round(min(SPEED_MAX, max(SPEED_MIN, sp)), 2)
