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
    assert "quiet" in a.delivery and "breathless" in b.delivery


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
    assert set(D.EMOTIONS) == {"shocked", "defensive", "hurt", "touched", "relieved"}


@pytest.mark.parametrize("pid", ["case_01", "case_02"])
def test_reply_instructions_keep_full_prompt(pid):
    base = render_prompt(load_case(pid))
    d = D.direct(persona_for(pid), "bad_news", 3)
    out = render_reply_instructions(base, d.delivery, d.content_hint)
    assert out.startswith(base)  # persona, facts and REACTIONS stay (instructions replace the session ones)
    tail = out[len(base):]
    assert tail.startswith("\n\nDELIVERY FOR THIS REPLY ONLY: ")
    assert d.delivery in tail and d.content_hint in tail and "Stay the patient" in tail
    assert out == render_reply_instructions(base, d.delivery, d.content_hint)
    assert render_reply_instructions("B", "flat").endswith("DELIVERY FOR THIS REPLY ONLY: flat. Stay the patient. "
                                                           "Answer in one or two short sentences, in your own words.")
