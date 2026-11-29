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
  | {
      type: 'session.ended'
      reason: 'client' | 'timeout' | 'idle' | 'budget' | 'error'
      turns: number
      usage: Record<string, unknown>
    }
