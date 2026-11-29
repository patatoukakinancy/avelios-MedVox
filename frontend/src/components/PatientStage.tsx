import { useEffect, useRef, useState } from 'react'
import { createBehaviour } from '../avatar/behaviour'
import type { AvatarProfile } from '../avatar/profiles'
import { loadPuppet } from '../avatar/puppet2d/loadPuppet'
import type { PatientMood } from '../protocol'
import type { TranscriptItem } from '../session/sessionReducer'
import type { useVoice } from '../session/useVoice'

export type AvatarStatus = 'loading' | 'ready' | 'failed'

interface Props {
  voice: ReturnType<typeof useVoice>
  profile: AvatarProfile
  transcript: TranscriptItem[]
  mood: PatientMood | null
  onStatus: (status: AvatarStatus) => void
}

// The animated patient. It draws into its own element and is removed with the component.
export function PatientStage({ voice, profile, transcript, mood, onStatus }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const { tapOutput, setOutputDelay, getLevels, getInterruptions, patientSpeaking } = voice
  const patientSpeakingRef = useRef(patientSpeaking)
  const [behaviour] = useState(() => createBehaviour(profile))

  useEffect(() => {
    behaviour.hear(transcript)
  }, [behaviour, transcript])

  useEffect(() => {
    if (mood) behaviour.feel(mood)
  }, [behaviour, mood])

  useEffect(() => {
    patientSpeakingRef.current = patientSpeaking
  }, [patientSpeaking])

  useEffect(() => {
    const parent = containerRef.current
    if (!parent) return
    let cancelled = false
    let remove: (() => void) | null = null
    // Each load gets its own element: a cancelled load cannot disturb the next one.
    const container = document.createElement('div')
    container.className = 'avatar-canvas'
    parent.append(container)
    onStatus('loading')

    loadPuppet({
      container,
      profile,
      tapOutput,
      setOutputDelay,
      isPatientSpeaking: () => patientSpeakingRef.current,
      onFrame: (body) =>
        behaviour.frame(body, {
          now: performance.now(),
          patientSpeaking: patientSpeakingRef.current,
          studentLevel: getLevels().student,
          interruptions: getInterruptions(),
        }),
      isCancelled: () => cancelled,
    })
      .then((dispose) => {
        if (!dispose) return
        if (cancelled) return dispose()
        remove = dispose
        onStatus('ready')
      })
      .catch((error) => {
        console.warn('[avatar] showing the drawing instead', error)
        if (!cancelled) onStatus('failed')
      })

    return () => {
      cancelled = true
      remove?.()
      container.remove()
    }
  }, [profile, tapOutput, setOutputDelay, getLevels, getInterruptions, behaviour, onStatus])

  return <div className="avatar-stage" ref={containerRef} aria-hidden="true" />
}
