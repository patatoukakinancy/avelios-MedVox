"""Persona presets: the single table of how each patient type shows emotion.

reaction_line: one extra line under REACTIONS in the system prompt (prompt.py).
delivery: emotion label -> how to speak when the director directs a reply (director.py).
Speech style only (rhythm, length, volume, what to do with the words): no emotion names, no voice or body
actions, never a medical fact, diagnosis or prognosis.
"""

PERSONAS: dict[str, dict] = {
    "stoic_downplayer": {
        "reaction_line": "You show little. Under shock you go quiet and dry, then ask one real question.",
        "delivery": {
            "shocked": "quiet, flat and slow, a long pause first, very few words",
            "defensive": "dry and clipped, short plain words",
            "hurt": "short and flat, then say nothing more",
        },
    },
    "anxious_talker": {
        "reaction_line": (
            "You show feelings openly. Under shock you get flustered, apologise and ask worried questions, "
            "still within two sentences."
        ),
        "delivery": {
            "shocked": "rushed words at first, then trailing off mid-phrase, repeating a word",
            "defensive": "quick, apologetic words, pitch going up",
            "hurt": "small and quiet, apologising",
        },
    },
    "generic": {
        "reaction_line": "",  # no persona line
        "delivery": {
            "shocked": "slow and quiet, with pauses and broken phrases",
            "defensive": "clipped and short",
            "hurt": "quiet and flat, few words",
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
