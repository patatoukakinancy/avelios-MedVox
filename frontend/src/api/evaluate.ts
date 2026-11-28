import type { Evaluation, EvaluationItem, TranscriptLine } from '../protocol'
import { transportKind } from '../session/selectTransport'

const TIMEOUT_MS = 30_000

// The server has no /evaluate route yet: the debrief is then left out.
export class EvaluationUnavailable extends Error {}

type Fields = Record<string, unknown>

const isObject = (value: unknown): value is Fields => typeof value === 'object' && value !== null

// Checks the shape in CONTRACT.md. A turn that is not one of the student's lines counts as missed.
function parseItem(value: unknown, transcript: TranscriptLine[]): EvaluationItem {
  if (!isObject(value)) throw new Error('evaluation item is not an object')
  const { item_id, section, label, critical, turn } = value
  if (typeof item_id !== 'string' || typeof section !== 'string' || typeof label !== 'string') {
    throw new Error('evaluation item has missing fields')
  }
  const covered = typeof turn === 'number' && transcript[turn]?.role === 'user'
  return { item_id, section, label, critical: critical === true, turn: covered ? turn : null }
}

// With the mock there is no request and no cost. The items carry no clinical content.
function mockEvaluation(patient_id: string, transcript: TranscriptLine[]): Promise<Evaluation> {
  const questions = transcript.flatMap((line, i) => (line.role === 'user' ? [i] : []))
  const sections = [
    'presenting_complaint',
    'presenting_complaint',
    'medication',
    'allergy',
    'social_history',
    'ideas_concerns_expectations',
  ]
  const items = sections.map((section, i) => ({
    item_id: `mock_${i + 1}`,
    section,
    label: `[mock] Checklist item ${i + 1}`,
    critical: i % 2 === 1,
    // Items 4 and 6 are shown as missed.
    turn: i === 3 || i === 5 ? null : (questions[i % questions.length] ?? null),
  }))
  return new Promise((resolve) => window.setTimeout(() => resolve({ patient_id, items }), 800))
}

export async function evaluate(
  patient_id: string,
  transcript: TranscriptLine[],
  signal: AbortSignal,
): Promise<Evaluation> {
  if (transportKind === 'mock') return mockEvaluation(patient_id, transcript)

  const response = await fetch('/evaluate', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ patient_id, transcript }),
    signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const hasError = isObject(body) && isObject(body.error)
    if ((response.status === 404 || response.status === 405) && !hasError) throw new EvaluationUnavailable()
    throw new Error(`POST /evaluate failed with status ${response.status}`)
  }
  if (!isObject(body) || !Array.isArray(body.items) || body.items.length === 0) {
    throw new Error('POST /evaluate returned no items')
  }
  return { patient_id, items: body.items.map((item) => parseItem(item, transcript)) }
}
