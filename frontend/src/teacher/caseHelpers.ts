import type { CaseData, CaseFact, ChecklistItem, EmotionalCue } from './caseTypes'
import { isLocked } from './caseTypes'

// A copy of `root` with the value at `path` replaced. Objects and arrays on the way are copied, the rest is shared.
export function setIn<T>(root: T, path: (string | number)[], value: unknown): T {
  if (path.length === 0) return value as T
  const [key, ...rest] = path
  const copy: unknown = Array.isArray(root) ? [...root] : { ...(root as object) }
  const record = copy as Record<string | number, unknown>
  record[key] = setIn(record[key], rest, value)
  return copy as T
}

export const textToLines = (text: string) =>
  text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)

export const linesToText = (lines: string[] | undefined) => (lines ?? []).join('\n')

// Both a comma and a new line separate the words (for the "never says" list).
export const textToTerms = (text: string) =>
  text
    .split(/[\n,]/)
    .map((term) => term.trim().toLowerCase())
    .filter(Boolean)

// The id of a new fact: lowercase words joined by underscores, free in `taken`.
export function freeFactId(taken: string[]) {
  let n = taken.length + 1
  while (taken.includes(`new_fact_${n}`)) n += 1
  return `new_fact_${n}`
}

export const newFact = (taken: string[]): CaseFact => ({
  id: freeFactId(taken),
  category: 'associated_symptom',
  truth: '',
  patient_says: '',
  disclosure: 'direct_question',
})

export const newCue = (): EmotionalCue => ({ trigger: '', reaction: '', reveals_fact_ids: [] })

export const newExtraItem = (taken: string[]): ChecklistItem => {
  let n = taken.length + 1
  while (taken.includes(`extra_${n}`)) n += 1
  return { id: `extra_${n}`, section: 'associated_symptom', label: '', critical: false, hint: '' }
}

// The case as the backend wants it: no fields that do not apply to a fact, no empty optional lists.
export function cleanCase(data: CaseData): CaseData {
  const facts = data.clinical_background.facts.map((fact) => {
    const { first_answer, reveal_when, reveal_patterns, ...rest } = fact
    const cleaned: CaseFact = { ...rest }
    if (fact.disclosure === 'specific_follow_up') {
      cleaned.first_answer = first_answer?.trim() ?? ''
      cleaned.reveal_when = reveal_when?.trim() ?? ''
    }
    if (isLocked(fact) && reveal_patterns && reveal_patterns.length > 0) cleaned.reveal_patterns = reveal_patterns
    return cleaned
  })
  const { avoid_terms, rubric_extra, persona, ...behavior } = data.osce_behavior
  const cleanedBehavior: CaseData['osce_behavior'] = { ...behavior }
  if (persona) cleanedBehavior.persona = persona
  if (avoid_terms && avoid_terms.length > 0) cleanedBehavior.avoid_terms = avoid_terms
  if (rubric_extra && rubric_extra.length > 0) {
    cleanedBehavior.rubric_extra = rubric_extra.map(({ hint, ...item }) => (hint?.trim() ? { ...item, hint } : item))
  }
  return {
    ...data,
    clinical_background: { ...data.clinical_background, facts },
    osce_behavior: cleanedBehavior,
  }
}

// What the JSON editor accepts: an object that has the three top-level parts.
export function parseCaseJson(text: string): CaseData {
  const value: unknown = JSON.parse(text)
  if (typeof value !== 'object' || value === null) throw new Error('The JSON must be an object.')
  const record = value as Record<string, unknown>
  for (const key of ['public_card', 'clinical_background', 'osce_behavior']) {
    if (typeof record[key] !== 'object' || record[key] === null) throw new Error(`Missing "${key}".`)
  }
  const { patient_id: _id, schema_version: _version, ...rest } = record
  return rest as unknown as CaseData
}

// An empty case for a teacher who writes the patient without the AI. One fact to start from.
export function blankCase(): CaseData {
  return {
    public_card: {
      display_name: '',
      age: 40,
      sex: 'female',
      setting: 'GP surgery',
      presenting_complaint: '',
      difficulty: 'medium',
      estimated_minutes: 10,
    },
    clinical_background: {
      occupation: '',
      social_context: '',
      facts: [
        {
          id: 'main_complaint',
          category: 'presenting_complaint',
          truth: '',
          patient_says: '',
          disclosure: 'spontaneous',
        },
      ],
    },
    osce_behavior: {
      personality: '',
      speaking_style: '',
      emotional_state: '',
      voice: { voice_id: 'coral', tone_instructions: '' },
      opening_line: '',
      ideas_concerns_expectations: { ideas: '', concerns: '', expectations: '' },
      emotional_cues: [],
      question_for_doctor: '',
      reaction_to_plan: '',
      unknown_question_response: '',
      persona: 'generic',
    },
  }
}
