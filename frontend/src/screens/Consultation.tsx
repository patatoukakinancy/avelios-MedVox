import { useEffect, useLayoutEffect, useRef, useState, type SubmitEvent, type UIEvent } from 'react'
import { Avatar } from '../components/Avatar'
import { CallControls } from '../components/CallControls'
import { CallNotes } from '../components/CallNotes'
import { CallStage } from '../components/CallStage'
import { Debrief } from '../components/Debrief'
import { RecordingList } from '../components/RecordingList'
import { SessionSummary } from '../components/SessionSummary'
import { Voicemail } from '../components/Voicemail'
import { formatClock } from '../format'
import type { PatientSummary, SessionMode } from '../protocol'
import { transportKind } from '../session/selectTransport'
import { useSession } from '../session/useSession'
import { useCallRecorder } from '../video/useCallRecorder'
import { useCamera } from '../video/useCamera'

interface Props {
  patient: PatientSummary
  mode: SessionMode
  onExit: () => void
  onRestart: () => void
}

// Seconds since the session became ready. Stops counting when it ends.
function useElapsedSeconds(running: boolean) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    if (!running) return
    const start = performance.now()
    const timer = window.setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  return seconds
}

export function Consultation({ patient, mode, onExit, onRestart }: Props) {
  const session = useSession(patient, mode)
  const [draft, setDraft] = useState('')
  // Voice consultation with typed questions (noisy room). The patient still answers aloud.
  const [typing, setTyping] = useState(false)

  const card = session.card ?? patient.public_card
  const ready = session.status === 'ready'
  const ended = session.status === 'ended'
  const canSend = ready && !session.awaitingReply
  const elapsed = useElapsedSeconds(ready)
  // The server decides the mode that applies: voice can fall back to text.
  const activeMode = session.mode ?? mode
  const voiceFellBack = mode === 'voice' && activeMode === 'text'
  // A live voice consultation shows no text; the transcript appears once it has ended.
  const showCall = activeMode === 'voice' && !ended
  const showForm = ready && (activeMode === 'text' || typing)
  // The camera is only ever on during a running voice call.
  const camera = useCamera(showCall && ready)
  const recorder = useCallRecorder(session.voice, patient.patient_id, showCall && ready)
  const callPictureRef = useRef<HTMLDivElement>(null)
  const emptyHint =
    ready && session.transcript.length === 0
      ? activeMode === 'voice' && !typing
        ? 'Turn on the microphone and greet your patient to begin.'
        : 'Greet your patient to begin.'
      : null

  const transcriptRef = useRef<HTMLOListElement>(null)
  // Follow new messages unless the student has scrolled up to read earlier ones.
  const followRef = useRef(true)
  const micButtonRef = useRef<HTMLButtonElement>(null)

  // Runs after every render: status messages below the list also change its height.
  useLayoutEffect(() => {
    const list = transcriptRef.current
    if (list && followRef.current) list.scrollTop = list.scrollHeight
  })

  function handleScroll(event: UIEvent<HTMLOListElement>) {
    const { scrollHeight, scrollTop, clientHeight } = event.currentTarget
    followRef.current = scrollHeight - scrollTop - clientHeight < 40
  }

  function toggleRecording() {
    if (recorder.kind) {
      recorder.stop()
      return
    }
    // With the camera off, only sound is recorded.
    recorder.start(camera.state === 'on' ? 'video' : 'audio', () => callPictureRef.current)
  }

  function handleSubmit(event: SubmitEvent) {
    event.preventDefault()
    const text = draft.trim()
    if (!canSend || !text) return
    followRef.current = true
    session.sendText(text)
    setDraft('')
  }

  function toggleTyping() {
    // An open microphone in a noisy room would keep interrupting the patient.
    if (!typing && session.voice.micState !== 'off') session.voice.turnMicOff()
    setTyping(!typing)
  }

  function toggleMic() {
    if (session.voice.micState === 'on') {
      session.voice.turnMicOff()
      return
    }
    setTyping(false)
    void session.voice.startMic()
  }

  return (
    <main className={ended ? 'consultation ended' : 'consultation'}>
      <header>
        <div className="identity">
          <Avatar name={card.display_name} />
          <div>
            <h1>{card.display_name}</h1>
            <p className="muted">
              {card.setting} · {card.presenting_complaint}
            </p>
            {transportKind === 'mock' && <span className="badge mock">Mock session</span>}
          </div>
        </div>
        <div className="header-actions">
          {ready && (
            <span className="timer" role="timer" aria-label="Consultation time">
              {formatClock(elapsed)}
            </span>
          )}
          {!ready && (
            <button className="secondary" onClick={onExit}>
              Back to patients
            </button>
          )}
          {/* In a voice call, the red button in the call bar ends the consultation. */}
          {ready && !showCall && (
            <button className="danger" onClick={session.endSession}>
              End consultation
            </button>
          )}
        </div>
      </header>

      {ended && (
        <>
          <SessionSummary
            endedReason={session.endedReason}
            seconds={elapsed}
            responseTimes={session.responseTimes}
            onRestart={onRestart}
          />
          {session.epilogue && <Voicemail epilogue={session.epilogue} name={card.display_name} />}
          {/* Only now, so that an upload never runs during the consultation. */}
          <RecordingList recordings={recorder.recordings} sendAbout={patient.patient_id} />
          <Debrief patientId={patient.patient_id} transcript={session.transcript} />
        </>
      )}

      {showCall ? (
        <CallStage
          voice={session.voice}
          patientId={patient.patient_id}
          transcript={session.transcript}
          mood={session.patientMood}
          live={ready}
          sex={card.sex}
          hint={emptyHint}
          cameraStream={camera.stream}
          recording={recorder.kind}
          frameRef={callPictureRef}
          micRef={micButtonRef}
        >
          {ready && (
            <CallControls
              voice={session.voice}
              camera={camera}
              recorder={recorder}
              micRef={micButtonRef}
              typing={typing}
              onToggleMic={toggleMic}
              onToggleTyping={toggleTyping}
              onToggleRecording={toggleRecording}
              onEnd={session.endSession}
            />
          )}
        </CallStage>
      ) : (
        <ol className="transcript" aria-live="polite" ref={transcriptRef} onScroll={handleScroll}>
          {emptyHint && <li className="empty">{emptyHint}</li>}
          {ended && session.transcript.length === 0 && <li className="empty">Nothing was said.</li>}
          {session.transcript.map((item) => (
            <li key={item.item_id} className={item.role}>
              <span className="speaker">{item.role === 'user' ? 'You' : 'Patient'}</span>
              {item.text}
            </li>
          ))}
        </ol>
      )}

      {showCall && ready && (
        <CallNotes voice={session.voice} cameraOn={camera.state === 'on'} recording={recorder.kind} />
      )}

      {!ended && <RecordingList recordings={recorder.recordings} />}

      {session.status === 'connecting' && <p className="muted">Connecting…</p>}
      {session.error && <p role="alert">{session.error}</p>}
      {voiceFellBack && ready && (
        <p role="alert">Voice is unavailable right now, so this consultation is in text.</p>
      )}

      {showForm && (
        <form onSubmit={handleSubmit}>
          <input
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Type a question…"
            aria-label="Your question"
            autoFocus={typing}
          />
          <button type="submit" disabled={!canSend || !draft.trim()}>
            Send
          </button>
        </form>
      )}
    </main>
  )
}
