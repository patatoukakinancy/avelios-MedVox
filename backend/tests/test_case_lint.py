"""Lint the case data itself, so the model never has to trim or guess.

- every locked fact has reveal_patterns (otherwise it can never be unlocked);
- a behavior-script leak keyword must not appear in that fact's own first_answer (the leak check would then
  flag the vague answer as a leak);
- patient_says / first_answer are short enough to say in one turn (<= 2 sentences, <= 25 words).
"""
import json
import sys
from pathlib import Path

import pytest

from app.cases import list_patient_ids, load_case
from app.prompt import is_locked

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import behavior_check as bc  # noqa: E402

MAX_SENTENCES = 2
MAX_WORDS = 25
PIDS = list_patient_ids()
SCRIPTS = sorted(bc.SCRIPTS_DIR.glob("*.json"))


@pytest.mark.parametrize("pid", PIDS)
def test_every_locked_fact_has_patterns(pid):
    missing = [f.id for f in load_case(pid).clinical_background.facts if is_locked(f) and not f.reveal_patterns]
    assert missing == []


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_leak_keywords_not_in_first_answer(path):
    script = json.loads(path.read_text(encoding="utf-8"))
    facts = {f.id: f for f in load_case(bc.script_patient_id(path.stem, script)).clinical_background.facts}
    bad = {}
    for fid in script.get("keywords", {}):
        fa = facts[fid].first_answer if fid in facts else None
        hits = bc.keyword_hits(fa, bc.fact_keywords(script, fid)[0]) if fa else []
        if hits:
            bad[fid] = hits
    assert bad == {}


@pytest.mark.parametrize("pid", PIDS)
@pytest.mark.parametrize("field", ["patient_says", "first_answer"])
def test_lines_fit_one_turn(pid, field):
    long = {}
    for f in load_case(pid).clinical_background.facts:
        text = getattr(f, field)
        if not text:
            continue
        n_s, n_w = len(bc.sentences(text)), len(bc.WORD_RE.findall(text.lower()))
        if n_s > MAX_SENTENCES or n_w > MAX_WORDS:
            long[f.id] = f"{n_s} sentences, {n_w} words"
    assert long == {}
