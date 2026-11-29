"""Persona presets: the single table of how each patient type shows emotion.

reaction_line: one extra line under REACTIONS in the system prompt (prompt.py).
delivery: emotion label -> how to speak when the director directs a reply (director.py).
Speech style only (rhythm, length, volume, what to do with the words): no emotion names, no voice or body
actions, never a medical fact, diagnosis or prognosis.
voice_range: fixed sentence appended once to the VOICE line of the session prompt (prompt.py).
vocal: emotion -> how the voice itself sounds (separate voice-only channel, always wrapped in VOICE_ONLY so
the actor performs it and never says it). No emotion names, no feeling words.
"""

PERSONAS: dict[str, dict] = {
    "stoic_downplayer": {
        "reaction_line": "You show little. Under shock you go quiet and dry, then ask one real question.",
        "delivery": {
            "shocked": "quiet, flat and slow, a long pause first, very few words",
            "defensive": "dry and clipped, short plain words",
            "hurt": "short and flat, then say nothing more",
        },
        "voice_range": ("When something gets to you, it shows in your voice more than your words: quieter, lower "
                        "and slower, the dry edge gone. When pushed, harder and clipped."),
        "vocal": {
            "shocked": "quiet, low and slow, flat, the first words catching a little",
            "worried": "lower and quieter, slower, the gruff edge softened",
            "defensive": "harder and clipped, a little louder, flat and firm",
            "hurt": "flat and low, quieter, the friendliness gone",
            "embarrassed": "quieter, mumbled, a bit quicker to get it over with",
            "relieved": "easier and softer, unhurried, a little lighter",
            "warm": "gruff but friendly, a smile in the tone",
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
        "voice_range": ("Your voice shows everything: when frightened it goes higher and quicker, a little unsteady, "
                        "trailing off; when comforted it softens and slows."),
        "vocal": {
            "shocked": "higher and breathy, unsteady, rushing then fading out",
            "worried": "higher and a little unsteady, quick, trailing off at the ends",
            "defensive": "higher and quicker, pitch rising, apologetic",
            "hurt": "small and quiet, slower, a slight wobble",
            "embarrassed": "hushed and quick, a little breathless",
            "relieved": "lighter and brighter, slower",
            "warm": "soft and gentle, slower, friendly",
        },
    },
    "generic": {
        "reaction_line": "",  # no persona line
        "delivery": {
            "shocked": "slow and quiet, with pauses and broken phrases",
            "defensive": "clipped and short",
            "hurt": "quiet and flat, few words",
        },
        "voice_range": "",  # no persona voice range
        "vocal": {
            "shocked": "quiet and slow, a little unsteady",
            "worried": "quieter and slower",
            "defensive": "firmer and clipped",
            "hurt": "quiet and flat",
            "embarrassed": "quieter and hesitant",
            "relieved": "easier and lighter",
            "warm": "softer and friendly",
        },
    },
}

VOCAL_STRENGTH = {1: "a touch", 2: "clearly", 3: "strongly"}
VOICE_ONLY = "Perform this only with the sound of your voice, never say or describe it: "

# Kept for callers/tests that read the REACTIONS line table directly.
PERSONA_LINES = {name: p["reaction_line"] for name, p in PERSONAS.items()}

# Built-in personas of the two hand-written cases. A case's own osce_behavior.persona wins (case_persona).
PATIENT_PERSONAS = {
    "case_01": "stoic_downplayer",
    "case_02": "anxious_talker",
}


def persona_for(patient_id: str) -> str:
    return PATIENT_PERSONAS.get(patient_id, "generic")


def case_persona(case) -> str:
    """The case's own persona if it names a known one, else the built-in table, else "generic"."""
    own = getattr(case.osce_behavior, "persona", None)
    return own if own in PERSONAS else persona_for(case.patient_id)


def persona_line(patient_id: str) -> str:
    return PERSONA_LINES[persona_for(patient_id)]


def persona_delivery(persona: str, emotion: str) -> str:
    p = PERSONAS.get(persona, PERSONAS["generic"])
    return p["delivery"].get(emotion) or PERSONAS["generic"]["delivery"][emotion]


def persona_voice_range(persona: str) -> str:
    return PERSONAS.get(persona, PERSONAS["generic"])["voice_range"]


def persona_vocal(persona: str, emotion: str, intensity: int) -> str:
    """How the voice sounds for this emotion: '<strength> <vocal>', or '' for neutral / unknown / intensity < 1."""
    if emotion == "neutral" or intensity < 1:
        return ""
    p = PERSONAS.get(persona, PERSONAS["generic"])
    vocal = p["vocal"].get(emotion) or PERSONAS["generic"]["vocal"].get(emotion, "")
    if not vocal:
        return ""
    strength = VOCAL_STRENGTH[max(1, min(3, int(intensity)))]
    return f"{strength} {vocal}"
