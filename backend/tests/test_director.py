"""Director rules, persona delivery table, reply-instructions builder. Pure, no network."""
import re

import pytest

from app import director as D
from app.cases import load_case
from app.personas import PERSONA_LINES, PERSONAS, persona_delivery, persona_for, persona_line
from app.prompt import render_prompt, render_reply_instructions
from tests.jargon import DIAGNOSTIC_JARGON

# Words a delivery/content hint must never contain: medical facts, prognosis, self-harm, agreement.
FORBIDDEN = ["die", "dying", "dead", "death", "kill", "suicide", "month", "week", "cancer", "heart attack",
             "diagnos", "prognos", "you're right", "you are right", "terminal"]


def all_directives():
    for persona in PERSONAS:
        for category in D.CATEGORIES:
            for severity in (1, 2, 3):
                yield persona, category, severity, D.direct(persona, category, severity)


def test_table_complete_and_capped():
    n = 0
    for persona, category, severity, d in all_directives():
        n += 1
        assert d.emotion in D.EMOTIONS
        assert d.intensity == severity and 1 <= d.intensity <= D.MAX_INTENSITY
        assert d.delivery and d.content_hint
    assert n == len(PERSONAS) * len(D.CATEGORIES) * 3
    assert D.direct("generic", "bad_news", 9).intensity == 3
    assert D.direct("generic", "bad_news", 0).intensity == 1


def test_every_persona_has_every_emotion():
    for name, p in PERSONAS.items():
        assert set(p["delivery"]) == set(D.EMOTIONS), name


def test_unknown_persona_uses_generic():
    assert persona_delivery("nobody", "shocked") == PERSONAS["generic"]["delivery"]["shocked"]
    assert D.direct("nobody", "blame", 2).delivery == D.direct("generic", "blame", 2).delivery


def test_style_only_no_medical_or_harmful_content():
    texts = {t for *_, d in all_directives() for t in (d.delivery, d.content_hint)}
    jargon = [j.lower() for j in DIAGNOSTIC_JARGON]
    for t in texts:
        low = t.lower()
        assert not re.search(r"\d", low), t
        for w in FORBIDDEN + jargon:
            assert not re.search(r"\b" + re.escape(w), low), (w, t)


def test_personas_sound_different():
    a = D.direct(persona_for("case_01"), "bad_news", 3)
    b = D.direct(persona_for("case_02"), "bad_news", 3)
    assert a.emotion == b.emotion == "shocked" and a.delivery != b.delivery
    assert "quiet" in a.delivery and "trailing off" in b.delivery


def test_deterministic():
    assert [d for *_, d in all_directives()] == [d for *_, d in all_directives()]


def test_reactions_lines_unchanged():
    """The REACTIONS persona lines (in the cached prompt) stay byte-identical after the table restructure."""
    assert PERSONA_LINES == {
        "stoic_downplayer": "You show little. Under shock you go quiet and dry, then ask one real question.",
        "anxious_talker": ("You show feelings openly. Under shock you get flustered, apologise and ask worried "
                           "questions, still within two sentences."),
        "generic": "",
    }
    assert persona_line("case_01") == PERSONA_LINES["stoic_downplayer"]


def test_contract_emotions():
    """CONTRACT.md patient_state emotion enum."""
    assert set(D.EMOTIONS) == {"shocked", "defensive", "hurt"}


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
def test_reply_instructions_keep_full_prompt(pid):
    base = render_prompt(load_case(pid))
    d = D.direct(persona_for(pid), "bad_news", 3)
    out = render_reply_instructions(base, d.delivery, d.content_hint)
    assert out.startswith(base)  # persona, facts and REACTIONS stay (instructions replace the session ones)
    tail = out[len(base):]
    assert tail.startswith("\n\nDELIVERY FOR THIS REPLY ONLY: ")
    assert d.delivery in tail and d.content_hint in tail
    assert out == render_reply_instructions(base, d.delivery, d.content_hint)
    assert out.endswith("Never name your feeling and never describe what your voice or body is doing; just speak. "
                        "Never say stage words like 'pause' or 'long pause': just leave the silence. "
                        "At most two short sentences, under 20 words in total. Stay the patient.")
    assert render_reply_instructions("B", "flat") == (
        "B\n\nDELIVERY FOR THIS REPLY ONLY: flat. Never name your feeling and never describe what your voice or "
        "body is doing; just speak. Never say stage words like 'pause' or 'long pause': just leave the silence. "
        "At most two short sentences, under 20 words in total. Stay the patient.")


# M2b: the actor reads these strings and narrated them live ("I'm shocked and..."), so they describe only
# how to speak: no emotion names, no voice or body actions.
EMOTION_AND_ACTION_WORDS = [
    "shock", "shocked", "scared", "afraid", "fear", "frightened", "terrified", "panic", "shaking", "shake",
    "shaky", "trembling", "tremble", "laughing", "laugh", "crying", "cry", "tears", "teary", "sob", "relieved",
    "relief", "upset", "hurt", "sad", "angry", "anger", "anxious", "worried", "nervous", "defensive", "touched",
    "emotional", "feel", "feeling", "sigh", "breath", "breathless", "gasp", "voice", "wobbly", "flustered",
    "stung", "gruff", "warm", "grateful", "happy",
]


def _speech_strings():
    for *_, d in all_directives():
        yield from (d.delivery, d.content_hint, d.stay)
        assert set(d.actor_output()) == {"ok", "delivery", "content_hint", "stay"}
    for p in PERSONAS.values():
        yield from p["delivery"].values()


def test_directives_describe_only_how_to_speak():
    for text in set(_speech_strings()):
        low = text.lower()
        for w in EMOTION_AND_ACTION_WORDS:
            assert not re.search(r"\b" + re.escape(w) + r"\b", low), (w, text)
        assert not re.search(r"\d", low), text
        for w in FORBIDDEN:
            assert not re.search(r"\b" + re.escape(w), low), (w, text)


def test_stay_line():
    d = D.direct("stoic_downplayer", "bad_news", 3)
    assert d.stay == "For your next three answers keep this way of speaking, then drift back to your usual way."
    assert "next answer" in D.direct("generic", "rude_or_rushed", 1).stay


def test_kind_categories_removed():
    assert "empathy" not in D.CATEGORIES and "reassurance" not in D.CATEGORIES
    assert set(D.CATEGORY_RULES) == set(D.CATEGORIES)
    assert {e for e, _ in D.CATEGORY_RULES.values()} == set(D.EMOTIONS)  # no dead emotion rows
