import { useEffect, useRef, useState } from 'react'
import type { Epilogue } from '../protocol'

// The answering-machine beep before the message.
const BEEP_HZ = 1000
const BEEP_SECONDS = 0.6
const BEEP_VOLUME = 0.12
// Fading in and out avoids a click at each end.
const FADE_SECONDS = 0.02

function playBeep(context: AudioContext, onEnded: () => void) {
  const start = context.currentTime
  const end = start + BEEP_SECONDS
  const gain = context.createGain()
  gain.gain.setValueAtTime(0, start)
  gain.gain.linearRampToValueAtTime(BEEP_VOLUME, start + FADE_SECONDS)
  gain.gain.setValueAtTime(BEEP_VOLUME, end - FADE_SECONDS)
  gain.gain.linearRampToValueAtTime(0, end)
  const tone = context.createOscillator()
  tone.frequency.value = BEEP_HZ
  tone.connect(gain).connect(context.destination)
  tone.onended = onEnded
  tone.start(start)
  tone.stop(end)
}

interface Props {
  epilogue: Epilogue
  name: string
}

// The patient's call after the consultation. Nothing is shown or played until the student asks.
export function Voicemail({ epilogue, name }: Props) {
  const [opened, setOpened] = useState(false)
  const audioRef = useRef<HTMLAudioElement>(null)
  const beepRef = useRef<AudioContext | null>(null)

  // Leaving during the beep must not start the message later.
  useEffect(
    () => () => {
      void beepRef.current?.close()
      beepRef.current = null
    },
    [],
  )

  function playMessage() {
    setOpened(true)
    const context = new AudioContext()
    beepRef.current = context
    playBeep(context, () => {
      if (beepRef.current !== context) return
      beepRef.current = null
      void context.close()
      // If the browser refuses, the player's own button still works.
      audioRef.current?.play().catch((error) => console.warn('[voicemail] not played', error))
    })
  }

  return (
    <section className={`voicemail ${epilogue.outcome}`} aria-label="Voicemail from your patient">
      <div className="voicemail-head">
        <div>
          <h2>New voicemail from {name}</h2>
          <p className="muted">A few days later · Illustrative training scenario</p>
        </div>
        <button onClick={playMessage} disabled={opened}>
          Play message
        </button>
      </div>
      {opened && (
        <>
          {epilogue.audio && (
            <audio ref={audioRef} controls src={`data:${epilogue.audio_mime};base64,${epilogue.audio}`} />
          )}
          <blockquote>{epilogue.text}</blockquote>
          <details>
            <summary>Why it mattered</summary>
            <p>{epilogue.takeaway}</p>
          </details>
          <p className="muted">
            The history-taking checklist shows the topics you asked about. This message reflects specific details the
            patient did or did not tell you.
          </p>
        </>
      )}
    </section>
  )
}
