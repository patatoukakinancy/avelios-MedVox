"""Offline report of tool use per turn: joins the server log with behavior_check transcripts. No API calls.

  python scripts/reveal_report.py --log logs/server_reveal.log [--behavior-dir logs/behavior] [--since "2026-11-28 18:50"]

Per session (paired with the transcript saved right after it ended): turn, student line, tools called
(reveal ids, appraise categories), preamble (the relay logged "tool call with preamble"), ttft, reply, and the
FAIL/WARN checks of that turn. Then per (script, fact): how often reveal_fact was called and on which student
lines, plus totals. Reads only the log (ids and enums, never fact text) and the transcripts.
"""
import argparse
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
LOG_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \w+ [\w.]+: session (\w+) (.*)$")
FILE_RE = re.compile(r"^(?P<script>.+)_(?P<ts>\d{8}_\d{6})(?:_run(?P<run>\d+))?\.md$")
PAIR_WINDOW = timedelta(seconds=15)  # transcript is written right after the session ends


@dataclass
class Turn:
    tools: list[str] = field(default_factory=list)
    preamble: bool = False
    failed_response: bool = False
    ttft: str | None = None


@dataclass
class Session:
    sid: str
    ready: str
    started: datetime
    ended: datetime | None = None
    turns: list[Turn] = field(default_factory=list)
    transcript: Path | None = None


def parse_log(text: str, since: datetime | None = None) -> list[Session]:
    sessions: dict[str, Session] = {}
    order: list[str] = []
    for line in text.splitlines():
        m = LOG_RE.match(line)
        if not m:
            continue
        ts, sid, rest = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"), m.group(2), m.group(3)
        if rest.startswith("upstream ready"):
            if since and ts < since:
                continue
            sessions[sid] = Session(sid, rest, ts)
            order.append(sid)
            continue
        s = sessions.get(sid)
        if s is None:
            continue
        if rest.startswith("text.send"):
            s.turns.append(Turn())
        elif rest.startswith("ended "):
            s.ended = ts
        elif not s.turns:
            continue
        elif rest.startswith("reveal "):
            fid = re.search(r"fact_id=(\S+)", rest).group(1)
            ok = "ok=True" in rest
            rep = "repeat=True" in rest
            s.turns[-1].tools.append(f"reveal:{fid}" + ("" if ok else "(FAIL)") + ("(rep)" if rep else ""))
        elif rest.startswith("appraise "):
            s.turns[-1].tools.append("appraise:" + re.search(r"category=(\S+)", rest).group(1))
        elif rest.startswith("tool call with preamble"):
            s.turns[-1].preamble = True
        elif rest.startswith("tool call not applied"):
            s.turns[-1].tools.append("blocked:" + rest.split(":", 1)[1].split()[0])
        elif rest.startswith("response failed"):
            s.turns[-1].failed_response = True
        elif rest.startswith("turn="):
            s.turns[-1].ttft = re.search(r"ttft_ms=(\S+)", rest).group(1)
    return [sessions[sid] for sid in order]


def transcript_time(path: Path) -> datetime | None:
    m = FILE_RE.match(path.name)
    return datetime.strptime(m.group("ts"), "%Y%m%d_%H%M%S") if m else None


def script_name(path: Path) -> str:
    m = FILE_RE.match(path.name)
    return m.group("script") if m else path.stem


def pair(sessions: list[Session], transcripts: list[Path]) -> None:
    """Each transcript goes to the latest session that ended at or before it (within PAIR_WINDOW)."""
    free = sorted((t for t in transcripts if transcript_time(t)), key=transcript_time)
    for path in free:
        t = transcript_time(path)
        cands = [s for s in sessions if s.transcript is None and s.ended and s.ended <= t + timedelta(seconds=1)
                 and t - s.ended <= PAIR_WINDOW]
        if cands:
            max(cands, key=lambda s: s.ended).transcript = path


def parse_transcript(text: str) -> tuple[list[tuple[str, str]], dict[int, list[str]]]:
    turns = re.findall(r"\*\*Student:\*\* (.*?)\n\n\*\*Patient:\*\* (.*?)\n", text)
    checks: dict[int, list[str]] = defaultdict(list)
    for m in re.finditer(r"^(\S.*?)\s{2,}(\d+|all)\s+(FAIL|WARN)\b", text, re.M):
        key = int(m.group(2)) if m.group(2).isdigit() else 0
        checks[key].append(f"{m.group(1).strip()}={m.group(3)}")
    return turns, checks


def clip(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def build_report(sessions: list[Session]) -> str:
    out: list[str] = []
    per_fact: dict[tuple[str, str], Counter] = defaultdict(Counter)
    totals = Counter()
    for s in sessions:
        name = script_name(s.transcript) if s.transcript else "(no transcript)"
        turns, checks = parse_transcript(s.transcript.read_text(encoding="utf-8")) if s.transcript else ([], {})
        out.append(f"\n=== {name}  session {s.sid}  {s.ready}")
        if checks.get(0):
            out.append("    global: " + ", ".join(checks[0]))
        out.append(f"    {'#':>2}  {'tools':<34} {'pre':<3} {'ttft':>5}  {'student':<40}  {'reply':<50}  checks")
        for i, t in enumerate(s.turns, start=1):
            say, reply = turns[i - 1] if i <= len(turns) else ("?", "?")
            totals["turns"] += 1
            totals["tool_turns"] += bool(t.tools)
            totals["preamble_turns"] += t.preamble
            totals["failed_responses"] += t.failed_response
            for tool in t.tools:
                if tool.startswith("reveal:"):
                    fid = tool.split(":", 1)[1].split("(")[0]
                    per_fact[(name, fid)][clip(say, 60)] += 1
                    totals["reveal_calls"] += 1
                    totals["reveal_failed"] += "(FAIL)" in tool
                elif tool.startswith("appraise:"):
                    totals["appraise_calls"] += 1
            flags = ",".join(t.tools) or "-"
            out.append(f"    {i:>2}  {clip(flags, 34):<34} {'YES' if t.preamble else '-':<3} {str(t.ttft):>5}  "
                       f"{clip(say, 40):<40}  {clip(reply, 50):<50}  {', '.join(checks.get(i, [])) or ''}"
                       + ("  [response failed]" if t.failed_response else ""))
    out.append("\n=== reveal_fact calls per (script, fact) and student line")
    for (name, fid), lines in sorted(per_fact.items()):
        out.append(f"  {name:<20} {fid:<24} {sum(lines.values()):>3}")
        for say, n in lines.most_common():
            out.append(f"      x{n:<3} {say}")
    out.append("\n=== totals")
    out.append("  " + "  ".join(f"{k}={totals[k]}" for k in ("turns", "tool_turns", "preamble_turns", "reveal_calls",
                                                             "reveal_failed", "appraise_calls", "failed_responses")))
    unpaired = [s.sid for s in sessions if s.transcript is None]
    if unpaired:
        out.append(f"  sessions without a transcript: {unpaired}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline tool-use report from the server log + behavior transcripts.")
    ap.add_argument("--log", required=True, help="server log written by uvicorn (e.g. logs/server_reveal.log)")
    ap.add_argument("--behavior-dir", default=str(BACKEND_DIR / "logs" / "behavior"))
    ap.add_argument("--since", default=None, help='only sessions started at/after "YYYY-MM-DD HH:MM"')
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    since = datetime.strptime(a.since, "%Y-%m-%d %H:%M") if a.since else None
    sessions = parse_log(Path(a.log).read_text(encoding="utf-8", errors="replace"), since)
    pair(sessions, list(Path(a.behavior_dir).glob("*.md")))
    print(build_report(sessions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
