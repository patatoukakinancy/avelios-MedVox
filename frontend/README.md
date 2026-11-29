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
- A live voice consultation shows a video-call view (`CallStage.tsx`) instead of text, with the
  controls under the picture (`CallControls.tsx`): Mic, Camera, Record, Type, End. A border around
  the picture shows that the patient is talking, following playback. The server does not say when
  the student stops, so the ring around Mic follows the mic volume (`STUDENT_SPEECH_RMS`); it stays
  off while the patient's audio plays. Without an animated patient, a simple drawing that depends
  on `public_card.sex` is shown.
- The transcript appears when the session ends. A text consultation always shows it.
- "Type" (noisy room) turns the microphone off and sends typed questions with `text.send`
  in the same voice session; the patient still answers aloud.
- A timer runs during the session. At the end, a summary shows the duration and the response
  times from `latency` (`ttfa_ms + vad_silence_ms` for spoken questions, else the first output),
  against the 1.5 s target, with "Start again" for a new session with the same patient.
- The student's transcript can arrive after the patient's reply, so `speech.started` adds a "…" line
  that the transcript replaces in place. Unfilled lines are dropped at the end of the session, or
  after 20 s when the student speaks again.

## Camera and recording (voice mode)

- **Nothing starts by itself.** The camera and the recording each have a button, and a file
  reaches the computer only through "Save". Both stop when the call stops.
- Everything stays in the browser: no upload, no backend change, no extra API cost. Audio is
  still sent to the server only while the microphone is on.
- The student's picture is in the lower left corner of the patient's (`.self-view`).
- What a recording contains is fixed when it starts. **Camera off: sound only** (`.m4a`).
  **Camera on: video** (`.mp4`, 1280x720, about 8 MB a minute at most), with the student large and
  the patient small in the lower left corner (`video/drawCallFrame.ts`). While the camera is off
  during a video recording, the picture says "Camera off". WebM is used if the browser cannot
  write MP4.
- The student's voice is recorded only while the microphone is on. Typed questions are not heard.
- Recordings are kept in memory: unsaved ones are lost on leaving the consultation or the page.
- In a hidden tab the browser slows drawing down, so the video picture may freeze.
- A recording shows the student's face and voice: they decide whether to save or share it.

## Animated patient (voice mode)

- In a voice consultation the patient is animated in the browser, with lip-sync, facial
  expressions and body language. No API key, no per-minute cost, no extra OpenAI calls.
- Each patient is one 2D drawing, animated on a canvas (`avatar/puppet2d/`). Lip-sync is
  [HeadAudio](https://github.com/met4citizen/HeadAudio) (MIT), `avatar/lipSync.ts`.
- The patient's voice is still played by `audio/audioPlayer.ts`. With an avatar it is held back by
  0.1 s so that the mouth is not late; `interrupt.played_ms` allows for this.
- Body language comes from the patient's own words (`avatar/cues.ts`, plain rules). A gesture
  towards the body is a clinical sign: it is made only for "my chest / jaw / arm / knee / tummy"
  in a sentence with no negation. A hand moves only to the chest and jaw, and only when those
  drawings exist; otherwise the face and gaze react. Timing is estimated at 15 characters per
  second (`avatar/behaviour.ts`).
- Under the body language is the mood, from the server's `patient_state` message (CONTRACT.md).
  It lasts until the server changes it, and shows in the brows, eyes, gaze, mouth, blinking,
  head and shoulders. `avatar/moods.ts` says how each emotion looks: sadness is `hurt`, anxiety
  `worried`, anger `defensive`. Intensity 1 to 3 sets how strongly it shows, and
  `expressiveness` in `avatar/profiles.ts` how openly each patient shows it. A mood never
  moves a hand. The same rules hold for every patient, with no case information.
- When the student talks over the patient, the body language stops with the voice: the avatar
  is told by the same `speech.started` handling, not by the microphone level. The mood stays.
- A mood must not look like a sign of illness: faces stay symmetric, the skin never changes,
  the lids only drop a little, and breathing keeps its pace.
- `avatar/profiles.ts` sets each patient's drawings and manner. It reaches the browser: visible
  behaviour only, never a clinical fact.
- If a patient's drawing is missing, the earlier simple drawing is shown and the consultation
  works as before.

### Drawings

The six drawings are in `public/avatars/` and committed, so a checkout has everything the
patients need. Anything in that folder is served to the browser and copied into the build, so
keep nothing else there. Git ignores any other file in it.

| File (`<name>` = robert or margaret) | What it is |
|---|---|
| `<name>_base.png` | required: mouth closed, eyes open |
| `<name>_hand_chest.png` | optional: right hand on the chest |
| `<name>_hand_jaw.png` | optional: right hand on the side of the jaw |

- **Margaret's drawings show an invented person. Robert's show a real person**, and are published
  here on the team's confirmation that the person agreed to it, with the fictional medical history
  of the case. If that agreement is withdrawn, deleting the files is not enough: they stay in the
  git history, which then has to be rewritten, and copies may already exist elsewhere.
- The drawings are 896 x 1200, facing forward, with the mouth closed and the eyes open. Talking,
  blinking, gaze, eyelids, eyebrows, mouth shape, head and shoulder movement are all made from
  that one drawing: the lips part, the jaw drops, and the inside of the mouth and the creases of
  a frown are drawn by the code.
- A hand drawing is the base drawing with only the arm moved, aligned to within a few pixels. Only
  the arm's area is used (`hands` in `faces.ts`), with a soft join. The change of pose is a quick
  fade, not a moving arm.
- Where the face is in each drawing is written in `avatar/puppet2d/faces.ts`: a new patient or a
  different drawing needs its own entry, measured on that drawing.
- A drawing must not show signs of illness: the student could read them as clinical facts.
- Use a real face only with that person's consent, which must cover any upload to the tool that
  makes the drawing, the demo, the fictional medical history and, for a committed drawing,
  permanent publication in this public repository. A drawing that can be recognised counts.
  Never use a patient or a public figure. Remove brand logos.

### Trying it without cost

With `?transport=mock`, choose "Type": the mock repeats what you type as the patient's
words, so `My dad had a heart attack.` makes the patient look worried. A tag in front sets the
mood, as the server would: `[defensive 3] Leave it, doctor.`, `[hurt 2] It has been quiet.`,
`[worried 1] Is it serious?` or `[neutral] Right then.` (any emotion in CONTRACT.md, intensity
1 to 3). With the microphone on, your own speech is played back and drives the lip-sync. A test that reads pixels from the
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

## On another computer

1. Node.js 20.19 or later in the 20 line, or 22.12 or later. Python 3.11 or later for the backend.
2. `git checkout frontend` and `git pull` (the avatar work may not be on `main` yet).
3. In `frontend/`: `npm ci`.
4. Set up and start the backend as in `../backend/README.md`. It is needed even for the mock, for
   the patient list. Its `.env` holds the API key: set it up on that computer, never through git.
5. In `frontend/`: `npm run dev`, then open the printed address in Chrome or Edge, with
   `?transport=mock` first. Both patients should appear as drawings and move.
6. Run both servers on the computer you speak to, and open the page as `localhost`: over plain
   `http://` to another machine the browser does not give access to the microphone.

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
