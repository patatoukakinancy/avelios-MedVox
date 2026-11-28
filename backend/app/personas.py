"""Persona presets: the single table of how each patient type shows emotion.

reaction_line: one extra line under REACTIONS in the system prompt (prompt.py).
delivery: emotion -> how the voice sounds when the director directs a reply (director.py).
Style only: never a medical fact, diagnosis or prognosis.
"""

PERSONAS: dict[str, dict] = {
    "stoic_downplayer": {
        "reaction_line": "You show little. Under shock you go quiet and dry, then ask one real question.",
        "delivery": {
            "shocked": "goes quiet and flat, long pause first, low voice, very few words",
            "defensive": "dry and clipped, a touch gruff",
            "hurt": "short and flat, withdraws",
            "touched": "gruff but softer, a little slower, almost admits a worry",
            "relieved": "a dry breath out, still guarded",
        },
    },
    "anxious_talker": {
        "reaction_line": (
            "You show feelings openly. Under shock you get flustered, apologise and ask worried questions, "
            "still within two sentences."
        ),
        "delivery": {
            "shocked": "breathless and wobbly, faster at first then trailing off",
            "defensive": "flustered and apologetic, voice rising",
            "hurt": "small and quiet, apologising",
            "touched": "warm, a little teary, grateful",
            "relieved": "a shaky laugh, words tumbling out",
        },
    },
    "generic": {
        "reaction_line": "",  # no persona line
        "delivery": {
            "shocked": "voice unsteady, slow, with hesitations",
            "defensive": "clipped and tense",
            "hurt": "quieter, flat, a little withdrawn",
            "touched": "softer and warmer, slower",
            "relieved": "a breath out, a little lighter",
        },
    },
}

# Kept for callers/tests that read the REACTIONS line table directly.
PERSONA_LINES = {name: p["reaction_line"] for name, p in PERSONAS.items()}

# TODO: read osce_behavior.emotional_profile.persona when the schema adds it; drop this table then.
PATIENT_PERSONAS = {
    "case_01": "stoic_downplayer",
    "case_02": "anxious_talker",
}


def persona_for(patient_id: str) -> str:
    return PATIENT_PERSONAS.get(patient_id, "generic")


def persona_line(patient_id: str) -> str:
    return PERSONA_LINES[persona_for(patient_id)]


def persona_delivery(persona: str, emotion: str) -> str:
    p = PERSONAS.get(persona, PERSONAS["generic"])
    return p["delivery"].get(emotion) or PERSONAS["generic"]["delivery"][emotion]
