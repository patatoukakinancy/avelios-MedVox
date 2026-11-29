# Backend

## Setup (PowerShell, from backend/)
1. `python -m venv .venv`
2. `.\.venv\Scripts\Activate.ps1`
3. `pip install -r requirements.txt`
4. Copy the keys from the root `.env.example` into `backend/.env` and fill in the values. Never commit `.env`.
   - Required: `OPENAI_API_KEY`, `REALTIME_MODEL` (for example `gpt-realtime-2.1` or `gpt-realtime-2.1-mini`).
   - Recommended: `TRANSCRIBE_MODEL=gpt-4o-mini-transcribe`. Without it there are no user transcripts in voice mode (and no `/evaluate` feedback after a voice consultation).
   - `TRANSCRIBE_LANGUAGE=en` (default, ISO-639-1). Set it to `none` to omit the field. `gpt-live-transcribe` expects `languages` instead, so use `none` with that model.
   - Optional, with defaults:
     - `MAX_SESSION_SECONDS=720`
     - `IDLE_TIMEOUT_SECONDS=90`
     - `MAX_OUTPUT_TOKENS=500`
     - `VAD_THRESHOLD=0.5` (raise it for noisy rooms)
     - `VAD_SILENCE_MS=500`
     - `VAD_PREFIX_PADDING_MS=300`
     - `REASONING_EFFORT=minimal`. Set it to `none` to omit reasoning.
     - Actor + director (tools the patient model can call; each tool turn costs one extra response):
       - `DIRECTOR_ENABLED=true`: the `appraise` tool and the rules director (`DIRECTOR_MODE=rules`, the only mode).
       - `REVEAL_TOOL_ENABLED=true`: the `reveal_fact` tool; locked facts are then absent from the prompt.
       - `TOOL_TIMEOUT_MS=2500`, `MAX_TOOL_ROUNDS=2`, `MAX_APPRAISE_PER_SESSION=10`, `MAX_REVEALS_PER_SESSION=20`.
       - `DEBUG_EVENTS=false`: sends `debug.*` events with fact ids to the client. For behavior_check only, never in a demo.
     - `LATENCY_LOG_PATH`: default `backend/logs/latency.jsonl`.
     - `EVAL_MODEL`: model for `POST /evaluate` (Responses API with strict JSON schema), for example `gpt-6-luna`. Empty means the route answers 502 `evaluation_failed` and the frontend shows no debrief. The key must be allowed to use this model too.
     - `EVAL_TIMEOUT_SECONDS=20` (capped at 25; the frontend waits 30). No retries.
     - `EVAL_REASONING_EFFORT=low`. Set it to `none` to omit the field. Use a value the model accepts.
     - `EVAL_MAX_OUTPUT_TOKENS=2000` (includes reasoning tokens).
     - `EPILOGUE_ENABLED=true`: the patient's voicemail after a consultation (`CONTRACT.md`, `epilogue`). Set it to `false` to switch it off. It also needs `REVEAL_TOOL_ENABLED`. The texts are in `backend/epilogues.json` (medical review pending).
     - `CORS_ORIGINS`: comma-separated allowed origins for the REST routes (`GET /patients`, `POST /evaluate`). Empty or unset means `http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000`. A wildcard `*` is ignored.
5. `python scripts/check_env.py` prints only whether each key is set, never its value.
6. `python -m pytest -q` runs offline against a fake upstream.

## Run
- `uvicorn app.main:app --reload`
- REST: `GET /patients`, `POST /evaluate` (checklist in `backend/rubric.json`; `hint` is model-only and never returned)
- WebSocket: `/ws/session?patient_id=case_01&mode=voice|text`. The protocol is in `../CONTRACT.md`.

## Smoke test (second window, server running)
- `python scripts/ws_smoke_test.py --patient case_01 --text "Hi, I'm the medical student. What brings you in today?"`
- Several turns in one session: repeat `--text`. Each turn appends a line to `backend/logs/latency.jsonl`.
- Busy check: start one smoke test with `--hold 20`, then start a second one while it runs. The second gets `error busy`.
- Every latency line shows `vad_silence_ms`. For voice turns, perceived latency = `ttfa_ms + vad_silence_ms`.

## Evaluation check (server running, costs one model call per transcript and repeat)
- `python scripts/eval_check.py`: 4 fixed transcripts, prints expected vs got per item, exits 1 on any mismatch.
- `python scripts/eval_check.py --repeat 3`: same, three times, and reports items whose turn changed between runs.

## Voicemail audio (costs API; without the files only the text is shown)
- `python scripts/make_epilogues.py` lists the messages and which have audio. No network, no cost.
- `python scripts/make_epilogues.py --only case_01:sildenafil` records one message with `REALTIME_MODEL` and the patient's own voice, into `backend/epilogues/`. Listen to it first.
- `python scripts/make_epilogues.py --all` records the missing ones; add `--force` to record all again. Check any "differs from the text" warning, listen to every file, then commit them.
- **After editing a text in `epilogues.json`, record that message again** (`--only`, or `--all --force`). `--all` alone skips messages that already have a file, so the old words would still be heard.
- `scripts/record_voicemails.cmd` does the same by double-click. It uses `backend/.env`, or else the one in a sibling `avelios-MedVox-backend` folder, and prints which one.

## Session behaviour
- Only one session can be active at a time.
- The session ends on whichever comes first:
  - `MAX_SESSION_SECONDS` passes (reason `timeout`).
  - `IDLE_TIMEOUT_SECONDS` passes without `text.send`, `interrupt` or detected speech (reason `idle`). `audio.append` alone does not count as activity.
- If voice setup fails, the backend retries in this order:
  1. Voice config.
  2. Voice config without reasoning.
  3. Text config.
  4. If all fail, the client gets `error upstream_closed`.

  `session.ready.mode` says which mode applies.
