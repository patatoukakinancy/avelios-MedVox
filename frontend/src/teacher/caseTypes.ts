// The case a teacher creates and edits. Mirrors ../../../schema/patient_case.schema.json and the
// POST /generate-case and POST /cases parts of ../../../CONTRACT.md. This is the full case, with the hidden
// clinical facts: it is only for the teacher's screen and is never shown on the student's side.

export type Sex = 'female' | 'male'
export type Difficulty = 'easy' | 'medium' | 'hard'
export type Persona = 'stoic_downplayer' | 'anxious_talker' | 'generic'

export const PERSONAS: { value: Persona; label: string }[] = [
  { value: 'generic', label: 'Everyday (no strong style)' },
  { value: 'stoic_downplayer', label: 'Stoic: plays it down, short answers' },
  { value: 'anxious_talker', label: 'Anxious talker: worries, chats, apologises' },
]

// The voices the backend accepts (backend/app/case_lint.py).
export const VOICES = ['alloy', 'ash', 'ballad', 'coral', 'echo', 'sage', 'shimmer', 'verse', 'marin', 'cedar']

export const FACT_CATEGORIES = [
  'presenting_complaint',
  'associated_symptom',
  'pertinent_negative',
  'past_medical_history',
  'medication',
  'allergy',
  'family_history',
  'social_history',
] as const

export const DISCLOSURES = [
  { value: 'spontaneous', label: 'Volunteers it' },
  { value: 'open_question', label: 'Says it after an open question' },
  { value: 'direct_question', label: 'Says it when asked directly' },
  { value: 'specific_follow_up', label: 'Locked: only after a specific question' },
] as const

export const SECTIONS = [
  'presenting_complaint',
  'associated_symptom',
  'pertinent_negative',
  'past_medical_history',
  'medication',
  'allergy',
  'family_history',
  'social_history',
  'ideas_concerns_expectations',
] as const

export type FactCategory = (typeof FACT_CATEGORIES)[number]
export type Disclosure = (typeof DISCLOSURES)[number]['value']
export type Section = (typeof SECTIONS)[number]

export interface CaseFact {
  id: string
  category: FactCategory
  truth: string
  patient_says: string
  disclosure: Disclosure
  first_answer?: string
  reveal_when?: string
  reveal_patterns?: string[]
}

export interface EmotionalCue {
  trigger: string
  reaction: string
  reveals_fact_ids: string[]
}

export interface ChecklistItem {
  id: string
  section: Section
  label: string
  critical: boolean
  hint?: string
}

export interface CaseData {
  public_card: {
    display_name: string
    age: number
    sex: Sex
    setting: string
    presenting_complaint: string
    difficulty: Difficulty
    estimated_minutes: number
  }
  clinical_background: {
    occupation: string
    social_context: string
    facts: CaseFact[]
  }
  osce_behavior: {
    personality: string
    speaking_style: string
    emotional_state: string
    voice: { voice_id: string; tone_instructions: string }
    opening_line: string
    ideas_concerns_expectations: { ideas: string; concerns: string; expectations: string }
    emotional_cues: EmotionalCue[]
    question_for_doctor: string
    reaction_to_plan: string
    unknown_question_response: string
    persona?: Persona
    avoid_terms?: string[]
    rubric_extra?: ChecklistItem[]
  }
}

// GET /cases/{patient_id}: the part of a saved case that the teacher's patient file shows.
export interface PatientFileData {
  patient_id: string
  public_card: CaseData['public_card']
  clinical_background: {
    occupation: string
    social_context: string
    facts: Omit<CaseFact, 'reveal_patterns'>[]
  }
  osce_behavior: Pick<
    CaseData['osce_behavior'],
    | 'personality'
    | 'speaking_style'
    | 'emotional_state'
    | 'opening_line'
    | 'ideas_concerns_expectations'
    | 'question_for_doctor'
  >
}

// A fact is locked when only a specific question may unlock it (same rule as the backend).
export const isLocked = (fact: Pick<CaseFact, 'disclosure' | 'category'>) =>
  fact.disclosure === 'specific_follow_up' || fact.category === 'pertinent_negative'

// POST /generate-case
export interface GenerateRequest {
  vignette: string
  age?: number
  sex?: Sex
  persona?: Persona
  difficulty?: Difficulty
}

export interface GeneratedDraft {
  case: CaseData
  // Quality rules the draft still breaks; the case cannot be saved until they are fixed.
  problems: string[]
  notice: string
}
