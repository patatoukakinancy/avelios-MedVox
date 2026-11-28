"""Record the voicemail audio (backend/epilogues/*.wav) with the Realtime model and each patient's own voice,
so the message sounds like the person in the consultation. Run once; listen to the files, then commit them.

  python scripts/make_epilogues.py                          list the messages (no network, no cost)
  python scripts/make_epilogues.py --only case_01:sildenafil   record one message (costs API)
  python scripts/make_epilogues.py --all [--force]             record the missing (or all) messages

Upstream event names and shapes stay in app/realtime_adapter.py.
"""
import argparse
import asyncio
import base64
import dataclasses
import json
import re
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import epilogue as ep  # noqa: E402
from app import realtime_adapter as rt  # noqa: E402
from app.cases import load_case  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.models import PatientCase  # noqa: E402
from app.session import default_connect  # noqa: E402

SAMPLE_RATE = 24_000
MAX_OUTPUT_TOKENS = 4096  # a whole message is much longer than one patient turn
TIMEOUT_SECONDS = 60

INSTRUCTIONS = (
    "You are {name}, leaving a voicemail message. The user message is your script, not a question. Say it word "
    "for word in English, from the first word to the last. Add nothing, leave nothing out and do not answer it. "
    "VOICE: {tone}"
)


class RecordingFailed(Exception):
    """Fixed, key-free reason."""


def all_messages() -> dict[str, tuple[str, ep.Message]]:
    """"case_01:sildenafil" / "case_01:caught" -> (patient_id, message)."""
    out = {}
    for patient_id, patient in ep.get_epilogues().items():
        for entry in patient.missed:
            out[f"{patient_id}:{entry.fact_id}"] = (patient_id, entry)
        out[f"{patient_id}:caught"] = (patient_id, patient.caught)
    return out


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


async def record(case: PatientCase, text: str, settings: Settings, connect=default_connect) -> tuple[bytes, str]:
    """(PCM16 24 kHz mono, what the model says it said)."""
    settings = dataclasses.replace(settings, max_output_tokens=MAX_OUTPUT_TOKENS)
    instructions = INSTRUCTIONS.format(name=case.public_card.display_name,
                                       tone=case.osce_behavior.voice.tone_instructions)
    for reasoning in (True, False):  # same fallback as a session
        up = await connect(rt.realtime_url(settings.realtime_model), rt.auth_headers(settings.openai_api_key))
        try:
            await up.send(json.dumps(rt.build_session_update(case, settings, "voice", include_reasoning=reasoning,
                                                             instructions=instructions)))
            if await _accepted(up):
                await up.send(json.dumps(rt.encode_user_text(text)))
                await up.send(json.dumps(rt.encode_response_create()))
                return await _collect(up)
        finally:
            await up.close()
    raise RecordingFailed("session setup rejected")


async def _accepted(up) -> bool:
    while True:
        sig = rt.translate(json.loads(await up.recv())).signal
        if sig and sig.kind in (rt.SESSION_UPDATED, rt.ERROR):
            return sig.kind == rt.SESSION_UPDATED


async def _collect(up) -> tuple[bytes, str]:
    pcm, said = bytearray(), []
    while True:
        translated = rt.translate(json.loads(await up.recv()))
        for msg in translated.messages:
            if msg["type"] == "audio.delta":
                pcm += base64.b64decode(msg["audio"])
            elif msg["type"] == "transcript.final" and msg["role"] == "patient":
                said.append(msg["text"])
        sig = translated.signal
        if sig and sig.kind == rt.ERROR:
            raise RecordingFailed(f"upstream error code={sig.code}")
        if sig and sig.kind == rt.RESPONSE_DONE:
            if sig.status != "completed" or not pcm:
                raise RecordingFailed(f"response {sig.status} ({sig.reason or 'no audio'})")
            return bytes(pcm), " ".join(said)


def write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm)


async def run(keys: list[str], settings: Settings, audio_dir: Path = ep.AUDIO_DIR, connect=default_connect) -> int:
    messages, failed = all_messages(), 0
    for key in keys:
        patient_id, message = messages[key]
        try:
            pcm, said = await asyncio.wait_for(record(load_case(patient_id), message.text, settings, connect),
                                               TIMEOUT_SECONDS)
        except Exception as exc:
            failed += 1
            reason = str(exc) if isinstance(exc, RecordingFailed) else type(exc).__name__
            print(f"FAILED {key}: {reason}")
            continue
        path = audio_dir / f"{message.audio}.wav"
        write_wav(path, pcm)
        print(f"saved {key} -> {path.name} ({len(pcm) / 2 / SAMPLE_RATE:.1f} s)")
        if words(said) != words(message.text):
            print(f"  WARNING: the recording differs from the text. It said: {said}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--only", help="one message, e.g. case_01:sildenafil")
    what.add_argument("--all", action="store_true", help="every message that has no audio yet")
    ap.add_argument("--force", action="store_true", help="with --all: record again even if a file exists")
    args = ap.parse_args(argv)
    messages = all_messages()
    has_audio = {k: ep.read_audio(m.audio)[0] is not None for k, (_, m) in messages.items()}
    if not args.only and not args.all:
        for key in messages:
            print(f"{'audio  ' if has_audio[key] else 'missing'}  {key}")
        return 0
    if args.only and args.only not in messages:
        print(f"unknown message {args.only!r}; run without options to list them")
        return 2
    keys = [args.only] if args.only else [k for k in messages if args.force or not has_audio[k]]
    settings = get_settings()
    if not settings.upstream_configured:
        print("OPENAI_API_KEY / REALTIME_MODEL missing (backend/.env)")
        return 1
    return asyncio.run(run(keys, settings))


if __name__ == "__main__":
    raise SystemExit(main())
