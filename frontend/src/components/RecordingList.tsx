import { formatClock } from '../format'
import type { Recording } from '../video/useCallRecorder'

const megabytes = (bytes: number) => `${Math.max(0.1, bytes / 1_000_000).toFixed(1)} MB`

// A file reaches the computer only when the student presses Save.
export function RecordingList({ recordings }: { recordings: Recording[] }) {
  if (recordings.length === 0) return null

  return (
    <section className="recordings" aria-label="Recordings">
      {/* First, so that a short list that scrolls cannot hide it. */}
      <p className="muted">Recordings you have not saved are lost when you leave this page.</p>
      <ol>
        {recordings.map((recording, i) => (
          <li key={recording.url}>
            <span>
              Recording {i + 1} · {recording.kind} · {formatClock(recording.seconds)} · {megabytes(recording.bytes)}
            </span>
            <a href={recording.url} download={recording.fileName} aria-label={`Save recording ${i + 1}`}>
              Save
            </a>
          </li>
        ))}
      </ol>
    </section>
  )
}
