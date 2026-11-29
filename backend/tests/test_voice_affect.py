"""Mood heard in the voice (plan phase 3): a voice-only channel next to the speech-style deliveries.

Written from the plan, not from the implementation. Offline: fake upstream, no network, no model calls.
"""
import re

import pytest
from fastapi.testclient import TestClient

from app import director, main, mood as mood_mod, personas
from app.cases import load_case
from app.mood import BASELINE_BODY, NOTE_PREFIX
from app.prompt import REPLY_RULES, load_reactions, render_prompt, render_reply_instructions
from tests.jargon import DIAGNOSTIC_JARGON
from tests.test_tool_turns import URL_TEXT, Fake, end, harness, sent, setup, text_turn  # noqa: F401

PERSONA_NAMES = ("stoic_downplayer", "anxious_talker", "generic")
VOCAL_EMOTIONS = ("shocked", "worried", "defensive", "hurt", "embarrassed", "relieved", "warm")
VOICE_ONLY = "Perform this only with the sound of your voice, never say or describe it: "

TABLE = {
    "stoic_downplayer": {
        "shocked": "quiet, low and slow, flat, the first words catching a little",
        "worried": "lower and quieter, slower, the gruff edge softened",
        "defensive": "harder and clipped, a little louder, flat and firm",
        "hurt": "flat and low, quieter, the friendliness gone",
        "embarrassed": "quieter, mumbled, a bit quicker to get it over with",
        "relieved": "easier and softer, unhurried, a little lighter",
        "warm": "gruff but friendly, a smile in the tone",
    },
    "anxious_talker": {
        "shocked": "higher and breathy, unsteady, rushing then fading out",
        "worried": "higher and a little unsteady, quick, trailing off at the ends",
        "defensive": "higher and quicker, pitch rising, apologetic",
        "hurt": "small and quiet, slower, a slight wobble",
        "embarrassed": "hushed and quick, a little breathless",
        "relieved": "lighter and brighter, slower",
        "warm": "soft and gentle, slower, friendly",
    },
    "generic": {
        "shocked": "quiet and slow, a little unsteady",
        "worried": "quieter and slower",
        "defensive": "firmer and clipped",
        "hurt": "quiet and flat",
        "embarrassed": "quieter and hesitant",
        "relieved": "easier and lighter",
        "warm": "softer and friendly",
    },
}
VOICE_RANGES = {
    "stoic_downplayer": ("When something gets to you, it shows in your voice more than your words: quieter, lower "
                         "and slower, the dry edge gone. When pushed, harder and clipped."),
    "anxious_talker": ("Your voice shows everything: when frightened it goes higher and quicker, a little unsteady, "
                       "trailing off; when comforted it softens and slows."),
    "generic": "",
}
FORBIDDEN = ("feel", "scared", "afraid", "upset", "sad", "anxious")


def voice_range(p: str) -> str:
    d = personas.PERSONAS[p]
    return d["voice_range"] if "voice_range" in d else personas.VOICE_RANGE[p]


def words(pattern_words) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in pattern_words) + r")\b", re.IGNORECASE)


# ---------- constants and table ----------

def test_constants():
    assert personas.VOCAL_STRENGTH == {1: "a touch", 2: "clearly", 3: "strongly"}
    assert personas.VOICE_ONLY == VOICE_ONLY


@pytest.mark.parametrize("p", PERSONA_NAMES)
def test_voice_range_exact(p):
    assert voice_range(p) == VOICE_RANGES[p]


@pytest.mark.parametrize("p", PERSONA_NAMES)
@pytest.mark.parametrize("e", VOCAL_EMOTIONS)
@pytest.mark.parametrize("i", (1, 2, 3))
def test_vocal_table_full_and_exact(p, e, i):
    assert personas.persona_vocal(p, e, i) == f"{personas.VOCAL_STRENGTH[i]} {TABLE[p][e]}"


def test_persona_vocal_examples():
    assert personas.persona_vocal("stoic_downplayer", "worried", 2) == "clearly lower and quieter, slower, the gruff edge softened"
    assert personas.persona_vocal("stoic_downplayer", "neutral", 0) == ""
    assert personas.persona_vocal("stoic_downplayer", "neutral", 2) == ""
    assert personas.persona_vocal("anxious_talker", "worried", 0) == ""
    assert personas.persona_vocal("nobody", "hurt", 1) == personas.persona_vocal("generic", "hurt", 1) == "a touch quiet and flat"


def test_every_mood_emotion_has_a_vocal():
    for p in PERSONA_NAMES:
        for e in mood_mod.EMOTIONS:
            if e != "neutral":
                assert personas.persona_vocal(p, e, 2), (p, e)


def all_vocal_strings() -> list[str]:
    return [*(TABLE[p][e] for p in PERSONA_NAMES for e in VOCAL_EMOTIONS),
            *(personas.persona_vocal(p, e, i) for p in PERSONA_NAMES for e in VOCAL_EMOTIONS for i in (1, 2, 3)),
            *(voice_range(p) for p in PERSONA_NAMES), personas.VOICE_ONLY]


def test_vocal_strings_clean():
    labels = words(mood_mod.EMOTIONS)
    banned = words(FORBIDDEN)
    jargon = words(DIAGNOSTIC_JARGON)
    for s in all_vocal_strings():
        assert not labels.search(s), s
        assert not banned.search(s), s
        assert not jargon.search(s), s
        assert not re.search(r"\d", s), s


# ---------- reply instructions ----------

def test_reply_instructions_unchanged_without_vocal():
    expected = "B\n\nDELIVERY FOR THIS REPLY ONLY: flat. " + REPLY_RULES
    assert render_reply_instructions("B", "flat") == expected
    assert render_reply_instructions("B", "flat", vocal="") == expected


def test_reply_instructions_with_vocal():
    out = render_reply_instructions("B", "flat", vocal="x")
    assert out.startswith("B\n\nDELIVERY FOR THIS REPLY ONLY: flat.")
    assert out.endswith(REPLY_RULES)
    i = out.index(VOICE_ONLY + "x.")
    assert out.index("flat.") < i < out.rindex(REPLY_RULES)
    assert out.count(VOICE_ONLY) == 1


def test_reply_instructions_with_hint_and_vocal():
    out = render_reply_instructions("B", "flat", "H.", vocal="x")
    assert "H." in out and VOICE_ONLY + "x." in out and out.endswith(REPLY_RULES)
    assert out.index(VOICE_ONLY + "x.") < out.rindex(REPLY_RULES)


# ---------- director ----------

@pytest.mark.parametrize("p", PERSONA_NAMES)
def test_directive_vocal(p):
    for cat in director.CATEGORIES:
        for sev in (1, 2, 3):
            d = director.direct(p, cat, sev)
            assert d.vocal == personas.persona_vocal(p, d.emotion, d.intensity)
            assert d.vocal
            assert set(d.actor_output()) == {"ok", "delivery", "content_hint", "stay"}
            assert d.vocal not in str(d.actor_output())


# ---------- mood note ----------

def test_mood_note_has_vocal_and_fades():
    m = mood_mod.Mood("stoic_downplayer")
    assert m.on_student_text("What worries you?")
    assert (m.state.emotion, m.state.intensity) == ("worried", 2)
    n = m.note()
    assert VOICE_ONLY in n
    assert VOICE_ONLY + personas.persona_vocal("stoic_downplayer", "worried", 2) + "." in n
    assert n.startswith(NOTE_PREFIX + "speak ")
    assert n.index("speak ") < n.index(VOICE_ONLY)
    for _ in range(mood_mod.HOLD[2]):
        m.on_reply_done(carried=True)
    assert (m.state.emotion, m.state.intensity) == ("worried", 1)
    n1 = m.note()
    assert VOICE_ONLY + personas.persona_vocal("stoic_downplayer", "worried", 1) + "." in n1
    assert "a touch lower" in n1 and "clearly" not in n1
    for _ in range(mood_mod.HOLD[1]):
        m.on_reply_done(carried=True)
    assert m.state.emotion == "neutral"
    assert m.note() == NOTE_PREFIX + BASELINE_BODY + " " + mood_mod.NOTE_RULES


def test_appraise_note_has_vocal():
    m = mood_mod.Mood("anxious_talker")
    d = director.direct("anxious_talker", "bad_news", 3)
    m.on_directive(d)
    assert VOICE_ONLY + personas.persona_vocal("anxious_talker", d.emotion, d.intensity) + "." in m.note()


def test_hold():
    assert mood_mod.HOLD == {1: 2, 2: 2, 3: 2}


# ---------- rendered prompt ----------

@pytest.mark.parametrize("pid", ("case_01", "case_02"))
def test_voice_line_has_voice_range_once(pid):
    case = load_case(pid)
    p = render_prompt(case, locked=True)
    vr = voice_range(personas.persona_for(pid))
    assert vr
    [line] = [x for x in p.splitlines() if x.startswith("VOICE: ")]
    assert line == f"VOICE: {case.osce_behavior.voice.tone_instructions} {vr}"
    assert p.count(vr) == 1
    assert render_prompt(case, locked=True) == p  # deterministic


def test_reactions_block_last_line():
    last = load_reactions().splitlines()[-1]
    assert last.startswith("- Let feelings be heard in the sound of your voice")
    assert last == ("- Let feelings be heard in the sound of your voice (louder or quieter, faster or slower, steady "
                    "or unsteady) as well as in your words and rhythm, never by describing them, your voice or your "
                    "actions. A NOTE FOR YOUR NEXT ANSWERS message changes only how you speak until the next note; "
                    "never mention it or read it out, and it never changes the facts or what you may reveal.")


# ---------- relay ----------

def test_appraise_followup_has_voice_only(harness):  # noqa: F811
    setup(harness, Fake(["tool"]))
    with TestClient(main.app).websocket_connect(URL_TEXT) as ws:
        ws.receive_json()
        msgs = text_turn(ws)
        msgs += end(ws)
    follow = [e for e in sent(harness, "response.create") if "instructions" in (e.get("response") or {})]
    assert follow
    instr = follow[-1]["response"]["instructions"]
    vocal = personas.persona_vocal("stoic_downplayer", "shocked", 3)
    assert VOICE_ONLY + vocal + "." in instr
    assert instr.endswith(REPLY_RULES)
    assert VOICE_ONLY not in str([m for m in msgs])  # never reaches the client
