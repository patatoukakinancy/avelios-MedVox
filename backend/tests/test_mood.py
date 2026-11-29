"""Phase D mood (pure): classifier, reactions, decay, barge-in burst, note/speed rendering. No network.

Written from the Phase D spec (sections 4.1 and 5, items 1-19), not from the implementation.
Tests marked "extra" are edge cases beyond the spec's test plan.
"""
import re

import pytest

from app import director
from app.director import INTENSITY_STYLE, direct
from app.mood import (BARGE_DEDUP_S, BARGE_WINDOW_S, BASELINE_BODY, EMOTIONS, FADE, HOLD, NEGATIVE, NOTE_PREFIX,
                      NOTE_RULES, OPEN_CLAUSE, PERSONA_REACTIONS, SPEED, SPEED_MAX, SPEED_MIN, STATE_TRIGGERS,
                      TRIGGERS, Mood, MoodChange, classify)
from app.personas import persona_delivery
from tests.jargon import DIAGNOSTIC_JARGON

PERSONAS = ("stoic_downplayer", "anxious_talker", "generic")

# One representative student line per trigger (each must classify to that trigger).
SAMPLES = {
    "rushed": "Just answer yes or no.",
    "empathy": "I'm so sorry to hear about your husband.",
    "reassurance": "Don't worry, you're in the right place.",
    "apology": "Sorry to keep you waiting.",
    "worries": "What worries you most?",
    "loss": "When did Peter pass away?",
    "embarrassing": "Any problems with erections?",
    "closing": "Is there anything else you'd like to ask?",
}


def sc(change):
    """MoodChange -> (emotion, intensity, trigger) for compact asserts."""
    return None if change is None else (change.emotion, change.intensity, change.trigger)


# ---------- 1-9 classify ----------

@pytest.mark.parametrize("text,trigger", [
    ("I'm so sorry to hear about your husband.", "empathy"),          # 1 (also matches loss: empathy wins)
    ("Don't worry, you're in the right place", "reassurance"),        # 2
    ("Sorry to keep you waiting", "apology"),                         # 3
    ("What worries you most?", "worries"),                            # 4
    ("Any problems with erections?", "embarrassing"),                 # 5
    ("Is there anything else you'd like to ask?", "closing"),         # 6
    ("Just answer yes or no", "rushed"),                              # 7
    ("Just tell me, I understand", "rushed"),                         # 9 precedence: rushed before empathy
])
def test_classify(text, trigger):
    assert classify(text) == trigger


@pytest.mark.parametrize("text", ["Where is the pain?", "Do you smoke?", "Anything else about the pain?"])
def test_classify_neutral_questions(text):  # 8
    assert classify(text) is None


def test_samples_classify_as_labelled():  # extra: guards the sample table used below
    assert set(SAMPLES) == set(TRIGGERS)
    for trig, text in SAMPLES.items():
        assert classify(text) == trig, text


def test_classify_curly_apostrophe_and_case():  # extra: classify runs on normalize_student(text)
    assert classify("DON’T WORRY, you’re in the right place") == "reassurance"


def test_classify_empty_and_junk():  # extra
    assert classify("") is None and classify("???") is None


# ---------- 10-13 student reactions ----------

def test_stoic_worries():  # 10
    m = Mood("stoic_downplayer")
    assert m.on_student_text("What worries you?") == MoodChange("worried", 2, "student")
    assert m.version == 1
    assert m.speed() == 0.92
    n = m.note()
    assert n.startswith(NOTE_PREFIX) and "speak slower and quieter" in n and n.endswith(NOTE_RULES)


def test_anxious_softener_after_bad_news():  # 11
    m = Mood("anxious_talker")
    assert m.on_directive(direct("anxious_talker", "bad_news", 3)) == MoodChange("shocked", 3, "appraise")
    assert m.on_student_text("I'm sorry, that must be frightening") == MoodChange("shocked", 2, "student")
    assert m.state.opened_up is True
    n = m.note()
    assert OPEN_CLAUSE in n
    # softened delivery of an appraise mood uses the director format
    assert f"{persona_delivery('anxious_talker', 'shocked')}; {INTENSITY_STYLE[2]}" in n


def test_softener_at_intensity_one_switches_to_persona_reaction():  # 12
    m = Mood("stoic_downplayer")
    m.on_directive(direct("stoic_downplayer", "rude_or_rushed", 1))
    assert (m.state.emotion, m.state.intensity) == ("hurt", 1)
    assert m.on_student_text("I'm so sorry to hear that.") == MoodChange("relieved", 1, "student")
    assert m.state.opened_up is True


def test_weaker_non_softener_ignored_when_negative():  # 13
    m = Mood("stoic_downplayer")
    m.on_directive(direct("stoic_downplayer", "bad_news", 3))
    v = m.version
    assert m.on_student_text("Any problems with erections?") is None
    assert (m.state.emotion, m.state.intensity) == ("shocked", 3)
    assert m.version == v  # extra: nothing changed, no new note needed


def test_neutral_line_returns_none_and_keeps_version():  # extra
    m = Mood("anxious_talker")
    assert m.on_student_text("Where is the pain?") is None
    assert m.version == 0 and m.state.emotion == "neutral"


def test_same_trigger_twice_reports_change_once():  # extra: MoodChange only when (emotion, intensity) changed
    m = Mood("stoic_downplayer")
    assert m.on_student_text("What worries you?") is not None
    assert m.on_student_text("Are you worried about it?") is None
    assert (m.state.emotion, m.state.intensity) == ("worried", 2)


def test_stronger_non_softener_overrides_negative():  # extra: r.intensity >= current intensity applies
    m = Mood("stoic_downplayer")
    m.on_student_text("When did Peter pass away?")  # loss: worried 1
    assert sc(m.on_student_text("Any problems with erections?")) == ("embarrassed", 2, "student")


# ---------- 14-16 decay ----------

def test_decay_sequence_after_appraise():  # 14
    m = Mood("stoic_downplayer")
    m.on_directive(direct("stoic_downplayer", "bad_news", 3))
    v = m.version
    assert m.on_reply_done(True) is None
    assert m.on_reply_done(True) == MoodChange("shocked", 2, "decay")
    assert "; short phrases, with a pause before you answer" in m.note()
    assert m.on_reply_done(True) is None  # HOLD[2] == 2
    assert m.on_reply_done(True) == MoodChange("shocked", 1, "decay")
    assert m.on_reply_done(True) is None
    assert m.on_reply_done(True) == MoodChange("neutral", 0, "decay")
    assert m.note() == NOTE_PREFIX + BASELINE_BODY + " " + NOTE_RULES
    assert m.version == v  # decay does not bump version
    assert m.on_reply_done(True) is None  # extra: neutral stays quiet
    assert m.speed() == 1.0


def test_not_carried_never_changes_state_or_once():  # 15
    m = Mood("anxious_talker")
    m.on_barge_in(0.0)
    m.on_barge_in(5.0)
    before = (m.state.emotion, m.state.intensity, m.state.hold, m.state.delivery, m.state.once, m.version, m.note())
    for _ in range(5):
        assert m.on_reply_done(False) is None
    after = (m.state.emotion, m.state.intensity, m.state.hold, m.state.delivery, m.state.once, m.version, m.note())
    assert before == after and m.state.once


def test_embarrassed_is_topic_bound():  # 16
    m = Mood("stoic_downplayer")
    assert sc(m.on_student_text("Any problems with erections?")) == ("embarrassed", 2, "student")
    assert m.on_reply_done(True) == MoodChange("neutral", 0, "decay")


def test_student_mood_decay_fades_delivery_once():  # extra: non-appraise decay appends FADE once, never twice
    m = Mood("stoic_downplayer")
    m.on_student_text("What worries you?")  # worried 2, hold 2
    assert m.on_reply_done(True) is None
    assert m.on_reply_done(True) == MoodChange("worried", 1, "decay")
    assert m.note().count(FADE) == 1
    assert m.speed() == 0.96  # intensity 1: halfway to 1.0
    assert m.on_reply_done(True) is None
    assert m.on_reply_done(True) == MoodChange("neutral", 0, "decay")


# ---------- 17 barge-in ----------

def test_barge_burst_stoic():  # 17
    m = Mood("stoic_downplayer")
    assert m.on_barge_in(0.0) is None
    assert m.on_barge_in(0.5) is None  # dedup
    assert m.on_barge_in(5.0) == MoodChange("defensive", 1, "barge_in")
    assert "drier" in m.note()


def test_barge_burst_anxious_once_cleared_after_carried_reply():  # 17
    m = Mood("anxious_talker")
    m.on_barge_in(0.0)
    assert sc(m.on_barge_in(5.0)) == ("hurt", 1, "barge_in")
    assert "Sorry, I'm rambling" in m.note()
    m.on_reply_done(True)
    assert "Sorry, I'm rambling" not in m.note()


def test_barge_ins_outside_window():  # 17
    m = Mood("stoic_downplayer")
    assert m.on_barge_in(0.0) is None
    assert m.on_barge_in(31.0) is None


def test_barge_dedup_boundary_and_reset_after_burst():  # extra
    m = Mood("stoic_downplayer")
    m.on_barge_in(0.0)
    assert m.on_barge_in(BARGE_DEDUP_S + 0.01) is not None  # just past dedup counts
    # barge_times are cleared after a burst: one more barge-in is not a new burst
    assert m.on_barge_in(10.0) is None
    assert m.on_barge_in(BARGE_WINDOW_S - 1 + 10.0) is not None


# ---------- 18 opened_up ----------

def test_rushed_clears_opened_up():  # 18
    m = Mood("stoic_downplayer")
    m.on_student_text("I'm so sorry to hear about your husband.")
    assert m.state.opened_up is True and OPEN_CLAUSE in m.note()
    m.on_student_text("Just answer yes or no.")
    assert m.state.opened_up is False and OPEN_CLAUSE not in m.note()


@pytest.mark.parametrize("category", ["blame", "lecture", "rude_or_rushed"])
def test_defensive_or_hurt_directive_clears_opened_up(category):  # 18
    m = Mood("anxious_talker")
    m.on_student_text("I'm so sorry to hear about your husband.")
    assert m.state.opened_up is True
    m.on_directive(direct("anxious_talker", category, 2))
    assert m.state.opened_up is False and OPEN_CLAUSE not in m.note()


def test_shocked_directive_keeps_opened_up():  # extra: only defensive/hurt clear it
    m = Mood("anxious_talker")
    m.on_student_text("I'm so sorry to hear about your husband.")
    m.on_directive(direct("anxious_talker", "bad_news", 2))
    assert m.state.opened_up is True


def test_barge_burst_clears_opened_up():  # extra (spec 4.1 on_barge_in)
    m = Mood("stoic_downplayer")
    m.on_student_text("I'm so sorry to hear about your husband.")
    m.on_barge_in(0.0)
    m.on_barge_in(5.0)
    assert m.state.opened_up is False


def test_opened_up_change_alone_bumps_version_but_no_change():  # extra: rushed while strongly negative
    m = Mood("stoic_downplayer")
    m.on_student_text("I'm so sorry to hear about your husband.")  # relieved 1, opened_up
    m.on_student_text("What worries you?")                          # worried 2
    assert m.state.opened_up is True
    v = m.version
    assert m.on_student_text("Just answer yes or no.") is None    # defensive 1 < worried 2: ignored
    assert m.state.opened_up is False and m.version == v + 1


def test_directive_always_returns_change():  # extra: even if the same as current
    m = Mood("stoic_downplayer")
    d = direct("stoic_downplayer", "blame", 2)
    assert m.on_directive(d) == MoodChange("defensive", 2, "appraise")
    assert m.on_directive(d) == MoodChange("defensive", 2, "appraise")


# ---------- 19 safety ----------

BANNED_IN_DELIVERY = list(EMOTIONS) + ["anxious", "scared", "afraid", "upset", "sad", "feel"]
MEDICINES = ["atorvastatin", "statin", "metformin", "ramipril", "aspirin"]  # extra: names from the case files


def _banned_hits(text):
    return [w for w in BANNED_IN_DELIVERY if re.search(rf"\b{w}", text, re.IGNORECASE)]


def test_reaction_deliveries_never_name_a_feeling():  # 19
    for persona, table in PERSONA_REACTIONS.items():
        for trig, r in table.items():
            assert _banned_hits(r.delivery) == [], (persona, trig, r.delivery)
            assert _banned_hits(r.once) == [], (persona, trig, r.once)  # extra: the one-shot line too


def test_reaction_table_complete():  # extra
    assert set(PERSONAS) <= set(PERSONA_REACTIONS)
    for persona in PERSONAS:
        assert set(PERSONA_REACTIONS[persona]) == set(TRIGGERS) | {"barge_burst"}
        for r in PERSONA_REACTIONS[persona].values():
            assert r.emotion in EMOTIONS and r.emotion != "neutral" and r.intensity in HOLD


def _all_states(persona):
    """Drive a Mood through every reachable kind of state; yield (mood, change) after each step."""
    def fresh():
        return Mood(persona)

    for trig, text in SAMPLES.items():  # each trigger from neutral, then decay to neutral
        m = fresh()
        yield m, m.on_student_text(text)
        for _ in range(6):
            yield m, m.on_reply_done(True)
    for cat in director.CATEGORIES:
        for sev in (1, 2, 3):
            m = fresh()
            yield m, m.on_directive(direct(persona, cat, sev))
            for text in SAMPLES.values():
                yield m, m.on_student_text(text)
            for _ in range(8):
                yield m, m.on_reply_done(True)
    m = fresh()
    m.on_student_text(SAMPLES["empathy"])
    m.on_barge_in(0.0)
    yield m, m.on_barge_in(5.0)
    for _ in range(4):
        yield m, m.on_reply_done(True)


@pytest.mark.parametrize("persona", PERSONAS + ("x",))
def test_notes_and_speeds_safe(persona):  # 19
    for m, change in _all_states(persona):
        n = m.note()
        assert not re.search(r"\d", n), n
        low = n.lower()
        for w in DIAGNOSTIC_JARGON + MEDICINES:  # medicines: extra
            assert w not in low, (w, n)
        assert n.startswith(NOTE_PREFIX) and n.endswith(NOTE_RULES)
        assert SPEED_MIN <= m.speed() <= SPEED_MAX
        if change is not None:  # extra: changes stay inside the CONTRACT enums
            assert change.emotion in EMOTIONS and change.trigger in STATE_TRIGGERS
            assert 0 <= change.intensity <= 3 and (change.intensity == 0) == (change.emotion == "neutral")
        assert (m.state.intensity == 0) == (m.state.emotion == "neutral")


def test_speed_table_within_bounds():  # extra
    assert (SPEED_MIN, SPEED_MAX) == (0.85, 1.15)
    for persona, table in SPEED.items():
        for emotion, s in table.items():
            assert emotion in EMOTIONS and SPEED_MIN <= s <= SPEED_MAX, (persona, emotion, s)


def test_emotions_cover_director():  # 19
    assert set(EMOTIONS) >= set(director.EMOTIONS)
    assert EMOTIONS[0] == "neutral" and NEGATIVE <= set(EMOTIONS)
    assert STATE_TRIGGERS == ("appraise", "student", "barge_in", "decay")


def _trace(persona):
    out = []
    for m, change in _all_states(persona):
        out.append((sc(change), m.note(), m.speed(), m.version))
    return out


def test_unknown_persona_behaves_like_generic():  # 19
    assert _trace("x") == _trace("generic")


def test_initial_note_is_baseline():  # extra
    m = Mood("anxious_talker")
    assert m.note() == NOTE_PREFIX + BASELINE_BODY + " " + NOTE_RULES and m.speed() == 1.0 and m.version == 0
