// Mirrors ../../CONTRACT.md. Change the contract first, then this file.

export interface PublicCard {
  display_name: string
  age: number
  sex: 'female' | 'male'
  setting: string
  presenting_complaint: string
  difficulty: 'easy' | 'medium' | 'hard'
  estimated_minutes: number
}

export interface PatientSummary {
  patient_id: string
  public_card: PublicCard
  // False for built-in patients. Only GET /patients sends it.
  deletable?: boolean
}

export type Role = 'user' | 'patient'

export type SessionMode = 'voice' | 'text'

// POST /evaluate
export interface TranscriptLine {
  role: Role
  text: string
}

export interface EvaluationItem {
  item_id: string
  section: string
  label: string
  critical: boolean
  // Index in the sent transcript of the question that covered the item; null if missed.
  turn: number | null
}

export interface Evaluation {
  patient_id: string
  items: EvaluationItem[]
}

// A recording a student sent to the teacher (/submissions).
export interface Submission {
  id: string
  patient_id: string
  patient_name: string
  student_name: string | null
  kind: 'audio' | 'video'
  seconds: number
  bytes: number
  created_at: string
  comment: string | null
  commented_at: string | null
}

// A voicemail from the patient, sent only after the consultation, just before session.ended.
export interface Epilogue {
  type: 'epilogue'
  outcome: 'missed' | 'caught'
  text: string
  takeaway: string
  // The whole audio file, base64. null: only the text is shown.
  audio: string | null
  audio_mime: 'audio/mpeg' | 'audio/wav'
}

// How the patient feels, for the avatar only: it holds no clinical data.
export const EMOTIONS = [
  'neutral', 'shocked', 'defensive', 'hurt', 'worried', 'relieved', 'warm', 'embarrassed',
] as const
export type Emotion = (typeof EMOTIONS)[number]

export interface PatientMood {
  emotion: Emotion
  // 0 only with "neutral".
  intensity: number
}

export interface PatientState extends PatientMood {
  type: 'patient_state'
  trigger: 'appraise' | 'student' | 'barge_in' | 'decay'
}

export type ClientMessage =
  | { type: 'audio.append'; audio: string }
  | { type: 'text.send'; text: string }
  | { type: 'interrupt'; played_ms: number }
  | { type: 'session.end' }

export type ServerMessage =
  | { type: 'session.ready'; patient_public: PublicCard; mode: SessionMode }
  | { type: 'speech.started' }
  | { type: 'audio.delta'; audio: string }
  | { type: 'transcript.delta'; role: Role; item_id: string; text: string }
  | { type: 'transcript.final'; role: Role; item_id: string; text: string }
  | {
      type: 'latency'
      turn: number
      ttfa_ms: number | null
      ttft_ms: number | null
      vad_silence_ms: number | null
    }
  | { type: 'error'; code: string; message: string }
  | Epilogue
  | PatientState
  | {
      type: 'session.ended'
      reason: 'client' | 'timeout' | 'idle' | 'budget' | 'error'
      turns: number
      usage: Record<string, unknown>
    }
