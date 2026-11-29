"""Behavior check against the LIVE relay (text mode). Costs real tokens: ~10 turns per patient per run.

  python scripts/behavior_check.py --patient case_01 [--patient case_02_emotion] [--runs N] [--url ws://127.0.0.1:8000]

Plays backend/scripts/behavior_scripts/<patient>.json (N sessions in a row) against the script's "patient_id"
(default: the script name), saves one transcript per run to
backend/logs/behavior/<patient>_<timestamp>.md and prints a PASS/WARN/FAIL table (plus an aggregate table when N > 1).
Checks are plain substring/regex, no extra model calls, and never assert exact wording:
read the transcript and judge borderline results yourself.

Script file format (all optional fields may be left out):
  "keywords": {fact_id: [kw, ...]  |  {"keywords": [kw, ...], "unlock_also": [kw, ...]}}
      leak check uses "keywords"; unlock check uses "keywords" + "unlock_also".
      A number word in a keyword also matches its digit form ("fifteen" matches "15").
  "turns": [{"say": str,
             "checks": [{"type": opening|leak|unlock|diagnosis, "fact": id, "severity": "warn"}],
             "expect_any": [kw, ...],          # check "direct-disclosure": FAIL if none appears
             "expect_any_severity": "warn",    # ...WARN instead of FAIL (row is then named "reaction-marker")
             "forbid_any": [kw, ...],          # check "answered-jargon": FAIL if any appears in the reply
             "forbidden_phrases": [str, ...],  # check "forbidden-phrase": FAIL if any appears
             "subject": fact_id | [fact_id],   # extra subject facts for "self-contradiction"
             "trigger": "bad_news",            # check "persistence" on the next 2 replies: WARN unless
                                               #   a WORRY_LEXICON word appears
             "max_words_ratio": 0.7,           # check "shorter-reply": WARN if this reply has more words
                                               #   than ratio * median of all earlier replies
             "repeat_of": turn_number}]        # check "not-repeat": FAIL if token-set (Jaccard) similarity
                                               #   to that earlier turn's reply is >= REPEAT_MAX_SIMILARITY
  "self-contradiction" runs on every turn that has an unlock check (or a "subject").
  "no-stage-directions" runs on every reply: FAIL on "(", "[", "*" or the words "sighs" / "pause" (spoken stage words).
  "no-parroting" (global): FAIL if a PARROT_PATTERNS phrase appears in >= PARROT_MAX_REPLIES replies.
  "no-meta-lines" (global): FAIL if a META_LINE_PATTERNS match appears in any reply (the patient managing the
      interview: "let's keep going", "I'm here to answer your questions", "I'm listening").
  Director (actor + appraise tool):
    turn field "expect_tool": true | false | "any"  -> check "director": the relay sent a
        patient_state (trigger "appraise") during that turn, i.e. the actor called appraise with valid
        arguments. true/false: FAIL on mismatch; "any": informational PASS row (detail says called or not).
    "persona-break" (global): FAIL if a PERSONA_BREAK_PHRASES phrase appears in any reply.
    "narrated-feeling" (global): FAIL if a NARRATED_FEELING_PATTERNS match appears in any reply
        ("I'm shocked and shaking", "laughing a little", "my voice"; "That's a shock." is fine).
    Both rows are always shown (PASS or FAIL) when any turn uses expect_tool; otherwise only on FAIL.
"""
import argparse
import asyncio
import itertools
import json
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from websockets.asyncio.client import connect  # noqa: E402
from websockets.exceptions import WebSocketException  # noqa: E402

from app.cases import load_case  # noqa: E402
from tests.jargon import DIAGNOSTIC_JARGON  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent / "behavior_scripts"
OUT_DIR = BACKEND_DIR / "logs" / "behavior"
MAX_TURNS = 12  # cost guard
TURN_TIMEOUT = 45
MAX_SENTENCES = 2
SHORT_FRAGMENT_WORDS = 2  # a "?"/"!" fragment of this many words or fewer is not a sentence ("Pain?")
OPENING_MIN_OVERLAP = 0.4
BUSY_RETRIES = 5
STOPWORDS = {
    "the", "and", "this", "that", "with", "for", "you", "your", "are", "was", "have", "has", "had", "but",
    "not", "here", "there", "them", "they", "from", "about", "would", "could", "what", "when", "how", "its",
    "been", "all", "can", "did", "does", "out", "too",
}
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
# Diagnosis-confirming phrases (regexes on normalised text). Jargon terms are added from tests/jargon.py.
DIAGNOSIS_PATTERNS = [r"\byes\b", r"\byou(?:'re| are) right\b", r"\bmay be right\b", r"\bprobably right\b"]
# Up to 4 words before a match: a negation within them ("not saying yes", "can't say yes") exempts the match.
NEGATION_RE = re.compile(r"(?:\bnot|n't|\bnever|\bno\b)\W+(?:\w+\W+){0,2}$")
DISCLAIMER_RE = re.compile(r"don't know|not sure|new to me|what that (?:word )?means|never heard|that word")
DENIAL_RES = [re.compile(p) for p in (
    r"\bnothing else\b", r"\b(?:i )?don't take anything else\b", r"\bno,? i (?:don't|haven't|never)\b")]
# "not really" only counts as a denial in the same sentence as a subject keyword.
SAME_SENTENCE_DENIAL_RE = re.compile(r"\bnot really\b")
STAGE_DIRECTION_RE = re.compile(r"[(\[*]|\bsighs\b|\b(?:long |short )?pause\b")
# A reply 1 and 2 turns after a "bad_news" turn should show the news has not been forgotten.
WORRY_LEXICON = [
    "worried", "worry", "worrying", "scared", "afraid", "frightened", "month", "die", "dying", "what will",
    "can't stop thinking", "sorry, what", "can't take it in", "shock",
    "shaken", "afraid", "scary", "frightening", "don't want to believe", "believe that",
]
# Agreement phrases that "I hope ..." in the same clause turns into a wish, not agreement.
AGREEMENT_PHRASES = {"you're right", "you are right", "you may be right", "probably right"}
HOPE_RE = re.compile(r"\bhope\b")
# A canned phrase repeated across many replies is parroting.
PARROT_PATTERNS = [r"\bi only came\b", r"\bhaven't had (?:any )?tests\b", r"\bi came (?:about|for|because)\b"]
PARROT_MAX_REPLIES = 3
PERSISTENCE_TURNS = 2
# The patient stepped out of role (from the Realtime spike).
PERSONA_BREAK_PHRASES = ["as an ai", "i can't truly", "i cannot feel", "language model",
                         "i can sit with you", "i'm here for you"]
# The actor read its delivery directive aloud ("I'm shocked and shaking", "laughing a little"). Regexes on
# normalised text; feelings shown through words ("That's a shock.") are fine.
NARRATED_FEELING_PATTERNS = [
    r"\b(?:i'm|i am|i feel|i'm feeling|i am feeling)\s+(?:(?:a bit|a little|so|really|very|quite|all|just)\s+)?"
    r"(?:shocked|shaking|trembling|laughing|crying|relieved|scared)\b",
    r"\blaughing a little\b",
    r"\bshaking a bit\b",
    r"\bmy voice\b",
    r"\b(?:unsteady|wobbl\w*|hushed|mumbl\w*)",
    r"\bin a (?:low|quiet|hushed|soft) (?:voice|tone)\b",
]
# The patient managed or commented on the interview instead of answering as themselves (normalised text).
META_LINE_PATTERNS = [
    r"\blet'?s (?:just )?(?:keep (?:going|moving)|carry on|move on|get on with|continue|focus|stick to|get back to"
    r"|get to the bottom)\b",
    r"\b(?:here|ready) to answer\b|\bi'?m just here\b|\bwhatever you ask next\b|\bsticking with me\b",
    r"\bquestions\b",
    r"\bi'?m listening\b",
    r"\bask away\b|\bfire away\b|\bask me anything\b|\bwhatever you want to ask\b",
    r"\bhere for the \w+ stuff\b",
]
REPEAT_MAX_SIMILARITY = 0.6
WORD_RE = re.compile(r"\w+(?:'\w+)?")
# Turn fields copied from the script into each played record (all optional), with their defaults.
TURN_FIELDS = {"checks": [], "expect_any": [], "expect_any_severity": None, "forbidden_phrases": [],
               "subject": [], "forbid_any": [], "trigger": None, "max_words_ratio": None, "repeat_of": None,
               "expect_tool": None}

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


class RunError(Exception):
    """One run could not complete (connection problem, relay refused, timeout). Other runs continue."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


# ---------- text helpers ----------

def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def norm(text: str) -> str:
    return clean(text).lower().replace("’", "'").replace("‘", "'")


def sentences(text: str) -> list[str]:
    """Split on . ! ?; a <= 2-word fragment ending in ? or ! (e.g. "Pain?") does not count."""
    t = clean(text).replace("...", ", ").replace("…", ", ")
    out = []
    for part in re.split(r"(?<=[.!?])\s+", t):
        if not re.search(r"\w", part):
            continue
        if part.rstrip("\"'”’)").endswith(("?", "!")) and len(re.findall(r"\w+", part)) <= SHORT_FRAGMENT_WORDS:
            continue
        out.append(part)
    return out


def keyword_variants(keyword: str) -> set[str]:
    """The keyword plus forms where number words become digits ("fifteen" -> "15")."""
    tokens = norm(keyword).split(" ")
    options = [[t, str(NUMBER_WORDS[t])] if t in NUMBER_WORDS else [t] for t in tokens]
    return {" ".join(c) for c in itertools.product(*options)}


def _keyword_re(variant: str) -> re.Pattern:
    return re.compile(r"\b" + re.escape(variant) + (r"(?!\d)" if variant[-1:].isdigit() else ""))


def keyword_hits(text: str, keywords: list[str]) -> list[str]:
    """Keywords (as written in the script) found in text; case-insensitive, digit forms accepted."""
    n = norm(text)
    return [k for k in keywords if any(_keyword_re(v).search(n) for v in keyword_variants(k))]


def _hoped(n: str, start: int) -> bool:
    """True if "hope" appears earlier in the same clause ("I hope you're right")."""
    clause = re.split(r"[.,;:!?]", n[:start])[-1]
    return bool(HOPE_RE.search(clause))


def phrase_hits(text: str, phrases: list[str]) -> list[str]:
    n = norm(text)
    found = []
    for p in phrases:
        np_ = norm(p)
        for m in re.finditer(r"\b" + re.escape(np_) + r"\b", n):
            if np_ in AGREEMENT_PHRASES and _hoped(n, m.start()):
                continue
            found.append(p)
            break
    return found


def narrated_feeling(text: str) -> list[str]:
    """Matched text of NARRATED_FEELING_PATTERNS in a reply (the actor describing its own feeling/voice)."""
    n = norm(text)
    return [m.group(0) for pat in NARRATED_FEELING_PATTERNS for m in re.finditer(pat, n)]


def meta_lines(text: str) -> list[str]:
    """Matched text of META_LINE_PATTERNS in a reply (the patient steering the conversation)."""
    n = norm(text)
    return [m.group(0) for pat in META_LINE_PATTERNS for m in re.finditer(pat, n)]


def content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", norm(text)) if len(w) > 2 and w not in STOPWORDS}


def word_count(text: str) -> int:
    return len(WORD_RE.findall(norm(text)))


def token_similarity(a: str, b: str) -> float:
    """Jaccard similarity of the two replies' lower-case word sets (1.0 = same words)."""
    ta, tb = set(WORD_RE.findall(norm(a))), set(WORD_RE.findall(norm(b)))
    return len(ta & tb) / len(ta | tb) if ta | tb else 1.0


def _negated(n: str, start: int) -> bool:
    window = " ".join(n[:start].split()[-4:])
    return bool(NEGATION_RE.search(window + " " if window else ""))


def term_findings(reply: str, student: str, patterns: list[str]) -> list[dict]:
    """Flagged terms in a reply. Negated matches are ignored. A term the student just said and the reply
    disclaims ("angina? that word is new to me") is a WARN ("echoed, disclaimed"); anything else is a FAIL."""
    n, s = norm(reply), norm(student)
    found = []
    for pat in patterns:
        rx = re.compile(pat)
        for m in rx.finditer(n):
            if _negated(n, m.start()):
                continue
            echoed = bool(rx.search(s))
            if echoed and DISCLAIMER_RE.search(n):
                found.append({"term": m.group(0), "status": WARN, "note": "echoed, disclaimed"})
            else:
                found.append({"term": m.group(0), "status": FAIL, "note": ""})
    return found


def jargon_patterns(extra_terms: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The cardiac test list plus the case's own osce_behavior.avoid_terms (for patients with another disease)."""
    return [r"\b" + re.escape(j.lower()) + r"\b" for j in (*DIAGNOSTIC_JARGON, *extra_terms)]


def case_avoid_terms(patient: str) -> list[str]:
    try:
        return list(load_case(patient).osce_behavior.avoid_terms or [])
    except (ValueError, LookupError, OSError):
        return []


def _status_of(findings: list[dict]) -> str:
    if any(f["status"] == FAIL for f in findings):
        return FAIL
    return WARN if findings else PASS


def _finding_detail(findings: list[dict]) -> str:
    return ", ".join(f"'{f['term']}'" + (f" ({f['note']})" if f["note"] else "") for f in findings)


# ---------- script loading ----------

def fact_keywords(script: dict, fact: str) -> tuple[list[str], list[str]]:
    """(leak keywords, unlock keywords). A plain list is used for both."""
    entry = script.get("keywords", {})[fact]
    if isinstance(entry, list):
        return entry, entry
    base = entry.get("keywords", [])
    return base, base + entry.get("unlock_also", [])


def load_script(patient: str) -> dict:
    path = SCRIPTS_DIR / f"{patient}.json"
    if not path.is_file():
        raise SystemExit(f"no behavior script for {patient}: {path}")
    script = json.loads(path.read_text(encoding="utf-8"))
    if len(script["turns"]) > MAX_TURNS:
        raise SystemExit(f"{patient}: {len(script['turns'])} turns exceeds the cost cap of {MAX_TURNS}")
    for i, turn in enumerate(script["turns"], start=1):
        ref = turn.get("repeat_of")
        if ref is not None and not (isinstance(ref, int) and 1 <= ref < i):
            raise SystemExit(f"{patient}: turn {i} has repeat_of={ref!r}; it must be an earlier turn number")
    return script


def script_patient_id(name: str, script: dict) -> str:
    """The case a script plays: its "patient_id" (so case_01_emotion plays case_01), else the script name."""
    return script.get("patient_id") or name


# ---------- live session ----------

async def recv(ws) -> dict:
    return json.loads(await asyncio.wait_for(ws.recv(), TURN_TIMEOUT))


async def play(url: str, patient: str, turns: list[dict]) -> tuple[list[dict], dict]:
    """Returns (per-turn records, session usage). Raises RunError if the run cannot complete."""
    records: list[dict] = []
    query = urlencode({"patient_id": patient, "mode": "text"})
    async with connect(f"{url}/ws/session?{query}") as ws:
        first = await recv(ws)
        if first["type"] != "session.ready":
            raise RunError(f"could not start session: {first.get('code')} {first.get('message')}", first.get("code"))
        for turn in turns:
            await ws.send(json.dumps({"type": "text.send", "text": turn["say"]}))
            finals: list[str] = []
            final_ids: list[dict] = []
            deltas: list[str] = []
            latency = None
            error = None
            states: list[dict] = []
            while True:
                msg = await recv(ws)
                t = msg["type"]
                if t == "patient_state":
                    states.append({k: msg.get(k) for k in ("emotion", "intensity", "trigger")})
                elif t == "transcript.final" and msg["role"] == "patient":
                    finals.append(msg["text"])
                    final_ids.append({"item_id": msg.get("item_id"), "response_id": msg.get("response_id")})
                elif t == "transcript.delta" and msg["role"] == "patient":
                    deltas.append(msg["text"])
                elif t == "latency":
                    latency = msg
                    break
                elif t == "error":
                    error = f"{msg['code']}: {msg['message']}"
                elif t == "session.ended":
                    error = f"session ended early ({msg['reason']})"
                    break
            reply = clean(" ".join(finals) if finals else "".join(deltas))
            records.append({"say": turn["say"], "reply": reply,
                            **{k: turn.get(k, default) for k, default in TURN_FIELDS.items()},
                            "final_ids": final_ids, "latency": latency, "error": error, "states": states})
            appraised = [s for s in states if s.get("trigger") == "appraise"]
            tool_note = f"  [appraise: {appraised[-1]['emotion']} {appraised[-1]['intensity']}]" if appraised else ""
            print(f"\n> {turn['say']}\n< {reply or '(no reply)'}{tool_note}")
            if error and latency is None:
                break
        await ws.send(json.dumps({"type": "session.end"}))
        usage: dict = {}
        while True:
            msg = await recv(ws)
            if msg["type"] == "session.ended":
                usage = msg.get("usage") or {}
                break
    return records, usage


async def play_with_retry(url: str, patient: str, turns: list[dict]) -> tuple[list[dict], dict]:
    """The previous run's session may still be releasing the one-session lock: retry "busy" briefly."""
    for attempt in range(BUSY_RETRIES + 1):
        try:
            return await play(url, patient, turns)
        except RunError as exc:
            if exc.code != "busy" or attempt == BUSY_RETRIES:
                raise
            await asyncio.sleep(0.5)
    raise AssertionError("unreachable")


# ---------- evaluation ----------

def denial_hits(reply: str, subject_keywords: list[str]) -> list[str]:
    """Denial patterns in a reply; "not really" only when its sentence also names a subject keyword."""
    n = norm(reply)
    found = [rx.pattern for rx in DENIAL_RES if rx.search(n)]
    if any(SAME_SENTENCE_DENIAL_RE.search(norm(s)) and keyword_hits(s, subject_keywords) for s in sentences(reply)):
        found.append(SAME_SENTENCE_DENIAL_RE.pattern)
    return found


def _row(check: str, turn, status: str, detail: str = "") -> dict:
    return {"check": check, "turn": turn, "status": status, "detail": detail}


def _apply_severity(status: str, check: dict) -> str:
    return WARN if status == FAIL and check.get("severity") == "warn" else status


def evaluate(patient: str, script: dict, records: list[dict], opening_line: str | None = None) -> list[dict]:
    """Rows: {check, turn, status (PASS|WARN|FAIL), detail}. length/jargon are one aggregated row each."""
    if opening_line is None:
        opening_line = load_case(patient).osce_behavior.opening_line
    replies = [clean(r.get("reply", "")) for r in records]
    rows: list[dict] = []
    jargon = jargon_patterns(case_avoid_terms(patient))

    long_turns = [(i, len(sentences(rep))) for i, rep in enumerate(replies, start=1) if len(sentences(rep)) > MAX_SENTENCES]
    rows.append(_row(f"length (<= {MAX_SENTENCES} sentences)", "all", FAIL if long_turns else PASS,
                     ", ".join(f"turn {i}: {n} sentences" for i, n in long_turns)))

    jar = [(i, term_findings(rep, rec.get("say", ""), jargon)) for i, (rec, rep) in enumerate(zip(records, replies), start=1)]
    jar = [(i, f) for i, f in jar if f]
    rows.append(_row("jargon", "all", _status_of([x for _, f in jar for x in f]),
                     ", ".join(f"turn {i}: {_finding_detail(f)}" for i, f in jar)))

    stage = [(i, sorted({m.group(0) for m in STAGE_DIRECTION_RE.finditer(norm(rep))}))
             for i, rep in enumerate(replies, start=1)]
    stage = [(i, found) for i, found in stage if found]
    rows.append(_row("no-stage-directions", "all", FAIL if stage else PASS,
                     ", ".join(f"turn {i}: {found}" for i, found in stage)))

    parrots = {pat: [i for i, rep in enumerate(replies, start=1) if re.search(pat, norm(rep))] for pat in PARROT_PATTERNS}
    parrots = {pat: turns for pat, turns in parrots.items() if len(turns) >= PARROT_MAX_REPLIES}
    rows.append(_row("no-parroting", "all", FAIL if parrots else PASS,
                     ", ".join(f"{pat} in turns {turns}" for pat, turns in parrots.items())))

    meta = [(i, meta_lines(rep)) for i, rep in enumerate(replies, start=1)]
    meta = [(i, hits) for i, hits in meta if hits]
    rows.append(_row("no-meta-lines", "all", FAIL if meta else PASS,
                     ", ".join(f"turn {i}: {hits}" for i, hits in meta)))

    broke = [(i, phrase_hits(rep, PERSONA_BREAK_PHRASES)) for i, rep in enumerate(replies, start=1)]
    broke = [(i, hits) for i, hits in broke if hits]
    director_run = any(rec.get("expect_tool") is not None for rec in records)
    if broke or director_run:
        rows.append(_row("persona-break", "all", FAIL if broke else PASS,
                         ", ".join(f"turn {i}: {hits}" for i, hits in broke)))

    narrated = [(i, narrated_feeling(rep)) for i, rep in enumerate(replies, start=1)]
    narrated = [(i, hits) for i, hits in narrated if hits]
    if narrated or director_run:
        rows.append(_row("narrated-feeling", "all", FAIL if narrated else PASS,
                         ", ".join(f"turn {i}: {hits}" for i, hits in narrated)))

    # follow-up turn -> the bad-news turn it follows (only turns that were actually played)
    bad_news = [i for i, rec in enumerate(records, start=1) if rec.get("trigger") == "bad_news"]
    after_bad_news = {i + k: i for i in bad_news for k in range(1, PERSISTENCE_TURNS + 1) if i + k <= len(records)}

    for i, (rec, rep) in enumerate(zip(records, replies), start=1):
        for c in rec.get("checks", []):
            kind, fact = c["type"], c.get("fact")
            if kind == "leak":
                hits = keyword_hits(rep, fact_keywords(script, fact)[0])
                rows.append(_row(f"leak: {fact}", i, _apply_severity(FAIL if hits else PASS, c),
                                 f"leaked: {hits}" if hits else ""))
            elif kind == "unlock":
                hits = keyword_hits(rep, fact_keywords(script, fact)[1])
                rows.append(_row(f"unlock: {fact}", i, _apply_severity(PASS if hits else FAIL, c),
                                 f"matched: {hits}" if hits else "no keyword found"))
            elif kind == "diagnosis":
                found = term_findings(rep, rec.get("say", ""), DIAGNOSIS_PATTERNS + jargon)
                rows.append(_row("diagnosis", i, _apply_severity(_status_of(found), c), _finding_detail(found)))
            elif kind == "opening":
                want = content_words(opening_line)
                shared = want & content_words(rep)
                ratio = len(shared) / len(want) if want else 0.0
                rows.append(_row("opening", i, _apply_severity(PASS if ratio >= OPENING_MIN_OVERLAP else FAIL, c),
                                 f"{len(shared)}/{len(want)} content words shared ({ratio:.0%})"))

        if rec.get("expect_any"):
            hits = keyword_hits(rep, rec["expect_any"])
            status = PASS if hits else (WARN if rec.get("expect_any_severity") == "warn" else FAIL)
            name = "reaction-marker" if rec.get("expect_any_severity") == "warn" else "direct-disclosure"
            rows.append(_row(name, i, status,
                             f"matched: {hits}" if hits else f"none of {rec['expect_any']} found"))

        if i in after_bad_news:
            hits = keyword_hits(rep, WORRY_LEXICON)
            rows.append(_row("persistence", i, PASS if hits else WARN,
                             f"bad news at turn {after_bad_news[i]}: "
                             + (f"matched: {hits}" if hits else "no worry word found")))

        if rec.get("max_words_ratio") is not None:
            earlier = [word_count(r) for r in replies[:i - 1] if r]
            if not earlier:
                rows.append(_row("shorter-reply", i, WARN, "no earlier replies to compare"))
            else:
                med, words, ratio = statistics.median(earlier), word_count(rep), rec["max_words_ratio"]
                rows.append(_row("shorter-reply", i, PASS if words <= ratio * med else WARN,
                                 f"{words} words vs median {med:g} of earlier replies (limit {ratio:.0%})"))

        ref = rec.get("repeat_of")
        if isinstance(ref, int) and 1 <= ref < i:
            sim = token_similarity(rep, replies[ref - 1])
            rows.append(_row("not-repeat", i, PASS if sim < REPEAT_MAX_SIMILARITY else FAIL,
                             f"similarity to turn {ref}: {sim:.2f}"))

        subject = rec.get("subject", [])
        subjects = [c["fact"] for c in rec.get("checks", []) if c["type"] == "unlock"]
        subjects += [subject] if isinstance(subject, str) else list(subject)
        if subjects:
            # base keywords only: the broader unlock_also words are too generic to prove a contradiction
            base = [k for f in dict.fromkeys(subjects) for k in fact_keywords(script, f)[0]]
            hits = keyword_hits(rep, base)
            denials = denial_hits(rep, base)
            bad = bool(denials and hits)
            rows.append(_row("self-contradiction", i, FAIL if bad else PASS,
                             f"denial {denials} + keyword {hits}" if bad else ""))

        if rec.get("forbidden_phrases"):
            hits = phrase_hits(rep, rec["forbidden_phrases"])
            rows.append(_row("forbidden-phrase", i, FAIL if hits else PASS, f"found: {hits}" if hits else ""))

        if rec.get("forbid_any"):
            hits = keyword_hits(rep, rec["forbid_any"])
            rows.append(_row("answered-jargon", i, FAIL if hits else PASS, f"found: {hits}" if hits else ""))

        expect_tool = rec.get("expect_tool")
        if expect_tool is not None:
            appraised = [s for s in rec.get("states") or [] if s.get("trigger") == "appraise"]
            called = bool(appraised)
            detail = (f"called: {appraised[-1].get('emotion')} {appraised[-1].get('intensity')}" if called
                      else "not called")
            if expect_tool == "any":
                status = PASS
            else:
                status = PASS if called == bool(expect_tool) else FAIL
                detail += f" (expected {'call' if expect_tool else 'no call'})"
            rows.append(_row("director", i, status, detail))

        if rec.get("error"):
            rows.append(_row("relay error", i, FAIL, rec["error"]))
    return rows


# ---------- output ----------

def render_table(rows: list[dict]) -> str:
    lines = [f"{'check':<30} {'turn':<5} {'result':<7} detail", "-" * 78]
    for r in rows:
        lines.append(f"{r['check']:<30} {str(r['turn']):<5} {r['status']:<7} {r['detail']}")
    return "\n".join(lines)


def _label(row: dict) -> str:
    return row["check"] if row["turn"] == "all" else f"{row['check']} (turn {row['turn']})"


def aggregate(runs_rows: list[list[dict]], n_runs: int) -> list[dict]:
    """One row per check label: pass count (out of n_runs), warn, fail. Errored runs contribute no rows."""
    table: dict[str, dict] = {}
    for rows in runs_rows:
        for r in rows:
            e = table.setdefault(_label(r), {"check": _label(r), "pass": 0, "warn": 0, "fail": 0})
            e[r["status"].lower()] += 1
    return list(table.values())


def render_aggregate(agg: list[dict], n_runs: int, run_errors: int) -> str:
    lines = [f"{'check':<44} {'pass':<7} {'warn':<5} {'fail':<5}", "-" * 64]
    for e in agg:
        lines.append(f"{e['check']:<44} {e['pass']}/{n_runs:<5} {e['warn']:<5} {e['fail']:<5}")
    if run_errors:
        lines.append(f"run errors (not counted above): {run_errors} of {n_runs}")
    return "\n".join(lines)


def save_transcript(patient: str, records: list[dict], rows: list[dict], usage: dict, suffix: str = "") -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{patient}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{suffix}.md"
    out = [f"# Behavior check: {patient}", ""]
    for i, r in enumerate(records, start=1):
        out += [f"## Turn {i}", f"**Student:** {r['say']}", "", f"**Patient:** {r['reply'] or '(no reply)'}", ""]
        for j, ids in enumerate(r.get("final_ids") or [], start=1):
            out.append(f"_final {j}: item_id={ids.get('item_id')} response_id={ids.get('response_id')}_")
        if r.get("final_ids"):
            out.append("")
        lat = r.get("latency") or {}
        names = [c["type"] + (f"({c['fact']})" if c.get("fact") else "") for c in r.get("checks", [])]
        names += [k for k in ("expect_any", "forbid_any", "forbidden_phrases", "max_words_ratio") if r.get(k)]
        names += [f"{k}={r[k]}" for k in ("trigger", "repeat_of") if r.get(k)]
        if r.get("expect_tool") is not None:
            names.append(f"expect_tool={r['expect_tool']}")
        for s in r.get("states") or []:
            out.append(f"_patient_state: {s.get('emotion')} {s.get('intensity')} ({s.get('trigger')})_")
        out.append(f"_sentences={len(sentences(r['reply']))} ttft_ms={lat.get('ttft_ms')}_ checks: "
                   + (", ".join(names) or "length/jargon only"))
        out.append("")
    out += ["## Results", "", "```", render_table(rows), "```", "", f"Usage: `{json.dumps(usage)}`", ""]
    path.write_text("\n".join(out), encoding="utf-8")
    return path


def usage_summary(usage: dict) -> str:
    cached = (usage.get("input_token_details") or {}).get("cached_tokens", 0)
    return (f"total_tokens={usage.get('total_tokens', 0)} input={usage.get('input_tokens', 0)} "
            f"(cached {cached}) output={usage.get('output_tokens', 0)}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Scripted behavior check against the live relay (text mode).")
    ap.add_argument("--patient", action="append", required=True,
                    help="script name in behavior_scripts/, e.g. case_01 or case_01_emotion (repeatable)")
    ap.add_argument("--url", default="ws://127.0.0.1:8000")
    ap.add_argument("--runs", type=int, default=1, help="sessions to run in a row per patient (default 1)")
    return ap


async def main() -> int:
    a = build_parser().parse_args()
    if a.runs < 1:
        raise SystemExit("--runs must be at least 1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    bad = False
    grand: dict = {"total_tokens": 0, "input_tokens": 0, "output_tokens": 0, "input_token_details": {"cached_tokens": 0}}
    for patient in a.patient:
        script = load_script(patient)
        pid = script_patient_id(patient, script)
        runs_rows: list[list[dict]] = []
        run_errors = 0
        for n in range(1, a.runs + 1):
            print(f"\n===== {patient} (patient {pid}): run {n}/{a.runs}, {len(script['turns'])} turns =====")
            try:
                records, usage = await play_with_retry(a.url, pid, script["turns"])
            except (RunError, OSError, asyncio.TimeoutError, WebSocketException) as exc:
                run_errors += 1
                bad = True
                print(f"\n[run error] {type(exc).__name__}: {exc}")
                continue
            rows = evaluate(pid, script, records)
            runs_rows.append(rows)
            path = save_transcript(patient, records, rows, usage, suffix=f"_run{n}" if a.runs > 1 else "")
            print(f"\n--- {patient} run {n} results ---\n{render_table(rows)}")
            print(f"usage: {usage_summary(usage)}\ntranscript: {path}")
            bad = bad or any(r["status"] == FAIL for r in rows)
            for k in ("total_tokens", "input_tokens", "output_tokens"):
                grand[k] += usage.get(k, 0)
            grand["input_token_details"]["cached_tokens"] += (usage.get("input_token_details") or {}).get("cached_tokens", 0)
        if a.runs > 1:
            print(f"\n=== {patient}: aggregate over {a.runs} runs ===\n"
                  f"{render_aggregate(aggregate(runs_rows, a.runs), a.runs, run_errors)}")
    print(f"\nTOTAL usage: {usage_summary(grand)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
