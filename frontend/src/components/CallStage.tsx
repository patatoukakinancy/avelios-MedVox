import { useEffect, useRef, useState, type ReactNode, type Ref, type RefObject } from 'react'
import { avatarProfile } from '../avatar/profiles'
import { createTurnTracker } from '../avatar/turns'
import type { PatientMood, PublicCard } from '../protocol'
import type { TranscriptItem } from '../session/sessionReducer'
import type { useVoice } from '../session/useVoice'
import type { RecordingKind } from '../video/useCallRecorder'
import { PatientAvatar } from './PatientAvatar'
import { PatientStage, type AvatarStatus } from './PatientStage'
import { SelfView } from './SelfView'

// RMS drawn at full strength.
const FULL_RMS = 0.25

// 0 to 1, with a boost for quiet speech.
const strength = (value: number) => Math.min(1, Math.sqrt(value / FULL_RMS))

// Rise quickly and fall slowly, so that the movement is smooth.
const ease = (from: number, to: number) => from + (to - from) * (to > from ? 0.3 : 0.08)

interface Props {
  voice: ReturnType<typeof useVoice>
  patientId: string
  // For the avatar's body language. It is not shown during the call.
  transcript: TranscriptItem[]
  // For the avatar's face. It is not shown in words.
  mood: PatientMood | null
  live: boolean
  sex: PublicCard['sex']
  hint: string | null
  // The student's camera, while it is on.
  cameraStream: MediaStream | null
  recording: RecordingKind | null
  // The large picture, which a video recording is drawn from.
  frameRef: RefObject<HTMLDivElement | null>
  // The button that shows the student is being heard.
  micRef: Ref<HTMLButtonElement> & { current: HTMLButtonElement | null }
  // The control bar, under the picture.
  children: ReactNode
}

// The voice consultation as a video call: the patient fills the picture, and who is talking
// shows instead of what is being said. The text status for screen readers is in CallNotes.
export function CallStage({ voice, patientId, transcript, mood, live, sex, hint, cameraStream, recording, frameRef, micRef, children }: Props) {
  const { getLevels, patientSpeaking } = voice
  const profile = avatarProfile(patientId)
  const [avatarStatus, setAvatarStatus] = useState<AvatarStatus>(profile ? 'loading' : 'failed')
  // Without an animated avatar the patient is a drawing in a circle.
  const animated = profile !== null && avatarStatus !== 'failed'
  const patientSpeakingRef = useRef(patientSpeaking)

  useEffect(() => {
    patientSpeakingRef.current = patientSpeaking
  }, [patientSpeaking])

  // Writes straight to the DOM: React does not re-render 60 times a second.
  useEffect(() => {
    let frame = 0
    const track = createTurnTracker()
    let studentLevel = 0
    let patientLevel = 0

    function draw(now: number) {
      const levels = getLevels()
      const turn = track(now, patientSpeakingRef.current, levels.student)

      studentLevel = ease(studentLevel, turn.student ? strength(levels.student) : 0)
      patientLevel = ease(patientLevel, turn.patient ? strength(levels.patient) : 0)
      show(micRef.current, turn.student, studentLevel)
      show(frameRef.current, turn.patient, patientLevel)
      frame = requestAnimationFrame(draw)
    }

    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [getLevels, micRef, frameRef])

  return (
    <section className="call-stage" aria-label="Voice consultation">
      <div className={animated ? 'call-frame with-avatar' : 'call-frame'} ref={frameRef}>
        {animated ? (
          <PatientStage
            voice={voice}
            profile={profile}
            transcript={transcript}
            mood={mood}
            onStatus={setAvatarStatus}
          />
        ) : (
          <div className="patient-still">
            <PatientAvatar sex={sex} />
            <span>Virtual patient</span>
          </div>
        )}
        {animated && avatarStatus === 'loading' && (
          <div className="avatar-loading">
            <PatientAvatar sex={sex} />
            <span>Your patient is coming in…</span>
          </div>
        )}
        {cameraStream && <SelfView stream={cameraStream} label={selfViewLabel(recording)} />}
        {live && <span className="call-badge live">Live</span>}
        {recording && <span className="call-badge rec">REC · {recording}</span>}
      </div>
      {hint && <p className="call-hint">{hint}</p>}
      {children}
    </section>
  )
}

// An audio recording does not include the camera.
function selfViewLabel(recording: RecordingKind | null) {
  if (!recording) return 'Only you can see this'
  return recording === 'video' ? 'Recording' : 'Not recorded'
}

function show(element: HTMLElement | null, speaking: boolean, level: number) {
  if (!element) return
  element.dataset.speaking = String(speaking)
  element.style.setProperty('--level', level.toFixed(3))
}
