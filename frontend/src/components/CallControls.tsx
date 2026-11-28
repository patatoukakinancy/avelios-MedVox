import type { ReactNode, Ref } from 'react'
import type { useVoice } from '../session/useVoice'
import { canRecord, type useCallRecorder } from '../video/useCallRecorder'
import type { useCamera } from '../video/useCamera'

interface Props {
  voice: ReturnType<typeof useVoice>
  camera: ReturnType<typeof useCamera>
  recorder: ReturnType<typeof useCallRecorder>
  // The ring around the button shows that the student is being heard.
  micRef: Ref<HTMLButtonElement>
  typing: boolean
  onToggleMic: () => void
  onToggleTyping: () => void
  onToggleRecording: () => void
  onEnd: () => void
}

// The bar under the call picture. Nothing in it starts without the student pressing it.
export function CallControls(props: Props) {
  const { voice, camera, recorder, micRef, typing, onToggleMic, onToggleTyping, onToggleRecording, onEnd } = props
  const { micState, micError, patientSpeaking } = voice
  const micOn = micState === 'on'
  const cameraOn = camera.state === 'on'
  const status = patientSpeaking
    ? 'Patient is speaking'
    : { off: 'Microphone off', starting: 'Starting microphone…', on: 'Listening' }[micState]

  return (
    <div className="call-controls">
      {[micError, camera.error, recorder.error].map(
        (error) =>
          error && (
            <p className="call-error" role="alert" key={error}>
              {error}
            </p>
          ),
      )}
      <div className="call-buttons">
        <CallButton
          ref={micRef}
          caption="Mic"
          label="Microphone"
          pressed={micOn}
          disabled={micState === 'starting'}
          onClick={onToggleMic}
        >
          <rect x="9" y="3" width="6" height="11" rx="3" />
          <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.500V21" />
          {!micOn && <path d="M4 4l16 16" />}
        </CallButton>
        <CallButton
          caption="Camera"
          label="Camera"
          pressed={cameraOn}
          disabled={camera.state === 'starting'}
          onClick={cameraOn ? camera.stop : camera.start}
        >
          <rect x="3" y="7" width="12.500" height="10" rx="2.500" />
          <path d="M15.500 11l5.500-3v8l-5.500-3" />
          {!cameraOn && <path d="M4 4l16 16" />}
        </CallButton>
        {canRecord && (
          <CallButton
            caption={recorder.kind ? 'Stop' : 'Record'}
            label={recorder.kind ? 'Stop recording' : 'Start recording'}
            recording={recorder.kind !== null}
            onClick={onToggleRecording}
          >
            {recorder.kind ? (
              <rect className="solid" x="7.500" y="7.500" width="9" height="9" rx="2" />
            ) : (
              <>
                <circle cx="12" cy="12" r="8.500" />
                <circle className="solid" cx="12" cy="12" r="4.500" />
              </>
            )}
          </CallButton>
        )}
        <CallButton caption="Type" label="Type your questions" pressed={typing} onClick={onToggleTyping}>
          <rect x="3" y="6" width="18" height="12" rx="2.500" />
          <path d="M7 10h.01M10.300 10h.01M13.700 10h.01M17 10h.01M8 14.500h8" />
        </CallButton>
        <CallButton caption="End" label="End consultation" danger onClick={onEnd}>
          <path d="M3 14.500c5-5 13-5 18 0l-2.300 2.300-3.200-1.600v-2.400a11 11 0 0 0-7 0v2.400l-3.200 1.600z" />
        </CallButton>
      </div>
      <p className="call-note" role="status">
        {status}
      </p>
      <p className="call-note">Use headphones, so the patient's voice does not reach the microphone.</p>
      {/* What goes into the file is decided when the recording starts. */}
      {canRecord && !recorder.kind && (
        <p className="call-note">
          {cameraOn ? 'Record saves video of the call.' : 'With the camera off, Record saves audio only.'}
        </p>
      )}
      {recorder.kind && (
        <p className="call-note">
          Recording {recorder.kind}. Your voice is recorded only while the microphone is on.
          {recorder.kind === 'audio' && cameraOn && ' To include video, stop and record again.'}
        </p>
      )}
    </div>
  )
}

interface ButtonProps {
  ref?: Ref<HTMLButtonElement>
  caption: string
  label: string
  // Given for buttons that switch something on and off.
  pressed?: boolean
  danger?: boolean
  recording?: boolean
  disabled?: boolean
  onClick: () => void
  // The shapes of the icon.
  children: ReactNode
}

function CallButton(props: ButtonProps) {
  const { ref, caption, label, pressed, danger, recording, disabled, onClick, children } = props
  return (
    <button
      ref={ref}
      type="button"
      className={['call-button', danger && 'end', recording && 'recording'].filter(Boolean).join(' ')}
      aria-label={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
    >
      <span className="call-circle">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          {children}
        </svg>
      </span>
      <span aria-hidden="true">{caption}</span>
    </button>
  )
}
