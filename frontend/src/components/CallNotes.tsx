import type { useVoice } from '../session/useVoice'
import { canRecord, type RecordingKind } from '../video/useCallRecorder'

interface Props {
  voice: ReturnType<typeof useVoice>
  cameraOn: boolean
  recording: RecordingKind | null
}

// The footnotes under the call: its status, and what the student should know about it.
export function CallNotes({ voice, cameraOn, recording }: Props) {
  const { micState, patientSpeaking } = voice
  const status = patientSpeaking
    ? 'Patient is speaking'
    : { off: 'Microphone off', starting: 'Starting microphone…', on: 'Listening' }[micState]

  return (
    <div className="call-notes">
      <p role="status">{status}</p>
      <p>Use headphones, so the patient's voice does not reach the microphone.</p>
      {/* What goes into the file is decided when the recording starts. */}
      {canRecord && !recording && (
        <p>{cameraOn ? 'Record saves video of the call.' : 'With the camera off, Record saves audio only.'}</p>
      )}
      {recording && (
        <p>
          Recording {recording}. Your voice is recorded only while the microphone is on.
          {recording === 'audio' && cameraOn && ' To include video, stop and record again.'}
        </p>
      )}
    </div>
  )
}
