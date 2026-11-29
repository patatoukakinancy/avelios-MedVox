import { EMOTIONS, type ServerMessage } from '../protocol'

type Fields = Record<string, unknown>

const isObject = (value: unknown): value is Fields => typeof value === 'object' && value !== null
const isString = (value: unknown) => typeof value === 'string'

const isTranscript = (m: Fields) =>
  (m.role === 'user' || m.role === 'patient') && isString(m.item_id) && isString(m.text)

// Checks only the fields the frontend relies on.
const VALIDATORS: Record<ServerMessage['type'], (m: Fields) => boolean> = {
  'session.ready': (m) => isObject(m.patient_public) && isString(m.patient_public.display_name),
  'speech.started': () => true,
  'audio.delta': (m) => isString(m.audio),
  'transcript.delta': isTranscript,
  'transcript.final': isTranscript,
  latency: () => true,
  error: (m) => isString(m.code) && isString(m.message),
  epilogue: (m) =>
    (m.outcome === 'missed' || m.outcome === 'caught') &&
    isString(m.text) &&
    isString(m.takeaway) &&
    // The type of the audio matters only when there is audio.
    (m.audio === null || (isString(m.audio) && (m.audio_mime === 'audio/mpeg' || m.audio_mime === 'audio/wav'))),
  // CONTRACT.md: unknown values are ignored.
  patient_state: (m) =>
    (EMOTIONS as readonly unknown[]).includes(m.emotion) &&
    (m.intensity === 0 || m.intensity === 1 || m.intensity === 2 || m.intensity === 3),
  'session.ended': (m) => isString(m.reason),
}

// Returns null for anything that does not match CONTRACT.md.
export function parseServerMessage(data: unknown): ServerMessage | null {
  if (typeof data !== 'string') return null
  try {
    const message: unknown = JSON.parse(data)
    if (!isObject(message) || typeof message.type !== 'string') return null
    if (!Object.hasOwn(VALIDATORS, message.type)) return null
    const isValid = VALIDATORS[message.type as ServerMessage['type']]
    return isValid(message) ? (message as unknown as ServerMessage) : null
  } catch {
    return null
  }
}
