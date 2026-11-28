"""Director: deterministic rules (no LLM call). persona x category x severity -> Directive.

delivery = how to sound (persona style from personas.py, scaled by intensity); content_hint = style of the
words. Both are style only: never a medical fact, diagnosis or prognosis, never self-harm. Intensity <= 3.
DIRECTOR_MODE only knows "rules"; direct() is the seam an LLM director would replace.
"""
from dataclasses import dataclass

from .personas import persona_delivery

CATEGORIES = ("bad_news", "threat_to_life", "blame", "lecture", "empathy", "reassurance", "rude_or_rushed")
EMOTIONS = ("shocked", "defensive", "hurt", "touched", "relieved")
MAX_INTENSITY = 3

_DISBELIEF = ("Do not accept it or agree. Ask what they mean or how they can know; you have had no tests. "
              "Short, broken phrases.")
# category -> (emotion, content_hint)
CATEGORY_RULES: dict[str, tuple[str, str]] = {
    "bad_news": ("shocked", _DISBELIEF),
    "threat_to_life": ("shocked", _DISBELIEF),
    "blame": ("defensive", "Do not say they are right. Defend yourself briefly or go quiet."),
    "lecture": ("defensive", "Do not say they are right. A short, stung reply."),
    "rude_or_rushed": ("hurt", "Answer minimally; you feel small or irritated."),
    "empathy": ("touched", "Soften a little; you may share one worry."),
    "reassurance": ("relieved", "A little relief, but you are not fully convinced."),
}
INTENSITY_WORDS = {1: "a little", 2: "clearly", 3: "very"}


@dataclass(frozen=True)
class Directive:
    emotion: str
    intensity: int
    delivery: str
    content_hint: str


def direct(persona: str, category: str, severity: int) -> Directive:
    emotion, hint = CATEGORY_RULES[category]
    intensity = max(1, min(MAX_INTENSITY, int(severity)))
    delivery = f"{INTENSITY_WORDS[intensity]} {emotion}; {persona_delivery(persona, emotion)}"
    return Directive(emotion, intensity, delivery, hint)
