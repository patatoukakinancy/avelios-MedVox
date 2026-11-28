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

## Animated patient (voice mode)

- In a voice consultation the patient is animated in the browser, with lip-sync, facial
  expressions and body language. No API key, no per-minute cost, no extra OpenAI calls.
  - **Both patients are 2D**: one drawing each, animated on a canvas (`avatar/puppet2d/`).
  - Lip-sync: [HeadAudio](https://github.com/met4citizen/HeadAudio) (MIT), `avatar/lipSync.ts`.
  - A 3D avatar with [TalkingHead](https://github.com/met4citizen/TalkingHead) (MIT) is still
    supported (`kind: '3d'` in `avatar/profiles.ts`), but no patient uses it now.
- The patient's voice is still played by `audio/audioPlayer.ts`. With an avatar it is held back by
  0.1 s so that the mouth is not late; `interrupt.played_ms` allows for this.
- Body language comes from the patient's own words (`avatar/cues.ts`, plain rules). A gesture
  towards the body is a clinical sign: it is made only for "my chest / jaw / arm / knee / tummy"
  in a sentence with no negation. A hand moves only to the chest and jaw (in 2D only when those
  drawings exist); otherwise the face and gaze react. Timing is estimated at 15 characters per
  second (`avatar/behaviour.ts`). `behaviour.ts` drives both kinds of avatar.
- `avatar/profiles.ts` sets each patient's avatar and manner. It reaches the browser: visible
  behaviour only, never a clinical fact.
- If an avatar's files are missing or it cannot start, the earlier simple drawing is shown and the
  consultation works as before.

### Avatar files

Put them in `public/avatars/`. They are not committed, so every computer needs its own copy.
Anything in that folder is served to the browser and copied into the build.

| File | Patient |
|---|---|
| `robert_base.png` | Robert Hayes, required |
| `margaret_base.png` | Margaret Collins, required (an invented person) |
| `<name>_hand_chest.png` | optional: right hand on the chest (not yet tried) |
| `<name>_hand_jaw.png` | optional: right hand on the jaw (not yet tried) |

- The drawings are 896 x 1200, facing forward, with the mouth closed and the eyes open. Talking,
  blinking, eyebrows, smile and head movement are all made from that one drawing: the lips part,
  the jaw drops, and the inside of the mouth is drawn by the code.
- Where the face is in each drawing is written in `avatar/puppet2d/faces.ts`: a new patient or a
  different drawing needs its own entry, measured on that drawing. Of a hand drawing only the
  arm's area is used.
- A drawing must not show signs of illness: the student could read them as clinical facts.
- A 3D avatar must be a GLB with a Mixamo-compatible rig, eye bones, the 52 ARKit blendshapes and
  the Oculus visemes (`viseme_*`). An Avaturn "T1" avatar has a static face and will not work.
  Hand positions are tuned on TalkingHead's `mpfb.glb` sample (`HAND_TARGETS` in `avatar/gestures.ts`).
- Use a real face only with that person's consent, which must cover any upload to the tool that
  makes the avatar or drawing, the demo, and the fictional medical history. A drawing that can be
  recognised counts. Never use a patient or a public figure. Remove brand logos.

### Trying it without cost

With `?transport=mock`, choose "Type instead": the mock repeats what you type as the patient's
words, so `My dad had a heart attack.` makes the patient look worried. With the microphone on,
your own speech is played back and drives the lip-sync. A test that reads pixels from the 2D
patient's canvas slows the page badly; the app never does.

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
