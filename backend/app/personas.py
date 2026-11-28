"""Persona presets: one extra line under REACTIONS describing how this patient shows emotion."""

PERSONA_LINES = {
    "stoic_downplayer": "You show little. Under shock you go quiet and dry, then ask one real question.",
    "anxious_talker": (
        "You show feelings openly. Under shock you get flustered, apologise and ask worried questions, "
        "still within two sentences."
    ),
    "generic": "",  # no persona line
}

# TODO: read osce_behavior.emotional_profile.persona when the schema adds it; drop this table then.
PATIENT_PERSONAS = {
    "case_01": "stoic_downplayer",
    "case_02": "anxious_talker",
}


def persona_for(patient_id: str) -> str:
    return PATIENT_PERSONAS.get(patient_id, "generic")


def persona_line(patient_id: str) -> str:
    return PERSONA_LINES[persona_for(patient_id)]
