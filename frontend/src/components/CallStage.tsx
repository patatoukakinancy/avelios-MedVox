import { useEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import { avatarProfile } from '../avatar/profiles'
import { createTurnTracker } from '../avatar/turns'
import type { PublicCard } from '../protocol'
import type { TranscriptItem } from '../session/sessionReducer'
import type { useVoice } from '../session/useVoice'
import { PatientAvatar } from './PatientAvatar'
import { PatientStage, type AvatarStatus } from './PatientStage'

// RMS drawn at full strength.
const FULL_RMS = 0.25
// Relative heights of the bars between the two circles.
const BARS = [0.45, 0.7, 1, 0.8, 0.9, 0.65, 0.4]

// 0 to 1, with a boost for quiet speech.
const strength = (value: number) => Math.min(1, Math.sqrt(value / FULL_RMS))

// Rise quickly and fall slowly, so that the movement is smooth.
const ease = (from: number, to: number) => from + (to - from) * (to > from ? 0.3 : 0.08)

interface Props {
  voice: ReturnType<typeof useVoice>
  patientId: string
  // For the avatar's body language. It is not shown during the call.
  transcript: TranscriptItem[]
  live: boolean
  sex: PublicCard['sex']
  hint: string | null
}

// The voice consultation as a call: who is talking, instead of what is being said.
// The text status for screen readers is in VoiceControls.
export function CallStage({ voice, patientId, transcript, live, sex, hint }: Props) {
  const { getLevels, patientSpeaking } = voice
  const profile = avatarProfile(patientId)
  const [avatarStatus, setAvatarStatus] = useState<AvatarStatus>(profile ? 'loading' : 'failed')
  // Without an animated avatar the patient is a circle next to the student, as before.
  const animated = profile !== null && avatarStatus !== 'failed'
  const studentRef = useRef<HTMLDivElement>(null)
  const patientRef = useRef<HTMLDivElement>(null)
  const waveRef = useRef<HTMLDivElement>(null)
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
      const studentSpeaking = turn.student
      const patientTalking = turn.patient

      studentLevel = ease(studentLevel, studentSpeaking ? strength(levels.student) : 0)
      patientLevel = ease(patientLevel, patientTalking ? strength(levels.patient) : 0)
      show(studentRef.current, studentSpeaking, studentLevel)
      show(patientRef.current, patientTalking, patientLevel)

      const wave = waveRef.current
      if (wave) {
        const level = Math.max(studentLevel, patientLevel)
        wave.dataset.speaking = String(studentSpeaking || patientTalking)
        BARS.forEach((height, i) => {
          const ripple = 0.65 + 0.35 * Math.sin(now / 110 + i * 1.4)
          const bar = wave.children[i] as HTMLElement
          bar.style.setProperty('--bar', String(0.14 + 0.86 * level * height * ripple))
        })
      }
      frame = requestAnimationFrame(draw)
    }

    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [getLevels])

  return (
    <section className={animated ? 'call-stage with-avatar' : 'call-stage'} aria-label="Voice consultation">
      {live && <span className="live">Live</span>}
      {animated && (
        <div className="avatar-tile" ref={patientRef}>
          <PatientStage
            voice={voice}
            profile={profile}
            transcript={transcript}
            onStatus={setAvatarStatus}
          />
          {avatarStatus === 'loading' && (
            <div className="avatar-loading">
              <PatientAvatar sex={sex} />
              <span>Your patient is coming in…</span>
            </div>
          )}
        </div>
      )}
      <div className="call-row">
        <Participant ref={studentRef} label="Student">
          <Stethoscope />
        </Participant>
        <div className="call-wave" ref={waveRef} aria-hidden="true">
          {BARS.map((_, i) => (
            <span key={i} />
          ))}
        </div>
        {!animated && (
          <Participant ref={patientRef} label="Virtual patient">
            <PatientAvatar sex={sex} />
          </Participant>
        )}
      </div>
      {hint && <p className="call-hint">{hint}</p>}
    </section>
  )
}

function show(element: HTMLElement | null, speaking: boolean, level: number) {
  if (!element) return
  element.dataset.speaking = String(speaking)
  element.style.setProperty('--level', level.toFixed(3))
}

function Participant({ ref, label, children }: { ref: Ref<HTMLDivElement>; label: string; children: ReactNode }) {
  return (
    <div className="participant" ref={ref}>
      <div className="orb" aria-hidden="true">
        <div className="orb-waves">
          <span className="halo" />
          <span className="ring" />
          <span className="ring" />
          <span className="ring" />
        </div>
        <div className="orb-face">{children}</div>
      </div>
      <span className="participant-label">{label}</span>
    </div>
  )
}

function Stethoscope() {
  return (
    <svg className="stethoscope" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M6 3H4v5a5 5 0 0 0 10 0V3h-2" />
      <path d="M9 13v2.500a5.250 5.250 0 0 0 10.500 0V13" />
      <circle cx="19.500" cy="10.500" r="2.500" />
    </svg>
  )
}
