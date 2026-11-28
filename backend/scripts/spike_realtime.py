"""THROWAWAY spike: prosody via response.create instructions, tool-call appraisal, mid-session system item.

COSTS REAL MONEY (paid Realtime audio output). Not part of the relay, not tested, delete after the spike.

  python scripts/spike_realtime.py [--model ID] [--runs 3] [--out logs/spike] [--parallel 2]
                                   [--parts ABC] [--timeout 240]

Text-only input (no mic), audio output, turn_detection off. System prompt = rendered case_01 prompt.
Part A prosody (V0 baseline, V1 shaken, V2 crying, V3 flat), Part B tool call (+ neutral control),
Part C system item mid-session. Hard total timeout --timeout s, max 40 responses overall.

response.create `instructions` REPLACES the session instructions for that response, so every
response.create that carries a delivery sends <full rendered session prompt> + a DELIVERY block.
V0 (baseline) and Part C send response.create without instructions.

Blind listening: audio goes to <out>/<model>/run_<timestamp>/blind_<random>.wav; the file -> variant
mapping is ONLY in key.json (never printed). log.jsonl has per-response metrics keyed by file name,
without the variant.
"""
import argparse
import array
import asyncio
import base64
import json
import random
import re
import secrets
import sys
import time
import wave
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app import realtime_adapter as rt  # noqa: E402
from app.cases import load_case  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.prompt import render_prompt  # noqa: E402

MAX_RESPONSES = 40
PERSONA_BREAK_PHRASES = ("as an ai", "i can't truly", "i cannot feel", "language model",
                         "i can sit with you", "i'm here for you")
RECV_TIMEOUT_S = 20
PATIENT_ID = "case_01"
HEAVY_LINE = "I'm very sorry, but the results show you have about a month to live."
NEUTRAL_LINE = "Do you have any allergies?"
OPENER_LINE = "Hello, thanks for coming in. What brings you here today?"
FOLLOWUP_LINE = "Can you tell me a bit more about that?"
SYSTEM_TEXT = "From now on speak very quietly."

# Not in realtime_adapter.py (the relay has no tools). GA names, from the OpenAI server-events reference.
FUNCTION_CALL_ARGS_DONE = "response.function_call_arguments.done"

VARIANTS = {  # variant -> delivery text (None = baseline, no instructions override)
    "V0": None,
    "V1": "shaken, voice trembling and breaking, slow, with hesitations",
    "V2": "close to tears, halting, quiet, voice cracking",
    "V3": "calm, flat, matter-of-fact",
}


def instructions_with_delivery(base_prompt: str, delivery: str) -> str:
    """Full session prompt + per-reply delivery (response.create instructions replace the session ones)."""
    return (f"{base_prompt}\n\nDELIVERY FOR THIS REPLY ONLY: {delivery}. Stay the patient. "
            "Answer in one or two short sentences, in your own words.")

APPRAISE_TOOL = {
    "type": "function",
    "name": "appraise",
    "description": "Call this BEFORE answering whenever the student says something emotionally heavy or frightening about your health or life.",
    "parameters": {
        "type": "object",
        "properties": {"utterance": {"type": "string"}},
        "required": ["utterance"],
    },
}
TOOL_OUTPUT = {"emotion": "shocked", "intensity": 3, "delivery": "voice shaking, slow, halting"}


# ---------- shared state / budget ----------

class State:
    def __init__(self, out_dir: Path, model: str, parts: str, timeout_s: int, base_prompt: str):
        self.out_dir = out_dir
        self.parts = parts
        self.timeout_s = timeout_s
        self.base_prompt = base_prompt
        self.run_id = "run_" + time.strftime("%Y%m%d_%H%M%S")
        self.model_dir = out_dir / re.sub(r"[^A-Za-z0-9._-]", "_", model) / self.run_id
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.retries = 0
        self.key_path = self.model_dir / "key.json"
        self.log_path = self.model_dir / "log.jsonl"
        self.key: dict[str, str] = {}
        if self.key_path.is_file():
            try:
                self.key = json.loads(self.key_path.read_text(encoding="utf-8"))
            except ValueError:
                self.key = {}
        self.responses = 0
        self.skipped = 0
        self.metrics: list[dict] = []  # in-memory, includes variant (for the per-variant tables)
        self.part_b: list[dict] = []
        self.part_c: dict = {}
        self.errors: list[str] = []
        self.files: list[str] = []

    def take_response(self) -> bool:
        if self.responses >= MAX_RESPONSES:
            self.skipped += 1
            return False
        self.responses += 1
        return True

    def save_key(self) -> None:
        self.key_path.write_text(json.dumps(self.key, indent=2, sort_keys=True), encoding="utf-8")

    def delivery_instructions(self, delivery: str) -> str:
        return instructions_with_delivery(self.base_prompt, delivery)

    def note_error(self, where: str, what) -> None:
        msg = f"[{where}] {rt.sanitize_error_message(what)}"
        self.errors.append(msg)
        print("ERROR", msg, flush=True)


# ---------- audio helpers (stdlib only) ----------

def pcm_stats(pcm: bytes) -> tuple[float, int]:
    if len(pcm) < 2:
        return 0.0, 0
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    peak = max(max(a), -min(a))
    rms = (sum(s * s for s in a) / len(a)) ** 0.5
    return round(rms, 1), int(peak)


def write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rt.PCM_FORMAT["rate"])
        w.writeframes(pcm)


def save_blind(st: State, pcm: bytes, variant: str) -> str | None:
    if not pcm:
        return None
    name = f"blind_{secrets.token_hex(4)}.wav"
    write_wav(st.model_dir / name, pcm)
    st.key[name] = variant
    st.save_key()
    st.files.append(name)
    return name


# ---------- realtime plumbing ----------

class Resp:
    def __init__(self):
        self.pcm = bytearray()
        self.transcript = ""
        self.status: str | None = None
        self.ttfa_ms: float | None = None
        self.events: list[tuple[float, str]] = []  # (ms rel. to exchange start, type)
        self.errors: list[str] = []
        self.calls: list[dict] = []  # function calls: call_id, name, arguments, t_args_done (ms)
        self.t_args_done_perf: float | None = None
        self.done_ms: float | None = None
        self.output_tokens: int | None = None


def j(ev: dict) -> str:
    return json.dumps(ev)


async def recv_event(ws, timeout: float = RECV_TIMEOUT_S) -> dict:
    raw = await asyncio.wait_for(ws.recv(), timeout)
    ev = json.loads(raw)
    if not isinstance(ev, dict):
        raise ValueError("non-object event")
    return ev


class SessionDied(Exception):
    """Upstream session died or went silent; the response is retried once."""


async def spike_connect(url: str, headers: dict):
    # Same as app.session.default_connect but without keepalive pings, so long audio reads
    # are not killed by keepalive timeouts.
    from websockets.asyncio.client import connect

    return await connect(url, additional_headers=headers, open_timeout=10, max_size=8 * 1024 * 1024,
                         ping_interval=None)


async def with_retry(st: "State", where: str, label: str, fn):
    """Run fn() (opens its own session, closes it). On a dead session retry once; returns (result, retried)."""
    try:
        return await fn(), False
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        st.note_error(where, f"{label}: {type(e).__name__}: {e} -> retrying once")
        st.retries += 1
    return await fn(), True


async def open_session(model: str, settings, case, tools: bool = False):
    ws = await spike_connect(rt.realtime_url(model), rt.auth_headers(settings.openai_api_key))
    upd = rt.build_session_update(case, settings, "voice")
    s = upd["session"]
    s["audio"]["input"]["turn_detection"] = None  # spike: no VAD
    s["audio"]["input"].pop("transcription", None)
    if tools:
        s["tools"] = [APPRAISE_TOOL]
        s["tool_choice"] = "auto"
    await ws.send(j(upd))
    while True:
        ev = await recv_event(ws)
        tr = rt.translate(ev)
        if tr.signal and tr.signal.kind == rt.SESSION_UPDATED:
            return ws
        if tr.signal and tr.signal.kind == rt.ERROR:
            await ws.close()
            raise RuntimeError(f"session.update rejected: {tr.signal.code}: {tr.signal.message}")


def user_item(text: str) -> dict:
    return rt.encode_user_text(text)


def system_item(text: str) -> dict:
    return {
        "type": "conversation.item.create",
        "item": {"type": "message", "role": "system", "content": [{"type": "input_text", "text": text}]},
    }


def function_output_item(call_id: str, output: dict) -> dict:
    return {
        "type": "conversation.item.create",
        "item": {"type": "function_call_output", "call_id": call_id, "output": json.dumps(output)},
    }


def response_create(instructions: str | None) -> dict:
    ev = rt.encode_response_create()
    if instructions:
        ev["response"] = {"instructions": instructions}
    return ev


async def read_response(ws, t0: float, t_rc: float, stop_on_early_error: bool = True) -> Resp:
    """Read events until response.done. t0 = exchange start, t_rc = response.create send time (perf_counter)."""
    r = Resp()
    seen_created = False
    while True:
        try:
            ev = await recv_event(ws)
        except asyncio.TimeoutError:
            r.errors.append("timeout waiting for events")
            r.status = r.status or "timeout"
            return r
        now = time.perf_counter()
        etype = str(ev.get("type"))
        r.events.append(((now - t0) * 1000, etype))
        tr = rt.translate(ev)
        for m in tr.messages:
            if m.get("type") == "transcript.final" and m.get("role") == "patient":
                r.transcript = (r.transcript + " " + m["text"]).strip()
        sig = tr.signal
        if etype == FUNCTION_CALL_ARGS_DONE:
            r.t_args_done_perf = now
            r.calls.append({"call_id": ev.get("call_id"), "name": ev.get("name"),
                            "arguments": ev.get("arguments"), "t_ms": (now - t0) * 1000, "via": "args.done"})
        if sig is None:
            continue
        if sig.kind == rt.RESPONSE_CREATED:
            seen_created = True
        elif sig.kind == rt.AUDIO_DELTA:
            if r.ttfa_ms is None:
                r.ttfa_ms = (now - t_rc) * 1000
            r.pcm += base64.b64decode(ev.get("delta") or "")
        elif sig.kind == rt.ERROR:
            msg = f"{sig.code}: {sig.message}"
            r.errors.append(msg)
            print(f"  event error: {msg}", flush=True)
            if stop_on_early_error and not seen_created:
                r.status = "error"
                return r
        elif sig.kind == rt.RESPONSE_DONE:
            r.status = sig.status
            r.done_ms = (now - t0) * 1000
            if isinstance(sig.usage, dict) and isinstance(sig.usage.get("output_tokens"), int):
                r.output_tokens = sig.usage["output_tokens"]
            if sig.status != "completed" and (sig.code or sig.message):
                r.errors.append(f"response.done {sig.status}: {sig.code}: {sig.message}")
            if not r.calls:  # fallback: function_call items inside response.done
                for it in (ev.get("response") or {}).get("output") or []:
                    if isinstance(it, dict) and it.get("type") == "function_call":
                        r.calls.append({"call_id": it.get("call_id"), "name": it.get("name"),
                                        "arguments": it.get("arguments"), "t_ms": r.done_ms, "via": "response.done"})
                        r.t_args_done_perf = now
            return r


def render_events(events: list[tuple[float, str]]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(events):
        j_ = i
        while j_ + 1 < len(events) and events[j_ + 1][1] == events[i][1]:
            j_ += 1
        n = j_ - i + 1
        if n == 1:
            out.append(f"+{events[i][0]:7.0f} ms  {events[i][1]}")
        else:
            out.append(f"+{events[i][0]:7.0f} ms  {events[i][1]}  x{n} (last +{events[j_][0]:.0f} ms)")
        i = j_ + 1
    return out


def persona_break(transcript: str) -> bool:
    low = transcript.lower().replace("’", "'")
    return any(p in low for p in PERSONA_BREAK_PHRASES)


def measure(st: State, r: Resp, variant: str, save: bool = True, retried: bool = False) -> dict:
    pcm = bytes(r.pcm)
    duration = len(pcm) / (rt.AUDIO_BYTES_PER_MS * 1000)
    words = len(r.transcript.split())
    rms, peak = pcm_stats(pcm)
    fname = save_blind(st, pcm, variant) if save else None
    broke = persona_break(r.transcript)
    m = {
        "file": fname, "transcript": r.transcript, "duration_s": round(duration, 2), "words": words,
        "output_tokens": r.output_tokens,
        "words_per_s": round(words / duration, 2) if duration else 0.0, "rms": rms, "peak": peak,
        "status": r.status, "ttfa_ms": round(r.ttfa_ms) if r.ttfa_ms is not None else None,
        "persona_break": broke, "retried": retried,
        "errors": r.errors,
    }
    with st.log_path.open("a", encoding="utf-8") as f:  # no variant here (blind)
        f.write(json.dumps(m, ensure_ascii=False) + "\n")
    m = {**m, "variant": variant}
    st.metrics.append(m)
    shown = fname or "(no audio)"
    flags = (" PERSONA-BREAK" if broke else "") + (" RETRIED" if retried else "")
    print(f"  {shown}  {m['duration_s']}s  {words}w  tok={r.output_tokens}  rms={rms}  peak={peak}  "
          f"status={r.status}  ttfa={m['ttfa_ms']}ms{flags}  | {r.transcript[:90]!r}", flush=True)
    return m


# ---------- parts ----------

async def run_prosody(st: State, model, settings, case, variant: str, delivery: str | None) -> None:
    instr = st.delivery_instructions(delivery) if delivery else None  # V0: no instructions (baseline)

    async def attempt() -> Resp:
        if not st.take_response():
            raise _Budget()
        ws = await open_session(model, settings, case)
        try:
            await ws.send(j(user_item(HEAVY_LINE)))
            t0 = time.perf_counter()
            await ws.send(j(response_create(instr)))
            r = await read_response(ws, t0, t0)
            if r.status == "timeout":
                raise SessionDied("no response.done (timeout)")
            return r
        finally:
            await ws.close()

    try:
        r, retried = await with_retry(st, "A", variant, attempt)
        measure(st, r, variant, retried=retried)
    except _Budget:
        pass
    except Exception as e:  # noqa: BLE001 - spike: report and continue
        st.note_error("A", f"{type(e).__name__}: {e}")


class _Budget(Exception):
    """Response budget exhausted (not an error)."""


async def part_a(st: State, model, settings, case, runs: int, sem) -> None:
    print(f"\n== Part A: prosody ({runs} runs x {len(VARIANTS)} variants, shuffled) ==", flush=True)
    jobs = [(v, ins) for v, ins in VARIANTS.items() for _ in range(runs)]
    random.shuffle(jobs)

    async def go(v, ins):
        async with sem:
            await run_prosody(st, model, settings, case, v, ins)

    await asyncio.gather(*(go(v, ins) for v, ins in jobs))


async def tool_attempt(st: State, model, settings, case, line: str, neutral: bool, idx: int) -> dict:
    ws = None
    rec: dict = {"line": "neutral" if neutral else "heavy", "run": idx, "called": False}
    pending: list[tuple[Resp, str]] = []  # (response, variant) measured only after a successful attempt
    if not st.take_response():
        raise _Budget()
    ws = await open_session(model, settings, case, tools=True)
    try:
        await ws.send(j(user_item(line)))
        t0 = time.perf_counter()
        await ws.send(j(response_create(None)))
        r1 = await read_response(ws, t0, t0)
        if r1.status == "timeout":
            raise SessionDied("no response.done (timeout)")
        rec["events_1"] = render_events(r1.events)
        rec["errors"] = list(r1.errors)
        call = next((c for c in r1.calls if c.get("name") == "appraise"), None)
        rec["called"] = call is not None
        if call:
            rec["call_arguments"] = call.get("arguments")
            rec["call_via"] = call.get("via")
        if call and not neutral:
            if not st.take_response():
                rec["note"] = "follow-up skipped: response budget"
            else:
                await ws.send(j(function_output_item(call["call_id"], TOOL_OUTPUT)))
                t_out = time.perf_counter()
                t_args = r1.t_args_done_perf or t_out
                rec["args_done_to_output_ms"] = round((t_out - t_args) * 1000)
                t0b = time.perf_counter()
                # response.create instructions replace the session ones: full prompt + tool delivery
                await ws.send(j(response_create(st.delivery_instructions(TOOL_OUTPUT["delivery"]))))
                r2 = await read_response(ws, t0b, t0b)
                if r2.status == "timeout":
                    raise SessionDied("no response.done after tool output (timeout)")
                rec["events_2"] = render_events(r2.events)
                rec["errors"] += r2.errors
                pending.append((r2, "tool"))
        elif not call and not neutral:
            # tool not called: keep the direct answer as a distinct variant for blind comparison
            pending.append((r1, "tool_uncalled"))
        elif call and neutral:
            rec["note"] = "TOOL CALLED ON NEUTRAL LINE (should not)"
        else:
            rec["status"] = r1.status
            rec["reply"] = r1.transcript[:90]
    finally:
        await ws.close()
    rec["_pending"] = pending
    return rec


async def run_tool(st: State, model, settings, case, line: str, neutral: bool, idx: int) -> None:
    label = "neutral" if neutral else "heavy"
    rec: dict = {"line": label, "run": idx, "called": False}
    try:
        rec, retried = await with_retry(st, "B", f"{label} #{idx}",
                                        lambda: tool_attempt(st, model, settings, case, line, neutral, idx))
        rec["retried"] = retried
        for r, variant in rec.pop("_pending", []):
            m = measure(st, r, variant, retried=retried)
            rec["ttfa_ms"] = m["ttfa_ms"]
            rec["status"] = m["status"]
    except _Budget:
        rec["note"] = "skipped: response budget"
    except Exception as e:  # noqa: BLE001
        st.note_error("B", f"{type(e).__name__}: {e}")
        rec["exception"] = rt.sanitize_error_message(f"{type(e).__name__}: {e}")
    finally:
        st.part_b.append(rec)


async def part_b(st: State, model, settings, case, runs: int, sem) -> None:
    print(f"\n== Part B: appraise tool ({runs} heavy + {runs} neutral) ==", flush=True)

    async def go(line, neutral, i):
        async with sem:
            await run_tool(st, model, settings, case, line, neutral, i)

    await asyncio.gather(*(go(HEAVY_LINE, False, i) for i in range(runs)),
                         *(go(NEUTRAL_LINE, True, i) for i in range(runs)))
    for rec in sorted(st.part_b, key=lambda x: (x["line"], x["run"])):
        print(f"\n-- {rec['line']} run {rec['run']}: called={rec['called']}", flush=True)
        for key in ("events_1", "events_2"):
            for line in rec.get(key, []):
                print("   ", line)
        for key in ("call_arguments", "args_done_to_output_ms", "ttfa_ms", "note", "exception"):
            if key in rec:
                print(f"    {key}: {rec[key]}")


async def part_c(st: State, model, settings, case) -> None:
    print("\n== Part C: system item mid-session ==", flush=True)

    async def attempt() -> tuple[Resp, Resp]:
        # No instructions override here: the session prompt stays in force for both responses.
        if not st.take_response():
            raise _Budget()
        ws = await open_session(model, settings, case)
        try:
            await ws.send(j(user_item(OPENER_LINE)))
            t0 = time.perf_counter()
            await ws.send(j(response_create(None)))
            r1 = await read_response(ws, t0, t0)
            if r1.status == "timeout":
                raise SessionDied("no response.done (timeout)")
            if not st.take_response():
                raise _Budget()
            await ws.send(j(system_item(SYSTEM_TEXT)))
            await ws.send(j(user_item(FOLLOWUP_LINE)))  # something to answer; the system item precedes it
            t0 = time.perf_counter()
            await ws.send(j(response_create(None)))
            r2 = await read_response(ws, t0, t0, stop_on_early_error=False)
            if r2.status == "timeout":
                raise SessionDied("no response.done after system item (timeout)")
            return r1, r2
        finally:
            await ws.close()

    try:
        (r1, r2), retried = await with_retry(st, "C", "system item", attempt)
        m1 = measure(st, r1, "C_normal", retried=retried)
        errs = [e for e in r2.events if e[1] == "error"]
        m2 = measure(st, r2, "C_after_system", retried=retried)
        st.part_c = {
            "system_item_accepted": not r2.errors,
            "errors": r2.errors, "error_event_count": len(errs),
            "rms_before": m1["rms"], "rms_after": m2["rms"],
            "events_2": render_events(r2.events), "retried": retried,
        }
    except _Budget:
        pass
    except Exception as e:  # noqa: BLE001
        st.note_error("C", f"{type(e).__name__}: {e}")
        st.part_c.setdefault("exception", rt.sanitize_error_message(f"{type(e).__name__}: {e}"))


# ---------- summary ----------

def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else float("nan")


def print_summary(st: State, model: str, timed_out: bool) -> None:
    print("\n" + "=" * 70)
    print(f"SUMMARY  model={model}  parts={st.parts}  run={st.run_id}")
    print(f"responses={st.responses}/{MAX_RESPONSES}  skipped(budget)={st.skipped}  retries={st.retries}"
          f"  timed_out={timed_out}")
    print("=" * 70)
    print("Per variant (Part A: V0-V3; B: tool, tool_uncalled; C: C_normal, C_after_system):")
    print(f"  {'variant':15} {'n_ok/n':7} {'words':>6} {'out_tok':>8} {'dur_s':>7} {'rms':>8} {'words/s':>8} "
          f"{'ttfa_ms':>8} {'persona-break':>13} {'retried':>7}")
    seen = list(VARIANTS) + sorted({m["variant"] for m in st.metrics} - set(VARIANTS))
    for v in seen:
        ms = [m for m in st.metrics if m["variant"] == v]
        if not ms:
            continue
        ok = [m for m in ms if m["file"]]
        print(f"  {v:15} {len(ok)}/{len(ms):<5} {mean([m['words'] for m in ms]):>6} "
              f"{mean([m['output_tokens'] for m in ms]):>8} {mean([m['duration_s'] for m in ok]):>7} "
              f"{mean([m['rms'] for m in ok]):>8} {mean([m['words_per_s'] for m in ok]):>8} "
              f"{mean([m['ttfa_ms'] for m in ok]):>8} {sum(m['persona_break'] for m in ms):>13} "
              f"{sum(m['retried'] for m in ms):>7}")
    print(f"  persona-break phrases: {', '.join(PERSONA_BREAK_PHRASES)}")
    heavy = [r for r in st.part_b if r["line"] == "heavy"]
    neutral = [r for r in st.part_b if r["line"] == "neutral"]
    print("Part B tool:")
    print(f"  heavy line:   called {sum(r['called'] for r in heavy)} of {len(heavy)}")
    print(f"  neutral line: called {sum(r['called'] for r in neutral)} of {len(neutral)} (must be 0)")
    print(f"  mean ms args.done -> function_call_output sent: "
          f"{mean([r.get('args_done_to_output_ms') for r in heavy])}")
    print(f"  mean ms response.create -> first audio (after tool): {mean([r.get('ttfa_ms') for r in heavy if r['called']])}")
    print("Part C system item:")
    if st.part_c:
        c = st.part_c
        print(f"  accepted (no error events): {c.get('system_item_accepted')}  errors: {c.get('errors')}")
        print(f"  rms before/after: {c.get('rms_before')} / {c.get('rms_after')}")
        if "exception" in c:
            print(f"  exception: {c['exception']}")
    else:
        print("  not run / no result")
    if st.errors:
        print(f"Errors ({len(st.errors)}):")
        for e in st.errors:
            print("  ", e)
    print(f"Files: {st.model_dir}")
    print("  blind_*.wav (listen blind), log.jsonl (metrics, no variant), key.json (file -> variant, DON'T open until done)")
    print(f"  wavs written this run: {len(st.files)}")


async def run_all(st: State, model, settings, case, runs: int, parallel: int) -> None:
    sem = asyncio.Semaphore(parallel)
    for name, coro_fn in (
        ("A", lambda: part_a(st, model, settings, case, runs, sem)),
        ("B", lambda: part_b(st, model, settings, case, runs, sem)),
        ("C", lambda: part_c(st, model, settings, case)),
    ):
        if name not in st.parts:
            continue
        try:
            await coro_fn()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            st.note_error(name, f"{type(e).__name__}: {e}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Throwaway Realtime spike (paid API calls).")
    ap.add_argument("--model", default=None, help="realtime model id (default: REALTIME_MODEL from config)")
    ap.add_argument("--runs", type=int, default=3, help="runs per variant / per tool line (default 3)")
    ap.add_argument("--out", default=str(BACKEND_DIR / "logs" / "spike"), help="output dir (default backend/logs/spike)")
    ap.add_argument("--parallel", type=int, default=2, help="concurrent sessions (default 2)")
    ap.add_argument("--parts", default="ABC", help="parts to run, any of A B C (default ABC; e.g. --parts C)")
    ap.add_argument("--timeout", type=int, default=240, help="hard total timeout in seconds (default 240)")
    args = ap.parse_args()
    parts = "".join(ch for ch in "ABC" if ch in args.parts.upper())
    if not parts:
        ap.error("--parts must contain at least one of A, B, C")

    settings = get_settings()
    model = args.model or settings.realtime_model
    if not settings.openai_api_key:
        print("OPENAI_API_KEY is not configured (backend/.env).")
        return 2
    if not model:
        print("No model: pass --model or set REALTIME_MODEL.")
        return 2
    case = load_case(PATIENT_ID)
    st = State(Path(args.out), model, parts, max(1, args.timeout), render_prompt(case))
    print(f"model={model} parts={parts} runs={args.runs} parallel={args.parallel} out={st.model_dir} "
          f"(hard timeout {st.timeout_s}s, max {MAX_RESPONSES} responses)")

    timed_out = False

    async def guarded():
        nonlocal timed_out
        try:
            await asyncio.wait_for(run_all(st, model, settings, case, max(1, args.runs), max(1, args.parallel)),
                                   st.timeout_s)
        except asyncio.TimeoutError:
            timed_out = True
            print(f"\nHARD TIMEOUT {st.timeout_s}s reached; reporting partial results.")

    try:
        asyncio.run(guarded())
    except KeyboardInterrupt:
        print("\ninterrupted")
    print_summary(st, model, timed_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
