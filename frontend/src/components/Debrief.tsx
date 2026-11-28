import { useEffect, useMemo, useState } from 'react'
import { evaluate, EvaluationUnavailable } from '../api/evaluate'
import type { EvaluationItem, TranscriptLine } from '../protocol'
import type { TranscriptItem } from '../session/sessionReducer'

// Limits from CONTRACT.md.
const MIN_QUESTIONS = 3
const MAX_LINES = 200
const MAX_CHARS = 2000

const SECTION_TITLES: Record<string, string> = {
  presenting_complaint: 'Presenting complaint',
  associated_symptom: 'Associated symptoms',
  pertinent_negative: 'Relevant negatives',
  past_medical_history: 'Past medical history',
  medication: 'Medicines',
  allergy: 'Allergies',
  family_history: 'Family history',
  social_history: 'Social history',
  ideas_concerns_expectations: 'Ideas, concerns and expectations',
}

const toLines = (transcript: TranscriptItem[]): TranscriptLine[] =>
  transcript
    .filter((item) => item.heldSince === undefined && item.text.trim())
    .map(({ role, text }) => ({ role, text: text.trim().slice(0, MAX_CHARS) }))
    .slice(0, MAX_LINES)

// What the patient said after the question at `turn`, up to the next question.
function replyTo(lines: TranscriptLine[], turn: number) {
  const reply: string[] = []
  for (let i = turn + 1; lines[i]?.role === 'patient'; i++) reply.push(lines[i].text)
  return reply.join(' ')
}

// The history the student collected: their questions and the patient's own words, by section.
function historyBySection(items: EvaluationItem[], lines: TranscriptLine[]) {
  const sections = new Map<string, Set<number>>()
  for (const { section, turn } of items) {
    if (turn === null || !replyTo(lines, turn)) continue
    sections.set(section, (sections.get(section) ?? new Set()).add(turn))
  }
  const order = Object.keys(SECTION_TITLES)
  return [...sections]
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b))
    .map(([section, turns]) => ({
      section,
      title: SECTION_TITLES[section] ?? section.replaceAll('_', ' '),
      exchanges: [...turns].sort((a, b) => a - b),
    }))
}

type Result =
  | { kind: 'loading' }
  | { kind: 'done'; items: EvaluationItem[] }
  | { kind: 'failed' }
  | { kind: 'unavailable' }

interface Props {
  patientId: string
  transcript: TranscriptItem[]
}

// History-taking feedback after a consultation (POST /evaluate).
export function Debrief({ patientId, transcript }: Props) {
  const lines = useMemo(() => toLines(transcript), [transcript])
  const questions = lines.filter((line) => line.role === 'user').length
  const enough = questions >= MIN_QUESTIONS
  const [result, setResult] = useState<Result>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!enough) return
    const controller = new AbortController()
    // On the next tick: StrictMode runs effects twice in development, and each request costs money.
    const timer = window.setTimeout(() => {
      evaluate(patientId, lines, controller.signal)
        .then(({ items }) => setResult({ kind: 'done', items }))
        .catch((error) => {
          if (controller.signal.aborted) return
          if (error instanceof EvaluationUnavailable) return setResult({ kind: 'unavailable' })
          console.warn('[evaluate]', error)
          setResult({ kind: 'failed' })
        })
    }, 0)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [patientId, lines, enough, attempt])

  if (questions === 0 || result.kind === 'unavailable') return null

  return (
    <section className="debrief" aria-label="History-taking feedback">
      <h2>History-taking feedback</h2>
      {!enough && <p className="muted">Ask at least {MIN_QUESTIONS} questions to get feedback.</p>}
      {enough && result.kind === 'loading' && (
        <p className="muted" role="status">
          Reviewing your questions…
        </p>
      )}
      {result.kind === 'failed' && (
        <div className="debrief-failed">
          <p role="alert">The feedback could not be created.</p>
          <button
            className="secondary"
            onClick={() => {
              setResult({ kind: 'loading' })
              setAttempt((n) => n + 1)
            }}
          >
            Try again
          </button>
        </div>
      )}
      {result.kind === 'done' && <Report items={result.items} lines={lines} />}
    </section>
  )
}

function Report({ items, lines }: { items: EvaluationItem[]; lines: TranscriptLine[] }) {
  const covered = items.filter((item) => item.turn !== null)
  const missed = items
    .filter((item) => item.turn === null)
    .sort((a, b) => Number(b.critical) - Number(a.critical))
  const history = historyBySection(items, lines)

  return (
    <>
      <p className="score">
        <strong>
          {covered.length} of {items.length}
        </strong>{' '}
        checklist items covered
      </p>

      <h3>What you missed</h3>
      {missed.length === 0 ? (
        <p className="muted">Nothing: you covered every item.</p>
      ) : (
        <ul className="checklist missed">
          {missed.map((item) => (
            <li key={item.item_id}>
              <span aria-hidden="true">✗</span>
              <div>
                {item.label}
                {item.critical && <span className="badge hard">important</span>}
              </div>
            </li>
          ))}
        </ul>
      )}

      {covered.length > 0 && (
        <details>
          <summary>Covered ({covered.length})</summary>
          <ul className="checklist">
            {covered.map((item) => (
              <li key={item.item_id}>
                <span aria-hidden="true">✓</span>
                <div>
                  {item.label}
                  {/* The question is shown, so that a wrong match is easy to spot. */}
                  <p className="muted">You asked: “{lines[item.turn!].text}”</p>
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}

      {history.length > 0 && (
        <details>
          <summary>History you collected</summary>
          <p className="muted">Quoted from your consultation.</p>
          {history.map(({ section, title, exchanges }) => (
            <div key={section}>
              <h3>{title}</h3>
              <dl className="history">
                {exchanges.map((turn) => (
                  <div key={turn}>
                    <dt>{lines[turn].text}</dt>
                    <dd>{replyTo(lines, turn)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </details>
      )}
    </>
  )
}
