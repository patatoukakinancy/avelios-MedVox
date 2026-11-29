# Contract: Backend <-> Frontend

## Rule
Frontend only ever sees `public_card`. Hidden clinical facts never leave the backend.
Exceptions:
1. The `epilogue` message (see WebSocket), sent only once the consultation is over. Only the content of that message may leave.
2. The teacher tools: the draft returned by POST /generate-case, and the patient file of GET /cases/{patient_id}, which is off unless the backend runs with TEACHER_VIEW=1. The student view never shows or requests either.

## public_card
{ "display_name": str, "age": int, "sex": "female|male", "setting": str, "presenting_complaint": str, "difficulty": "easy|medium|hard", "estimated_minutes": int }

Source of this shape: `public_card` in `schema/patient_case.schema.json`.

## REST (implemented)
- GET /patients -> [{"patient_id": str, "public_card": {...}, "deletable": bool}], sorted by patient_id, public data only. `deletable` is false for the built-in patients (case_01, case_02)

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
- {"type":"epilogue","outcome":"missed|caught","text":str,"takeaway":str,"audio":str|null,"audio_mime":"audio/mpeg|audio/wav"}   optional, additive: a voicemail from the patient a few days later. Sent at most once, immediately BEFORE `session.ended` (the frontend closes the socket on `session.ended`), and it may not be sent at all: only after at least 3 turns, when the session ends with reason "client" or "timeout", the reveal tool was on (otherwise the backend cannot tell what came out) and EPILOGUE_ENABLED is not off. `outcome` "missed" = a key hidden detail did not come out. `text` = what the patient says; `takeaway` = why it mattered. `audio` = the whole MP3 or WAV file, base64, or null (then only the text is shown). It reveals hidden case information on purpose, so it is never sent while the consultation is running. The frontend may ignore it.
- {"type":"patient_state","emotion":"neutral|shocked|defensive|hurt|worried|relieved|warm|embarrassed","intensity":0..3,"trigger":"appraise|student|barge_in|decay"}   optional, additive, avatar only, no clinical data; the frontend may ignore it and must ignore unknown values. intensity 0 only with emotion "neutral". trigger appraise: sent before that turn's latency. student: text mode before the reply, voice mode when the student's transcript arrives. barge_in: when repeated interruptions are detected. decay: after the reply's latency, when the mood fades a level or returns to neutral.

Debug-only, additive (sent only when the backend runs with DEBUG_EVENTS=1, which is off by default and never on for the demo, because fact ids are hidden case information; the frontend must ignore them):
- {"type":"debug.hello"}   once, right after session.ready: debug events are on
- {"type":"debug.reveal","fact_id":str,"ok":bool,"repeat":bool}   the patient model asked to reveal a locked fact (fact_id "" if the id was invalid). Used by scripts/behavior_check.py

The patient never speaks first. The first patient audio/text arrives only after the student's first message.

Only one session can be active at a time. Max session length is set by the backend.

## POST /evaluate  (implemented)
Sent by the frontend after a consultation. Stateless: the backend stores nothing.
The model writes no text: it only says which student question covered each checklist item.

Request
{ "patient_id": str, "transcript": [{"role": "user|patient", "text": str}] }
- At most 200 lines, at most 2000 characters each. No empty lines and no "…" placeholders.
- The frontend asks only when the transcript has at least 3 "user" lines.

Response 200
{ "patient_id": str, "items": [{"item_id": str, "section": str, "label": str, "critical": bool, "turn": int|null}] }
- All items (general and case-specific) are returned. `turn` = 0-based index in the request `transcript` of the "user" line that covered the item, or null if it was missed.
- The backend accepts from the model only known item_ids and indexes of "user" lines; anything else becomes null.
- section: presenting_complaint, associated_symptom, pertinent_negative, past_medical_history, medication, allergy, family_history, social_history, ideas_concerns_expectations
- The rubric is backend/rubric.json (general history-taking items, the same for every patient) plus the patient's own `osce_behavior.rubric_extra` items, if the case has any (disease-specific, e.g. "Asked whether it is worse at night"). Labels describe what to ask and hold no patient information. The response shape is unchanged: the frontend just receives more items, so the count of items can differ per patient.
- The model name comes from EVAL_MODEL; if it is unset the result is evaluation_failed.

Errors: { "error": {"code": str, "message": str} }
- 400 bad_request (also instead of FastAPI's default 422), 404 not_found (unknown patient_id), 502 evaluation_failed
- A 404 or 405 without an "error" body means the route does not exist; the frontend then leaves the debrief out.

The frontend derives the score, the missed items and the history (the student's question plus the patient lines that follow it, quoted verbatim) from this response.

## POST /generate-case and POST /cases  (implemented, teacher tool; CHANGE: added in this update, additive)
Needs GENERATE_MODEL on the backend. Used by the frontend's teacher screen ("Create new patient" in the teacher view). No login: they are as open as the other routes.

POST /generate-case: drafts a new patient from a description. Writes nothing.
Request { "vignette": str (20-4000 chars), "age"?: int, "sex"?: "female|male", "persona"?: "stoic_downplayer|anxious_talker|generic", "difficulty"?: "easy|medium|hard" }
Response 200 { "case": {full case JSON, see schema/patient_case.schema.json}, "problems": [str], "notice": str }
- `case.patient_id` is only a preview of the next free id. `problems` lists quality rules still broken (e.g. a locked fact without reveal_patterns); POST /cases refuses the case until it is empty.
- A draft with problems gets one retry. If the retry fails or runs out of time and the first draft was schema-valid, the response is 200 with that first draft and its `problems`.
- The case contains hidden clinical facts: this is for the teacher's review screen only, never for the student view.
- A teacher may freely change disease, age, sex, setting, personality, voice and facts. Medical accuracy is the teacher's responsibility: the notice says the case is AI-generated and not medically reviewed.

POST /cases: saves a reviewed (and possibly edited) case. Body = the case JSON; any patient_id/schema_version in it is ignored.
Response 201 { "patient_id": "case_NN", "public_card": {...} }, next free id. The case is then listed by GET /patients and playable at once.
`avoid_terms` is saved cleaned: lowercased, without duplicates or everyday words; an empty list is dropped. GET /patients leaves out a case file it cannot load.
New patients have no drawn avatar; the frontend falls back to the generic one.

Errors: { "error": {"code": str, "message": str} }; for invalid_case also "problems": [str]
- 400 bad_request, 422 invalid_case (model output or saved case failed the schema or quality rules), 502 generation_failed (not configured, model error or timeout), 409 case_limit (all 100 ids used)

Case schema addition (additive, optional): `osce_behavior.persona` = "stoic_downplayer|anxious_talker|generic". case_01 and case_02 keep their built-in personas when it is absent.
Further backend-only, optional additions to `osce_behavior` (never in the patient prompt, never sent to the frontend):
- `avoid_terms`: [str], medical words this patient must never say about their own symptoms (checked by the case lint and by scripts/behavior_check.py).
- `rubric_extra`: [{id, section, label, critical, hint?}], up to 12 disease-specific feedback items.
A generated draft always has both; a saved case does not need them.

## GET /cases/{patient_id}  (implemented, teacher tool; additive; CHANGE to the public_card rule)
The teacher's patient file. **It holds hidden clinical facts.** There is no login, so while it is switched on, **anyone who can reach the server can read them** (the built-in patients' too). It is off by default; keep it off while students are being assessed. No model is called.

200 (with `Cache-Control: no-store`), exactly these fields:
{ "patient_id": str, "public_card": {...},
  "clinical_background": { "occupation": str, "social_context": str, "facts": [{ "id", "category", "truth", "patient_says", "disclosure", "first_answer"?, "reveal_when"? }] },
  "osce_behavior": { "personality", "speaking_style", "emotional_state", "opening_line", "ideas_concerns_expectations": { "ideas", "concerns", "expectations" }, "question_for_doctor" } }
Never sent: reveal_patterns, voice, emotional_cues, reaction_to_plan, unknown_question_response, persona, avoid_terms, rubric_extra.

Errors: 403 teacher_view_off (TEACHER_VIEW is not set; the same for every id), 400 bad_request, 404 not_found. Errors use { "error": {"code": str, "message": str} }.

## DELETE /cases/{patient_id}  (implemented, teacher tool; additive)
Deletes a saved case for good. No body. No login: it is as open as the other routes (the teacher view in the frontend is not access control).
- 204 deleted (no body). The case is gone from GET /patients at once; a consultation that is already running is not affected.
- The id of a deleted case can be given to a later POST /cases.
- 403 protected_case for the built-in patients: their voicemail, persona and avatar are tied to the id, so a new case with that id would inherit them.
- 400 bad_request (not a case_NN id), 404 not_found. Errors use { "error": {"code": str, "message": str} }.

## /submissions: recordings sent to the teacher  (implemented; additive)
A recording leaves the browser only when the student presses "Send to teacher". No login and no database: the backend keeps one media file and one JSON file per submission, and **whoever can reach the server can see all of them** (the student view only filters by what that browser sent). Run it only on a local or trusted network. No model is called: these routes cost nothing.

Submission = { "id": str (32 hex), "patient_id": str, "patient_name": str, "student_name": str|null, "kind": "audio|video", "seconds": int, "bytes": int, "created_at": str (ISO 8601 UTC), "comment": str|null, "commented_at": str|null }
`patient_name` is taken by the server from the public_card when the recording arrives, so it stays right if the case is later deleted.

- POST /submissions?patient_id=<id>&kind=audio|video&seconds=<int>&student_name=<optional, up to 60 chars> : the body is the recording itself (not multipart, not JSON). Content-Type: audio/mp4, audio/webm, video/mp4 or video/webm (codec parameters are allowed) and it must match `kind`. -> 201 Submission
- GET /submissions -> [Submission], newest first
- GET /submissions/{id}/media -> the file, with Range support; 404 not_found
- PUT /submissions/{id}/comment { "comment": str (1-2000 chars) } -> 200 Submission; replaces an earlier comment

Errors: { "error": {"code": str, "message": str} }: 400 bad_request, 404 not_found, 409 submission_limit (50 kept), 413 too_large (over 200 MB). There is no delete route: remove files from backend/submissions/ by hand.

## Planned (shapes to be agreed before implementation)
- Per-case rubric (the rubric is still one generic file); structured history extraction from the talk