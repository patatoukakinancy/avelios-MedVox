"""Offline unit tests for scripts/reveal_report.py (fabricated log + transcripts, no network)."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import reveal_report as rr  # noqa: E402

LOG = """\
2026-11-28 18:53:08,160 INFO medvox.session: session aaaaaaaaaaaa upstream ready mode=text reasoning=True tools=[appraise,reveal_fact] locked=11
2026-11-28 18:53:08,162 INFO medvox.session: session aaaaaaaaaaaa text.send chars=20
2026-11-28 18:53:10,000 INFO medvox.session: session aaaaaaaaaaaa turn=1 ttfa_ms=None ttft_ms=900 cancelled=None status=completed
2026-11-28 18:53:10,100 INFO medvox.session: session aaaaaaaaaaaa text.send chars=13
2026-11-28 18:53:11,000 WARNING medvox.session: session aaaaaaaaaaaa tool call with preamble
2026-11-28 18:53:11,001 INFO medvox.session: session aaaaaaaaaaaa reveal fact_id=smoking ok=True repeat=False tool_ms=500
2026-11-28 18:53:12,000 INFO medvox.session: session aaaaaaaaaaaa turn=2 ttfa_ms=None ttft_ms=800 cancelled=None status=completed
2026-11-28 18:53:12,100 INFO medvox.session: session aaaaaaaaaaaa text.send chars=40
2026-11-28 18:53:13,000 INFO medvox.session: session aaaaaaaaaaaa reveal fact_id=smoking ok=True repeat=True tool_ms=400
2026-11-28 18:53:13,001 INFO medvox.session: session aaaaaaaaaaaa appraise category=lecture severity=1 emotion=defensive intensity=1 tool_ms=400
2026-11-28 18:53:13,002 INFO medvox.session: session aaaaaaaaaaaa reveal fact_id=- ok=False repeat=False tool_ms=400 reason=bad_id
2026-11-28 18:53:14,000 INFO medvox.session: session aaaaaaaaaaaa turn=3 ttfa_ms=None ttft_ms=2500 cancelled=None status=completed
2026-11-28 18:53:14,500 INFO medvox.session: session aaaaaaaaaaaa ended reason=client turns=3 secs=6.3
2026-11-28 18:54:00,000 INFO medvox.session: session bbbbbbbbbbbb upstream ready mode=text reasoning=True tools=[appraise] locked=0
2026-11-28 18:54:00,100 INFO medvox.session: session bbbbbbbbbbbb text.send chars=5
2026-11-28 18:54:01,000 WARNING medvox.session: session bbbbbbbbbbbb response failed code=x reason=x
2026-11-28 18:54:02,000 INFO medvox.session: session bbbbbbbbbbbb ended reason=client turns=1 secs=2.0
"""

TRANSCRIPT = """# Behavior check: case_01

## Turn 1
**Student:** Hello there.

**Patient:** Indigestion, probably.

## Turn 2
**Student:** Do you smoke?

**Patient:** Let me think. About fifteen a day.

## Turn 3
**Student:** How many a day, and you should stop.

**Patient:** Fifteen. Since twenty.

## Results

```
check                          turn  result  detail
------------------------------------------------------------------------------
length (<= 2 sentences)        all   PASS
narrated-feeling               all   FAIL    turn 2: x
leak: smoking                  2     FAIL    leaked: ['fifteen']
unlock: smoking                3     PASS    matched: ['fifteen']
shorter-reply                  3     WARN    12 words
```
"""


def make(tmp_path):
    bdir = tmp_path / "behavior"
    bdir.mkdir()
    (bdir / "case_01_20261128_185315_run1.md").write_text(TRANSCRIPT, encoding="utf-8")
    (bdir / "case_02_20261128_175000.md").write_text(TRANSCRIPT, encoding="utf-8")  # far away: must not pair
    sessions = rr.parse_log(LOG)
    rr.pair(sessions, list(bdir.glob("*.md")))
    return sessions


def test_parse_log_turns_tools_preamble(tmp_path):
    a, b = make(tmp_path)
    assert a.sid == "aaaaaaaaaaaa" and len(a.turns) == 3
    assert a.turns[0].tools == [] and a.turns[0].ttft == "900"
    assert a.turns[1].preamble is True and a.turns[1].tools == ["reveal:smoking"]
    assert a.turns[2].tools == ["reveal:smoking(rep)", "appraise:lecture", "reveal:-(FAIL)"]
    assert b.turns[0].failed_response is True


def test_pairing_by_time(tmp_path):
    a, b = make(tmp_path)
    assert a.transcript is not None and a.transcript.name == "case_01_20261128_185315_run1.md"
    assert b.transcript is None  # no transcript within the window after it ended


def test_since_filter():
    assert [s.sid for s in rr.parse_log(LOG, rr.datetime(2026, 11, 28, 18, 53, 30))] == ["bbbbbbbbbbbb"]


def test_report_content(tmp_path):
    report = rr.build_report(make(tmp_path))
    assert "=== case_01  session aaaaaaaaaaaa" in report
    assert "global: narrated-feeling=FAIL" in report
    assert "leak: smoking=FAIL" in report and "shorter-reply=WARN" in report
    assert "case_01              smoking                    2" in report
    assert "x1   Do you smoke?" in report
    assert ("turns=4  tool_turns=2  preamble_turns=1  reveal_calls=3  reveal_failed=1  appraise_calls=1  "
            "failed_responses=1") in report
    assert "sessions without a transcript: ['bbbbbbbbbbbb']" in report
    line2 = next(ln for ln in report.splitlines() if ln.strip().startswith("2 ") and "Do you smoke?" in ln)
    assert "YES" in line2


def test_script_name_and_time():
    p = Path("case_01_emotion_20261128_185749_run3.md")
    assert rr.script_name(p) == "case_01_emotion"
    assert rr.transcript_time(p) == rr.datetime(2026, 11, 28, 18, 57, 49)
    assert rr.transcript_time(Path("notes.md")) is None
