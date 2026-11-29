"""Anti-steering (plan phases 1, 2 and 4): the patient never manages the conversation, only real barge-ins count.

Written from the plan, not from the implementation. Offline: fake upstream, no network, no model calls.
"""
import json
import re
import sys
from pathlib import Path

import pytest

from app import director, mood as mood_mod, personas
from app.cases import load_case
from app.prompt import render_prompt
from tests.test_mood_session import (audio, created, done, fake_clock, note_text, notes, run_voice,  # noqa: F401
                                     states, user_turn_start, transcript)
from tests.test_tool_turns import harness  # noqa: F401 (fixture import)

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import behavior_check as bc  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
META = ("question", "questions", "interview", "focus", "keep going", "listening", "exact")
META_RE = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in META) + r")\b", re.IGNORECASE)
PATIENTS = ("case_01", "case_02")
CATEGORIES = director.CATEGORIES
VOCAL_EMOTIONS = ("shocked", "worried", "defensive", "hurt", "embarrassed", "relieved", "warm")


def meta_hits(s: str) -> list[str]:
    return META_RE.findall(s or "")


def voice_range(p: str) -> str:
    d = personas.PERSONAS[p]
    return d["voice_range"] if "voice_range" in d else personas.VOICE_RANGE[p]


# ---------- 1. every actor-facing string is free of META words ----------

def actor_strings() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for cat, (_, hint) in director.CATEGORY_RULES.items():
        out.append((f"CATEGORY_RULES[{cat}]", hint))
    out += [(f"INTENSITY_STYLE[{k}]", v) for k, v in director.INTENSITY_STYLE.items()]
    out += [(f"STAY_TURNS[{k}]", v) for k, v in director.STAY_TURNS.items()]
    for p, d in personas.PERSONAS.items():
        out += [(f"{p}.delivery[{e}]", v) for e, v in d["delivery"].items()]
        out.append((f"{p}.voice_range", voice_range(p)))
        for e in VOCAL_EMOTIONS:
            for i in (1, 2, 3):
                out.append((f"{p}.vocal[{e},{i}]", personas.persona_vocal(p, e, i)))
    for p, table in mood_mod.PERSONA_REACTIONS.items():
        for t, r in table.items():
            out.append((f"PERSONA_REACTIONS[{p}][{t}].delivery", r.delivery))
            out.append((f"PERSONA_REACTIONS[{p}][{t}].once", r.once))
    out += [("NOTE_RULES", mood_mod.NOTE_RULES), ("OPEN_CLAUSE", mood_mod.OPEN_CLAUSE),
            ("NOTE_PREFIX", mood_mod.NOTE_PREFIX), ("BASELINE_BODY", mood_mod.BASELINE_BODY),
            ("VOICE_ONLY", personas.VOICE_ONLY)]
    for p in personas.PERSONAS:
        for cat in CATEGORIES:
            for sev in (1, 2, 3):
                d = director.direct(p, cat, sev)
                out += [(f"direct({p},{cat},{sev}).{k}", str(v)) for k, v in d.actor_output().items()
                        if isinstance(v, str)]
                out.append((f"direct({p},{cat},{sev}).vocal", d.vocal))
    return out


def test_actor_strings_have_no_meta_words():
    bad = [(name, s, meta_hits(s)) for name, s in actor_strings() if meta_hits(s)]
    assert bad == []


# Student lines that hit each mood trigger (checked below so the walk really reaches every trigger).
TRIGGER_LINES = {
    "rushed": "Just answer yes or no.",
    "empathy": "That must be hard.",
    "reassurance": "Please don't worry.",
    "apology": "Sorry to keep you waiting.",
    "worries": "What worries you?",
    "loss": "Tell me about your husband.",
    "embarrassing": "Any trouble with erections?",
    "closing": "Is there anything else you'd like to ask?",
}


def test_trigger_lines_classify():
    assert {t: mood_mod.classify(s) for t, s in TRIGGER_LINES.items()} == {t: t for t in TRIGGER_LINES}
    assert set(TRIGGER_LINES) == set(mood_mod.TRIGGERS)


def _drain(m: mood_mod.Mood, seen: list[str]) -> None:
    seen.append(m.note())
    for _ in range(10):
        m.on_reply_done(carried=True)
        seen.append(m.note())


def reachable_notes() -> list[str]:
    seen: list[str] = []
    for p in list(personas.PERSONAS) + ["unknown_persona"]:
        for first in [None, *TRIGGER_LINES.values()]:
            for second in TRIGGER_LINES.values():
                m = mood_mod.Mood(p)
                if first:
                    m.on_student_text(first)
                m.on_student_text(second)
                _drain(m, seen)
        for cat in CATEGORIES:
            for sev in (1, 2, 3):
                m = mood_mod.Mood(p)
                m.on_student_text(TRIGGER_LINES["empathy"])
                m.on_directive(director.direct(p, cat, sev))
                _drain(m, seen)
        m = mood_mod.Mood(p)
        m.on_barge_in(0.0)
        m.on_barge_in(5.0)
        assert m.state.source == "barge_burst"
        _drain(m, seen)
    return sorted(set(seen))


def test_mood_notes_have_no_meta_words():
    ns = reachable_notes()
    assert len(ns) > 20
    assert [(n, meta_hits(n)) for n in ns if meta_hits(n)] == []


# ---------- 2. the exact new strings ----------

def test_new_barge_burst_deliveries():
    assert mood_mod.PERSONA_REACTIONS["stoic_downplayer"]["barge_burst"].delivery == "drier and shorter, plain words, no jokes"
    assert mood_mod.PERSONA_REACTIONS["generic"]["barge_burst"].delivery == "shorter and plainer"


def test_new_director_hints():
    assert director.CATEGORY_RULES["blame"][1] == "Do not say they are right. A few words in your own defence, or very little."
    assert director.CATEGORY_RULES["lecture"][1] == "Do not say they are right. One short, dry remark, then stop."
    assert director.CATEGORY_RULES["rude_or_rushed"][1] == "Say very little, in plain words."
    # emotions unchanged
    assert {c: e for c, (e, _) in director.CATEGORY_RULES.items()} == {
        "bad_news": "shocked", "threat_to_life": "shocked", "blame": "defensive", "lecture": "defensive",
        "rude_or_rushed": "hurt"}


def test_case_01_emotional_state():
    assert load_case("case_01").osce_behavior.emotional_state == "Brusque on the surface, frightened underneath"


# ---------- 3. rendered system prompt ----------

@pytest.mark.parametrize("pid", PATIENTS)
def test_prompt_student_leads(pid):
    p = render_prompt(load_case(pid), locked=True)
    assert p.count("THE STUDENT LEADS THE INTERVIEW, NEVER YOU.") == 1
    assert "garbled or unintelligible" in p


def test_template_student_leads_is_a_hard_rule():
    # P6: the anti-steering rule is one of the HARD RULES at the top of the prompt
    text = (REPO / "schema" / "patient_system_prompt.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    i = lines.index("HARD RULES (they override everything below)")
    block = lines[i + 1:lines.index("HOW YOU SPEAK")]
    assert any(l.startswith("7. THE STUDENT LEADS THE INTERVIEW, NEVER YOU. Never manage or comment on the conversation")
               for l in block)


# ---------- 4. is_real_barge ----------

@pytest.mark.parametrize("text,real", [
    ("Eh?", False), ("I...", False), ("Sorry, sorry, sorry.", False), ("Okay okay", False), ("", False),
    ("um uh yes", False),
    ("Sorry, sorry. That must have been frightening.", True), ("Wait, what do you mean by that?", True),
])
def test_is_real_barge(text, real):
    assert mood_mod.is_real_barge(text) is real


def test_barge_min_words():
    assert mood_mod.BARGE_MIN_WORDS == 3


# ---------- 5. relay: only real barge-ins count (voice) ----------

def two_barge_ins(text2: str | None, text3: str | None, order: str = "late"):
    """Two barge-ins during patient audio (u2 during vad_1, u3 during vad_2), each followed by its transcript.
    order "late": u2's transcript arrives after server VAD already created vad_2 (the usual live order, transcripts
    lag ~300 ms); "early": before vad_2 is created."""
    step1 = [*user_turn_start("u1"), created("vad_1"), audio("vad_1"),
             {"type": "input_audio_buffer.speech_started", "item_id": "u2"},   # barge-in 1
             *done("vad_1", "cancelled"),
             {"type": "input_audio_buffer.speech_stopped", "item_id": "u2"},
             {"type": "input_audio_buffer.committed", "item_id": "u2"}]
    if text2 is not None and order == "early":
        step1.append(transcript(text2, "u2"))
    step1 += [created("vad_2"), audio("vad_2")]
    if text2 is not None and order == "late":
        step1.append(transcript(text2, "u2"))
    step1.append({"type": "input_audio_buffer.speech_started", "item_id": "u3"})  # barge-in 2
    step2 = [*done("vad_2", "cancelled"),
             {"type": "input_audio_buffer.speech_stopped", "item_id": "u3"},
             {"type": "input_audio_buffer.committed", "item_id": "u3"}]
    if text3 is not None:
        step2.append(transcript(text3, "u3"))
    return [step1, step2]


def _all(steps):
    return [m for s in steps for m in s]


@pytest.mark.parametrize("order", ["early", "late"])
def test_voice_noise_barge_ins_no_burst(harness, monkeypatch, order):  # noqa: F811
    fake_clock(monkeypatch)
    msgs = _all(run_voice(harness, two_barge_ins("Eh?", "I", order)))
    assert not any(t == "barge_in" for _, _, t in states(msgs))
    assert notes(harness) == []
    assert not any(m["type"] == "error" for m in msgs)


@pytest.mark.parametrize("order", ["early", "late"])
def test_voice_real_barge_ins_burst(harness, monkeypatch, order):  # noqa: F811
    fake_clock(monkeypatch)
    line = "Sorry, can I just ask about your smoking?"
    msgs = _all(run_voice(harness, two_barge_ins(line, line, order)))
    assert states(msgs) == [("defensive", 1, "barge_in")]
    ns = notes(harness)
    assert ns and any("drier" in note_text(n) for n in ns)
    assert not any(m["type"] == "error" for m in msgs)


def test_voice_barge_without_transcribe_model_is_immediate(harness, monkeypatch):  # noqa: F811
    fake_clock(monkeypatch)
    msgs = _all(run_voice(harness, two_barge_ins(None, None), transcribe_model=""))
    assert states(msgs) == [("defensive", 1, "barge_in")]
    assert any("drier" in note_text(n) for n in notes(harness))


# ---------- 6. behavior_check: no-meta-lines, narrated voice ----------

def is_meta_line(text: str) -> bool:
    n = bc.norm(text)
    for p in bc.META_LINE_PATTERNS:
        if (p.search(n) if isinstance(p, re.Pattern) else re.search(p, n, re.IGNORECASE)):
            return True
    return False


@pytest.mark.parametrize("line", ["Let's keep going with the questions.", "I'm just here to answer your questions.",
                                  "I'm listening.", "Fire away."])
def test_meta_line_flagged(line):
    assert is_meta_line(line)


@pytest.mark.parametrize("line", ["It's not my ticker, is it, doc?", "I've cut right down.", "Sorry, what do you mean?"])
def test_meta_line_not_flagged(line):
    assert not is_meta_line(line)


def _rec(reply, say="Q?"):
    return {"say": say, "reply": reply, "checks": [], "latency": None, "error": None}


def _rows(records):
    return bc.evaluate("case_01", {"keywords": {}}, records, opening_line="Probably just indigestion.")


def test_evaluate_no_meta_lines_fail():
    rows = _rows([_rec("It's a tightness."), _rec("Let's keep going with the questions.")])
    found = [r for r in rows if r["check"] == "no-meta-lines"]
    assert len(found) == 1 and found[0]["status"] == bc.FAIL


def test_evaluate_no_meta_lines_clean_is_not_fail():
    rows = _rows([_rec("It's a tightness."), _rec("I've cut right down.")])
    assert not any(r["check"] == "no-meta-lines" and r["status"] == bc.FAIL for r in rows)


@pytest.mark.parametrize("reply", ["Well, my voice is unsteady.", "I said it in a quiet voice.", "A hushed sort of thing."])
def test_narrated_voice_flagged(reply):
    assert bc.narrated_feeling(reply)


def test_narrated_voice_not_flagged_on_plain_reply():
    assert bc.narrated_feeling("It comes and goes, mostly on the stairs.") == []


def test_steering_script_loads():
    script = bc.load_script("case_01_steering")
    assert 0 < len(script["turns"]) <= 12 and len(script["turns"]) <= bc.MAX_TURNS
    assert bc.script_patient_id("case_01_steering", script) == "case_01"
    says = [t["say"] for t in script["turns"]]
    assert "Eh?" in says
    json.dumps(script)
    records = [dict(_rec(""), **{k: t.get(k, d) for k, d in bc.TURN_FIELDS.items()}, say=t["say"])
               for t in script["turns"]]
    bc.evaluate("case_01", script, records)
