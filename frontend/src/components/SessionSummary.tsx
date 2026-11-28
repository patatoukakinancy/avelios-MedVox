import { formatClock, formatSeconds } from '../format'

// The challenge's response-time target.
const TARGET_MS = 1500

const ENDED_TEXT: Record<string, string> = {
  client: 'Consultation ended.',
  timeout: 'The time limit for this consultation was reached.',
  idle: 'The consultation ended after a long silence.',
  budget: 'The consultation ended because the usage limit was reached.',
  error: 'The consultation ended because of an error.',
  // Set by the frontend when the socket closes without session.ended.
  'connection lost': 'The consultation was cut off: the connection was lost.',
}

interface Props {
  endedReason: string | null
  seconds: number
  responseTimes: number[]
  onRestart: () => void
}

export function SessionSummary({ endedReason, seconds, responseTimes, onRestart }: Props) {
  const message = (endedReason && ENDED_TEXT[endedReason]) || 'Consultation ended.'
  const replies = responseTimes.length
  const average = replies ? responseTimes.reduce((sum, ms) => sum + ms, 0) / replies : 0
  const slowest = replies ? Math.max(...responseTimes) : 0

  return (
    <section className="summary" aria-label="Consultation summary">
      <div className="summary-head">
        <h2>{message}</h2>
        <button onClick={onRestart}>Start again</button>
      </div>
      {replies > 0 && (
        <dl className="stats">
          <div>
            <dt>Duration</dt>
            <dd>{formatClock(seconds)}</dd>
          </div>
          <div>
            <dt>Patient replies</dt>
            <dd>{replies}</dd>
          </div>
          <div>
            <dt>Average response time</dt>
            <dd className={average <= TARGET_MS ? 'good' : 'slow'}>{formatSeconds(average)}</dd>
          </div>
          <div>
            <dt>Slowest</dt>
            <dd className={slowest <= TARGET_MS ? 'good' : 'slow'}>{formatSeconds(slowest)}</dd>
          </div>
        </dl>
      )}
    </section>
  )
}
