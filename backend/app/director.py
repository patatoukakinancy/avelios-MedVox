"""Director: deterministic rules (no LLM call). persona x category x severity -> Directive.

delivery / content_hint / stay describe only HOW TO SPEAK (rhythm, length, volume, what to do with the
words). They never name an emotion and never describe voice or body actions, because the actor reads them
and would otherwise narrate them ("I'm shocked and shaking"). They never carry a medical fact, diagnosis,
prognosis or self-harm. The emotion label is internal (patient_state, logs) and is never sent to the actor.
DIRECTOR_MODE only knows "rules"; direct() is the seam an LLM director would replace.
"""
from dataclasses import dataclass

from .personas import persona_delivery, persona_vocal

# Kind or reassuring words are handled by the REACTIONS text, not by the tool.
CATEGORIES = ("bad_news", "threat_to_life", "blame", "lecture", "rude_or_rushed")
EMOTIONS = ("shocked", "defensive", "hurt")  # internal labels (CONTRACT patient_state), never sent to the actor
MAX_INTENSITY = 3

_DISBELIEF = ("Do not accept it or agree. Ask what they mean or how they can know; you have had no tests. "
              "Short, broken phrases.")
# category -> (emotion label, content_hint)
CATEGORY_RULES: dict[str, tuple[str, str]] = {
    "bad_news": ("shocked", _DISBELIEF),
    "threat_to_life": ("shocked", _DISBELIEF),
    "blame": ("defensive", "Do not say they are right. A few words in your own defence, or very little."),
    "lecture": ("defensive", "Do not say they are right. One short, dry remark, then stop."),
    "rude_or_rushed": ("hurt", "Say very little, in plain words."),
}
INTENSITY_STYLE = {
    1: "a little shorter than usual",
    2: "short phrases, with a pause before you answer",
    3: "very short, broken phrases with long pauses",
}
STAY_TURNS = {1: "next answer", 2: "next two answers", 3: "next three answers"}


@dataclass(frozen=True)
class Directive:
    emotion: str  # internal label only
    intensity: int
    delivery: str
    content_hint: str
    stay: str
    vocal: str = ""  # voice-only channel (personas.persona_vocal); session.py passes it to render_reply_instructions

    def actor_output(self) -> dict:
        """What the actor sees in function_call_output: speech style only, no emotion label."""
        return {"ok": True, "delivery": self.delivery, "content_hint": self.content_hint, "stay": self.stay}


def direct(persona: str, category: str, severity: int) -> Directive:
    emotion, hint = CATEGORY_RULES[category]
    intensity = max(1, min(MAX_INTENSITY, int(severity)))
    delivery = f"{persona_delivery(persona, emotion)}; {INTENSITY_STYLE[intensity]}"
    stay = f"For your {STAY_TURNS[intensity]} keep this way of speaking, then drift back to your usual way."
    return Directive(emotion, intensity, delivery, hint, stay, persona_vocal(persona, emotion, intensity))
