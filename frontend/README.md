# MedVox frontend

React + TypeScript + Vite. The patient list comes from the backend (`GET /patients`).
The consultation can be Voice or Text (chosen before it starts; Voice is the default, see `DEFAULT_MODE`
in `src/App.tsx`). It talks to the real backend by default, **which uses the OpenAI API and costs money**.
Use `?transport=mock` for UI work.

## Voice mode

- Chrome or Edge, and preferably wired headphones.
- Audio is sent only while the microphone is on. Turning it off sends 1 s of silence first, so the
  server notices that the question has ended.
- With the mock, your own speech is played back to you (a rough volume-based stand-in for the backend).
- Talking over the patient stops playback and sends `interrupt` with `played_ms`. Audio arriving in the
  next 400 ms is dropped; this relies on the backend's `VAD_SILENCE_MS` being at least 400.
- If the server opens a text session instead (`session.ready.mode`), the UI switches to text.
- A live voice consultation shows a call view (`CallStage.tsx`) instead of text: a wave around
  whoever is talking. The patient's wave follows playback. The server does not say when the student
  stops, so the student's wave follows the mic volume (`STUDENT_SPEECH_RMS`); it stays off while the
  patient's audio plays. The patient's drawing depends on `public_card.sex`.
- The transcript appears when the session ends. A text consultation always shows it.
- "Type instead" (noisy room) turns the microphone off and sends typed questions with `text.send`
  in the same voice session; the patient still answers aloud.
- A timer runs during the session. At the end, a summary shows the duration and the response
  times from `latency` (`ttfa_ms + vad_silence_ms` for spoken questions, else the first output),
  against the 1.5 s target, with "Start again" for a new session with the same patient.
- The student's transcript can arrive after the patient's reply, so `speech.started` adds a "…" line
  that the transcript replaces in place. Unfilled lines are dropped at the end of the session, or
  after 20 s when the student speaks again.

## 3D patient (voice mode)

- In a voice consultation the patient is a 3D avatar with lip-sync, facial expressions and body
  language, drawn in the browser by [TalkingHead](https://github.com/met4citizen/TalkingHead) and
  [HeadAudio](https://github.com/met4citizen/HeadAudio) (both MIT). No API key, no per-minute cost,
  no extra OpenAI calls. The libraries are downloaded only when a voice consultation starts.
- The patient's voice is still played by `audio/audioPlayer.ts`. With an avatar it is held back by
  0.1 s so that the mouth is not late; `interrupt.played_ms` allows for this.
- Body language comes from the patient's own words (`avatar/cues.ts`, plain rules). A gesture
  towards the body is a clinical sign: it is made only for "my chest / jaw / arm / knee / tummy"
  in a sentence with no negation. The hand moves only to the chest and jaw; for the others the
  patient looks that way. Timing is estimated at 15 characters per second (`avatar/behaviour.ts`).
- `avatar/profiles.ts` sets each patient's avatar and manner. It reaches the browser: visible
  behaviour only, never a clinical fact.
- If the avatar file is missing or 3D cannot start, the earlier drawing is shown and the
  consultation works as before.

### Avatar files

Put them in `public/avatars/`. They are not committed, so every computer needs its own copy.

| File | Patient |
|---|---|
| `case_01.glb` | Robert Hayes |
| `placeholder.glb` | Margaret Collins, until she has her own |

- Placeholder (CC0, about 37 MB): download
  `https://raw.githubusercontent.com/met4citizen/TalkingHead/main/avatars/mpfb.glb` and save it as
  `placeholder.glb`. The other sample avatars in that repository are for non-commercial use.
- Your own avatar must be a GLB with a Mixamo-compatible rig, the 52 ARKit blendshapes and the
  Oculus visemes (`viseme_*`). Check the creator's terms before using it.
- Use a real face only with that person's consent, which must cover any upload to the avatar
  creator, the demo, and the fictional medical history. Never use a patient or a public figure.
- Hand positions were tuned on the placeholder. For an avatar with other proportions, check the
  chest and jaw gestures and adjust `HAND_TARGETS` in `avatar/gestures.ts`.

### Trying it without cost

With `?transport=mock`, choose "Type instead": the mock repeats what you type as the patient's
words, so `My chest feels tight.` shows the chest gesture. With the microphone on, your own speech
is played back and drives the lip-sync.

## History-taking feedback (`POST /evaluate`)

- Requested once when a consultation with at least 3 questions ends (`Debrief.tsx`); "Try again"
  after a failure. It shows the covered and missed checklist items and a history made only of
  quotes from the transcript.
- With `?transport=mock` there is no request: a `[mock]` result is shown.
- While the backend has no `/evaluate` route (404/405 without an `error` body), the section is hidden.

## Mock or real consultation

- `http://localhost:5173/` connects to the backend (`/ws/session`).
- `http://localhost:5173/?transport=mock` uses the fake patient (the patient list still comes from the backend).
- The default is `DEFAULT_TRANSPORT` in `src/session/selectTransport.ts`.

In dev builds, every server message is logged with `console.debug` (enable "Verbose" in the browser console).

## Commands

```
npm install
npm run dev     # http://localhost:5173
npm run build   # type-check + production build
npm run lint
```

- The backend must be running on port 8000 (see `backend/README.md`). In dev, Vite proxies `/patients` and `/ws` to it.
- WS and API shapes: `../CONTRACT.md` (mirrored in `src/protocol.ts`).
- Only `public_card` data belongs here. Never import from `../cases/`.
