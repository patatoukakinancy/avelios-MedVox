# Contract: Backend <-> Frontend

## Rule
Frontend only ever sees `public_card`. Hidden clinical facts never leave the backend.

## public_card
{ "display_name": str, "age": int, "sex": "female|male", "setting": str, "presenting_complaint": str, "difficulty": "easy|medium|hard", "estimated_minutes": int }

Source of this shape: `public_card` in `schema/patient_case.schema.json`.

## REST (implemented)
- GET /patients -> [{"patient_id": str, "public_card": {...}}], sorted by patient_id, public data only

## WebSocket  /ws/session?patient_id=<id>&mode=voice|text
Audio format: PCM16, 24 kHz, mono, base64 inside JSON.

Client -> server
- {"type":"audio.append","audio":"<base64>"}   voice mode; only send while the mic is actively in use (silence costs money)
- {"type":"text.send","text":"..."}
- {"type":"interrupt","played_ms":int}         send when the user barges in: how many ms of the current patient audio was actually played
- {"type":"session.end"}

Server -> client
- {"type":"session.ready","patient_public":{...public_card...},"mode":"voice|text"}   mode = the mode that actually applies (voice may fall back to text if the voice service rejects the setup)
- {"type":"speech.started"}                    STOP audio playback immediately and clear the queue
- {"type":"audio.delta","audio":"<base64>"}
- {"type":"transcript.delta","role":"user|patient","item_id":str,"text":str}
- {"type":"transcript.final","role":"user|patient","item_id":str,"text":str}
- {"type":"latency","turn":int,"ttfa_ms":int|null,"ttft_ms":int|null,"vad_silence_ms":int|null}   vad_silence_ms = configured VAD silence for voice turns (null for text turns); perceived latency = ttfa_ms + vad_silence_ms
- {"type":"error","code":str,"message":str}   codes so far: busy, bad_message, upstream_closed, upstream_error, not_found, budget_exhausted
- {"type":"session.ended","reason":"client|timeout|idle|budget|error","turns":int,"usage":{...}}
- {"type":"patient_state","emotion":"shocked|defensive|hurt","intensity":1..3,"trigger":"appraise"}   optional, additive: the patient's mood changed because of what the student just said (sent before that turn's `latency`). For an avatar only; carries no clinical data. The frontend may ignore it. Planned later: "emotion":"neutral" with "intensity":0 and "trigger":"decay" when the mood fades.

Debug-only, additive (sent only when the backend runs with DEBUG_EVENTS=1, which is off by default and never on for the demo, because fact ids are hidden case information; the frontend must ignore them):
- {"type":"debug.hello"}   once, right after session.ready: debug events are on
- {"type":"debug.reveal","fact_id":str,"ok":bool,"repeat":bool}   the patient model asked to reveal a locked fact (fact_id "" if the id was invalid). Used by scripts/behavior_check.py

The patient never speaks first. The first patient audio/text arrives only after the student's first message.

Only one session can be active at a time. Max session length is set by the backend.

## Planned (shapes to be agreed before implementation)
- POST /evaluate        -> structured history + rubric checklist
- POST /generate-case   -> new patient JSON from a clinical vignette