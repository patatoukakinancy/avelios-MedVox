import { useState, type SubmitEvent } from 'react'
import { sendRecording } from '../api/submissions'
import { formatClock, formatMegabytes } from '../format'
import type { Recording } from '../video/useCallRecorder'

type Sending = 'closed' | 'asking' | 'sending' | 'sent'

interface RowProps {
  recording: Recording
  number: number
  // The patient the recording is about; set only when it may be sent to the teacher.
  sendAbout?: string
}

function RecordingRow({ recording, number, sendAbout }: RowProps) {
  const [sending, setSending] = useState<Sending>('closed')
  const [name, setName] = useState('')
  const [error, setError] = useState('')

  async function send(event: SubmitEvent) {
    event.preventDefault()
    if (!sendAbout) return
    setSending('sending')
    setError('')
    try {
      await sendRecording(sendAbout, recording, name)
      setSending('sent')
    } catch (caught) {
      console.warn('[submissions]', caught)
      setError(caught instanceof Error ? caught.message : 'Sending the recording failed.')
      setSending('asking')
    }
  }

  return (
    <li>
      <span>
        Recording {number} · {recording.kind} · {formatClock(recording.seconds)} · {formatMegabytes(recording.bytes)}
      </span>
      <div className="recording-actions">
        <a href={recording.url} download={recording.fileName} aria-label={`Save recording ${number}`}>
          Save
        </a>
        {sendAbout && sending === 'closed' && (
          <button
            type="button"
            className="secondary"
            aria-label={`Send recording ${number} to teacher`}
            onClick={() => setSending('asking')}
          >
            Send to teacher
          </button>
        )}
        {sending === 'sent' && (
          <span className="sent" role="status">
            Sent to teacher ✓
          </span>
        )}
      </div>
      {(sending === 'asking' || sending === 'sending') && (
        <form className="send-form" onSubmit={(event) => void send(event)}>
          <p className="muted">
            Your voice{recording.kind === 'video' ? ' and camera picture' : ''} will be shared with your teacher.
          </p>
          <input
            value={name}
            maxLength={60}
            placeholder="Your name (optional)"
            aria-label="Your name (optional)"
            disabled={sending === 'sending'}
            onChange={(event) => setName(event.target.value)}
          />
          <button type="submit" disabled={sending === 'sending'}>
            {sending === 'sending' ? 'Sending…' : 'Send'}
          </button>
          <button type="button" className="secondary" disabled={sending === 'sending'} onClick={() => setSending('closed')}>
            Cancel
          </button>
          {error && (
            <p role="alert" className="send-error">
              {error}
            </p>
          )}
        </form>
      )}
    </li>
  )
}

interface Props {
  recordings: Recording[]
  sendAbout?: string
}

// A file reaches the computer only when the student presses Save, and the teacher only on "Send to teacher".
export function RecordingList({ recordings, sendAbout }: Props) {
  if (recordings.length === 0) return null

  return (
    <section className="recordings" aria-label="Recordings">
      {/* First, so that a short list that scrolls cannot hide it. */}
      <p className="muted">Recordings you have not saved are lost when you leave this page.</p>
      <ol>
        {recordings.map((recording, i) => (
          <RecordingRow key={recording.url} recording={recording} number={i + 1} sendAbout={sendAbout} />
        ))}
      </ol>
    </section>
  )
}
