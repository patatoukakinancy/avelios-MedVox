# MedVox: Standardized Patient Voice Simulator

> 🏆 **This project was created at [hackaTUM 2026](https://hack.tum.de/) (November 2026), for the Avelios challenge "VIP – Virtual Interview Patient": _give every future doctor a patient to practise on_.**
> It was built as a 36-hour hackathon project.

A voice patient that medical students can talk to, to practise history-taking in English.

## Table of Contents
- [Application Description](#application-description)
- [User Roles](#user-roles)
- [App Usage Instructions](#app-usage-instructions)
- [Patients](#patients)
- [Repository Structure](#repository-structure)
- [System Architecture](#system-architecture)
- [System Requirements](#system-requirements)
- [Software Patterns](#software-patterns)
- [Algorithms](#algorithms)
- [Installation](#installation)
- [Running the Application](#running-the-application)
- [API Documentation](#api-documentation)
- [Testing](#testing)
- [Repository Statistics](#repository-statistics)
- [Privacy, Safety and Known Limitations](#privacy-safety-and-known-limitations)
- [Contribution](#contribution)
- [License](#license)

## Application Description

Simulated-patient actors are a bottleneck in medical training: many students need to practise history-taking, while actors are paid by the hour and hard to schedule. MedVox aims to offer practice on demand, as often as the student wants.

**MedVox** is a web application in which a medical student interviews a simulated patient, by voice or by text. The patient answers like a real person: briefly, in everyday words, with a personality of their own, and without volunteering clinical details that the student has not asked about.

The application allows:

- Holding a live **voice consultation** with natural turn-taking, including talking over the patient
- Holding a **text consultation** (for UI work, testing or when voice is not available)
- **Selective disclosure:** a broad question gets a vague answer, and some details come out only when the student asks specifically
- **Distinct personalities** and emotional reactions to how the student behaves (empathy, rushing, blame, bad news)
- **Emotion in the voice:** the patient's tone and speaking speed can change with their mood
- A patient that **speaks and understands English**, and is instructed to ask the student to repeat anything said in another language
- An **animated 2D patient** with lip-sync, facial expressions and body language
- **History-taking feedback** after the consultation: which checklist items were covered and which were missed
- A **patient voicemail** a few "days later", which may follow a consultation and shows why a detail mattered
- **Recording** a consultation (audio or video), sending it to a teacher and receiving a written comment
- **Creating new patients** from a short description, with AI-assisted drafting and teacher review

> ⚠️ MedVox is an educational prototype. The patients and their medical histories are fictional, and medical review of the content is still pending. It is **not** a medical device and must not be used for diagnosis or clinical decisions.

## User Roles

The interface has two views, chosen with the switch at the top of the page.

### 1. Student
- Choose a patient and hold a voice or text consultation
- Get history-taking feedback after the consultation
- Record a voice consultation, save the file or send it to the teacher
- View their own sent recordings and the teacher's comments

### 2. Teacher
- Create new patients (AI draft or written by hand), then review and edit them before saving
- Open a patient file, including the hidden clinical facts
- Try out any patient
- Delete patients that were created in the app (the built-in patients are protected)
- Watch or listen to student recordings and comment on them

**Note:** There is no login. The role switch only changes what the interface shows; it is **not** access control. See [Privacy, Safety and Known Limitations](#privacy-safety-and-known-limitations).

## App Usage Instructions

### 1. Starting a consultation
- In the **Student** view, choose **Voice** (default) or **Text**.
- Press **Start consultation** on a patient card.
- The patient never speaks first. Greet your patient to begin.
- For voice mode, use Chrome or Edge, and preferably wired headphones.

### 2. During a voice consultation
The patient appears in a video-call view. The controls are under the picture:

| Control | What it does |
|---|---|
| **Mic** | Turns the microphone on or off. Audio is sent only while it is on. |
| **Camera** | Shows your own picture next to the patient. |
| **Record** | Records the call: sound only with the camera off, video with the camera on. |
| **Type** | For noisy rooms: you type your questions and the patient still answers aloud. |
| **End** | Ends the consultation. |

You can interrupt the patient at any time, just by speaking. The transcript appears when the session ends. A text consultation shows it throughout.

### 3. After the consultation
- A **summary** shows the duration and the patient's response times.
- **History-taking feedback** is created when you asked at least 3 questions. It lists the missed items (important ones first), the covered items with the question that covered each one, and the history you collected, quoted from the transcript.
- The patient may leave a **voicemail**.
- Press **Start again** to repeat the consultation with the same patient.

### 4. Recordings and feedback
- After the consultation, press **Save** to download a recording, or **Send to teacher** to share it (your name is optional).
- Nothing is uploaded unless you press **Send to teacher**. Unsaved recordings are lost when you leave the page.
- Open **My recordings and feedback** to read the teacher's comments.

### 5. Creating a new patient (Teacher)
- Switch to the **Teacher** view and select **Create new patient**.
- Describe the patient (or pick a suggestion) and optionally set age, sex, persona and difficulty. You can also write the case yourself.
- **Review and edit** the draft in the form or in the JSON editor. AI-generated cases are not medically reviewed: the teacher is responsible for medical accuracy.
- Save the patient. A case can be saved only when it passes the schema and quality checks. It is playable at once.

### 6. Managing patients and recordings (Teacher)
- Click a patient card to open the **patient file**, and use **Try this patient** to talk to the patient.
- Delete a patient that was created in the app with the **×** button on its card.
- Open **Student recordings** to review what students sent and save a comment.

## Patients

Two patients are built in. The table shows only what a student is allowed to see before the consultation.

| Patient | Age, sex | Presenting complaint | Difficulty | Time | Manner |
|---|---|---|---|---|---|
| **Robert Hayes** | 58, male | Chest discomfort | Medium | about 10 min | Stoic, downplays things |
| **Margaret Collins** | 67, female | Tiredness and getting out of breath | Hard | about 12 min | Warm, chatty, anxious |

Patients created by a teacher use a generic drawing and have no voicemail.

> 🙈 **Students, spoiler warning:** the files in `cases/` and `schema/`, and some of the backend files and docs, contain the hidden clinical information. Do not read them before practising.

## Repository Structure

### Main Directories

- **`backend/`**: Python/FastAPI server
  - `app/`: application code
    - `main.py`: REST routes and the WebSocket endpoint
    - `session.py`: the relay between the browser and the realtime model
    - `realtime_adapter.py`, `eval_adapter.py`, `gen_adapter.py`: all provider-specific API shapes
    - `prompt.py`, `reactions_block.md`: builds the patient's system prompt
    - `tools.py`: the `reveal_fact` and `appraise` tools, the reveal gate and the language gate
    - `director.py`, `personas.py`, `mood.py`: how the patient reacts and feels
    - `ledger.py`, `latency.py`: consistency and latency logging
    - `evaluate.py`: history-taking feedback
    - `case_generator.py`, `case_lint.py`, `cases.py`, `models.py`: patient cases
    - `epilogue.py`: the voicemail after a consultation
    - `submissions.py`: recordings sent to the teacher
    - `config.py`: settings from environment variables
  - `tests/`: offline test suite (runs against a fake upstream)
  - `scripts/`: environment check, smoke test, live behaviour and evaluation checks, voicemail recording
  - `docs/`: architecture notes
  - `epilogues/`, `epilogues.json`: voicemail audio and texts
  - `rubric.json`: the general history-taking checklist
- **`frontend/`**: React + TypeScript + Vite web app
  - `src/screens/`: patient selection, consultation, patient file, patient creation, recordings
  - `src/components/`: call view, controls, debrief, summary and other UI parts
  - `src/session/`: session state, WebSocket transport and mock transport
  - `src/audio/`: microphone capture and audio playback
  - `src/avatar/`: the animated 2D patient (drawing, lip-sync, gestures, moods)
  - `src/video/`: camera and call recording
  - `src/teacher/`: the patient case editor
  - `src/api/`: REST clients
  - `public/avatars/`: patient drawings (see the notes on them in [frontend/README.md](frontend/README.md))
- **`cases/`**: one JSON file per patient
- **`schema/`**: the patient case JSON schema, the system prompt template and the medical sources
- **[`CONTRACT.md`](CONTRACT.md)**: the single source of truth for the WebSocket protocol and API shapes

## System Architecture

The browser talks only to the backend. The backend is the only part that holds the OpenAI API key and talks to OpenAI.

```mermaid
flowchart LR
    subgraph Browser["Browser (React)"]
        UI["Screens and call view"]
        AUDIO["Mic capture and playback"]
        AVATAR["2D avatar and lip-sync"]
    end

    subgraph Backend["Backend (FastAPI)"]
        RELAY["SessionRelay"]
        RULES["Reveal gate, director, mood"]
        REST["REST routes"]
        FILES[("Case files and recordings")]
    end

    subgraph OpenAI["OpenAI"]
        RT["Realtime API: the patient"]
        RESP["Responses API: feedback and case drafts"]
    end

    AUDIO <-->|"WebSocket /ws/session"| RELAY
    RELAY -->|"patient_state"| AVATAR
    UI -->|"HTTP"| REST
    RELAY <-->|"WebSocket"| RT
    RELAY <--> RULES
    REST --> RESP
    REST <--> FILES
    RELAY --> FILES
```

**Trust boundary:** in the student view, the browser receives only a patient's `public_card`, plus transcripts and audio. Hidden clinical facts stay on the backend. The two exceptions, both described in [`CONTRACT.md`](CONTRACT.md), are the voicemail (sent only after the consultation has ended) and the teacher tools.

### How a Locked Detail Is Revealed

The wording of a **locked** fact is not in the model's prompt. The model has to ask for it, and the server decides.

```mermaid
sequenceDiagram
    participant S as Student
    participant B as Backend
    participant M as Realtime model

    S->>B: Question (voice or text)
    B->>M: Forward the question
    M->>B: reveal_fact(id)
    B->>B: Does the question match the fact's reveal patterns?
    alt Match
        B->>M: The full detail
    else No match
        B->>M: Only the vague first answer
    end
    M->>B: Spoken or written reply
    B->>S: Audio and transcript
```

More detail: [backend/docs/patient_architecture.md](backend/docs/patient_architecture.md). That document is a snapshot, and parts of it are older than the current code.

## System Requirements

- **Python**: 3.11 or later
- **Node.js**: 20.19 or later in the 20 line, or 22.12 or later
- **Browser**: Chrome or Edge for voice mode
- **Hardware**: a microphone (wired headphones recommended); a camera is optional
- **OpenAI API key** with access to the models you configure (needed for real consultations, feedback and case drafting)
- **Operating System**: Windows, macOS or Linux

### Tech Stack

| Part | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn, Pydantic v2, jsonschema, websockets, python-dotenv |
| Frontend | React 19, TypeScript, Vite, HTML canvas, Web Audio API |
| AI | OpenAI Realtime API (patient), OpenAI Responses API (feedback and case drafts) |
| Lip-sync | [HeadAudio](https://github.com/met4citizen/HeadAudio) (MIT) |
| Tooling | pytest, oxlint |

## Software Patterns

- **Contract-first design:** [`CONTRACT.md`](CONTRACT.md) defines every message and route shared by the backend and the frontend.
- **Relay (Proxy):** `SessionRelay` sits between the browser and the realtime model, so the API key and the hidden facts never reach the browser.
- **Adapter:** provider-specific shapes live only in `realtime_adapter.py`, `eval_adapter.py` and `gen_adapter.py`; for example, `evaluate.py` is provider-agnostic.
- **Actor and Director:** the language model is the *actor*. A rules-based *director* with no LLM tells it **how** to speak, never what is medically true.
- **Server-side gating:** the model proposes to reveal a locked fact and the server confirms or refuses it.
- **Data-driven patients:** each patient is a JSON file validated against a schema, so a new patient needs no new code.
- **Interchangeable transports:** the frontend uses either the real WebSocket transport or a mock transport behind the same interface.
- **Reducer-based state:** the consultation state is updated from server messages in `sessionReducer.ts`.
- **Dependency injection for tests:** the upstream connection, settings and model calls can be replaced, so the tests run offline.

## Algorithms

### Selective Disclosure
- **Disclosure levels:** every fact is `spontaneous`, `open_question`, `direct_question` or `specific_follow_up`.
- **Reveal gate:** a locked fact is released only if the student's last line matches that fact's `reveal_patterns`. On anything else the gate fails closed.
- **Language gate:** detects non-English input (non-Latin script, or German, French, Spanish or Italian stopwords). In text mode the patient asks the student to repeat; in voice mode no locked fact is released.

### Patient Behaviour
- **Rules director:** a deterministic table maps persona, type of event and severity to a speaking-style directive.
- **Mood state machine:** the director's output, a regex classifier of the student's line, repeated interruptions and gradual decay set the patient's emotion and intensity. It can also adjust the speaking speed, and it never unlocks facts.

### Real-time Conversation
- **Voice activity detection (VAD):** server-side detection of when the student has finished speaking, with configurable thresholds.
- **Barge-in handling:** when the student interrupts, the current reply is cancelled and the model's context is truncated to the audio that was actually played.
- **Latency measurement:** the time to first audio and first text is measured per turn.

### Quality and Evaluation
- **Consistency ledger:** after each reply, checks that numbers and medicine names are ones the patient is allowed to know. It only logs violations.
- **Feedback validation:** the evaluation model writes no text. It only returns which student question covered each checklist item. The server accepts only known item ids and the indexes of student lines; labels come from the rubric.
- **Case linting:** generated and edited cases are checked against the schema and quality rules. A flawed draft gets one retry.

### Avatar
- **Lip-sync** driven by the patient's audio.
- **Rule-based body language** from the patient's own words, with safeguards so that a gesture or expression does not add a clinical sign that the patient did not report.

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/patatoukakinancy/avelios-MedVox.git
cd avelios-MedVox
```

### 2. Check the Requirements

```bash
python --version   # 3.11 or later
node --version     # 20.19+ (20 line) or 22.12+
```

### 3. Set Up the Backend

Windows (PowerShell):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS or Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4. Configure the Environment

Create `backend/.env`, using the keys in the `.env.example` file in the repository root. **Never commit `.env`.** The key is used only by the backend.

| Variable | Needed for | Notes |
|---|---|---|
| `OPENAI_API_KEY` | everything that calls a model | required |
| `REALTIME_MODEL` | consultations | required, for example `gpt-realtime-2.1` |
| `TRANSCRIBE_MODEL` | your lines in voice transcripts, and therefore feedback after a voice consultation | recommended |
| `EVAL_MODEL` | history-taking feedback | without it, no feedback is shown |
| `GENERATE_MODEL` | AI drafting of new patients | falls back to `EVAL_MODEL` |

Session limits, VAD tuning, feature switches and CORS settings are optional. See [backend/README.md](backend/README.md) and `backend/app/config.py`.

To check which keys are set (values are never printed), run from `backend/`:

```bash
python scripts/check_env.py
```

### 5. Set Up the Frontend

From the repository root:

```bash
cd frontend
npm ci
```

## Running the Application

> 💰 **Cost warning:** real consultations, feedback and case drafting use the OpenAI API and cost money.

Open two terminals.

**Terminal 1: backend** (from `backend/`, with the virtual environment active)

```bash
uvicorn app.main:app --reload
```

**Terminal 2: frontend** (from `frontend/`)

```bash
npm run dev
```

Then open one of these addresses in Chrome or Edge:

| Address | Behaviour |
|---|---|
| `http://localhost:5173/` | Real patient (**costs money**) |
| `http://localhost:5173/?transport=mock` | Fake patient and fake feedback for the consultation. The backend must still run, because the patient list comes from it. |

The mock replaces only the consultation and its feedback. Other features, such as AI case drafting, still go to the real backend.

In development, Vite forwards the API and WebSocket requests to the backend on port 8000. Open the page as `localhost`: browsers do not give microphone access to a page served over plain `http://` from another machine.

### Session Rules
- Only **one consultation** can be active at a time.
- By default, a session ends after 12 minutes, or after 90 seconds without activity.
- If the voice setup fails, the backend can fall back to a text session.

## API Documentation

The full specification, including limits and error formats, is in [**`CONTRACT.md`**](CONTRACT.md). While the backend runs, FastAPI also lists the REST routes at `http://127.0.0.1:8000/docs`. Several routes read the request body directly, so use `CONTRACT.md` for the request shapes.

### REST

| Method and path | Description |
|---|---|
| `GET /patients` | List patients (public data only) |
| `POST /evaluate` | History-taking feedback for a transcript |
| `POST /generate-case` | Teacher: draft a new patient (saves nothing) |
| `POST /cases` | Teacher: save a reviewed patient |
| `GET /cases/{patient_id}` | Teacher: the patient file, **including hidden facts** |
| `DELETE /cases/{patient_id}` | Teacher: delete a patient created in the app |
| `POST /submissions` | Student: send a recording |
| `GET /submissions` | List the sent recordings |
| `GET /submissions/{id}/media` | Play or download a recording |
| `PUT /submissions/{id}/comment` | Teacher: comment on a recording |

### WebSocket

`/ws/session?patient_id=<id>&mode=voice|text` (audio: PCM16, 24 kHz, mono, base64 inside JSON)

| Direction | Message types |
|---|---|
| Client to server | `audio.append`, `text.send`, `interrupt`, `session.end` |
| Server to client | `session.ready`, `speech.started`, `audio.delta`, `transcript.delta`, `transcript.final`, `latency`, `patient_state`, `epilogue`, `error`, `session.ended` |

Debug-only messages are off by default and must stay off in a demo, because they expose hidden case information.

## Testing

### Backend
From `backend/`. The tests are written to run against a fake upstream, without network calls to a model.

```bash
python -m pytest -q
```

> Note: importing the application loads `backend/.env` if the file exists.

### Frontend
From `frontend/`:

```bash
npm run build   # type check and production build
npm run lint
```

### Live Checks (cost money)
Run these from `backend/`. They need the backend running with a configured API key.

```bash
python scripts/ws_smoke_test.py --patient case_01 --text "Hi, I'm the medical student. What brings you in today?"
python scripts/behavior_check.py   # scripted conversations: leaks, unlocks, length, jargon, staying in role
python scripts/eval_check.py       # fixed transcripts, compares expected and actual feedback
```

## Repository Statistics

Snapshot taken during hackaTUM 2026. Line counts cover tracked files and include comments and blank lines.

### Code Metrics

| Part | Files | Lines |
|---|---|---|
| Backend application (`backend/app`, Python) | 21 | 4,094 |
| Backend tests (`backend/tests`, Python) | 33 | 6,776 |
| Backend scripts (`backend/scripts`, Python) | 7 | 1,932 |
| Frontend (`frontend/src`, TypeScript) | 64 | 6,656 |
| Frontend styles (`frontend/src`, CSS) | 1 | 1,617 |

### Tests
- **Backend test modules:** 31
- **Backend test functions:** 506 (parameterised tests run as more than one case)
- **Offline test run:** 981 tests passing (`pytest`, no calls to the real model, so they do not measure live model or voice behaviour)

### GitHub
- **Commits:** 112
- **Contributors:** 2

## Privacy, Safety and Known Limitations

### Security
- **No login and no access control.** Anyone who can reach the server can use the teacher tools, read the hidden facts of any patient, delete patients created in the app and see all sent recordings. **Run it only on a local or trusted network.**
- **No database.** A sent recording is stored as a media file and a JSON file in `backend/submissions/` (ignored by git). The app can keep 50 recordings, of up to 200 MB each. There is no delete button: remove the files by hand.
- Camera and recording never start by themselves. A recording leaves the browser only when the student presses **Send to teacher**.
- During a real consultation, the student's audio or text is sent to OpenAI. Feedback sends the transcript, and case drafting sends the teacher's description.

### Patient Behaviour
- Selective disclosure is reduced to rules where possible, but a language model can still reveal too much, miss an unlock or answer too long.
- A reveal needs an extra model response, which adds delay to that turn.
- In voice mode, the language check depends on the transcript and is best effort.
- Cases created in the app, including AI drafts, are not medically reviewed. Medical review of the built-in cases and of the feedback checklist is still pending.
- The feedback shows which topics were asked about. It does not grade communication quality or clinical reasoning.

## Contribution

This application was developed at **hackaTUM 2026**, for the **Avelios** challenge.

### Team
- Patatoukaki Athanasia
- Maximos Denaxas

### Working Agreement
- [`CONTRACT.md`](CONTRACT.md) is the single source of truth. A change to the protocol or API shapes updates it in the same change.
- Never read, log or commit `.env` files or API keys.
- Only `public_card` data belongs in the frontend, apart from the exceptions in the contract.

## License

No license has been chosen for this project yet.
