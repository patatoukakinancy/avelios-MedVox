// Fake voice-mode server: detects speech by volume and plays your own words back.
// A typed question gets a short tone as its spoken reply, and the same words as the reply's
// text: type "My chest feels tight." to try the avatar's body language. A tag in front sets
// the mood, as in "[defensive 3] Leave it, doctor." (an emotion from CONTRACT.md, 1 to 3).
// A rough stand-in for the backend's speech detection, for local testing only.
import { floatToPcm16Base64, pcm16Base64ToFloat, SAMPLE_RATE } from '../audio/pcm'
import { EMOTIONS, type PatientSummary, type ServerMessage } from '../protocol'
import { EPILOGUE_MIN_TURNS, MOCK_EPILOGUE } from './mockEpilogue'
import type { SessionEvent, Transport } from './transport'

const SPEECH_RMS = 0.02 // raise it if background noise triggers the mock
const ONSET_CHUNKS = 2 // consecutive loud chunks that count as speech
const PRE_ROLL_CHUNKS = 5 // audio kept from just before the onset
const SILENCE_CHUNKS = 18 // about 700 ms of 40 ms chunks
const NO_AUDIO_MS = 700 // no chunks at all: the microphone was turned off
const MAX_CHUNKS = 375 // about 15 s

function rms(base64: string) {
  const samples = pcm16Base64ToFloat(base64)
  return Math.sqrt(samples.reduce((sum, s) => sum + s * s, 0) / (samples.length || 1))
}

const MOOD_TAG = /^\s*\[([a-z]+)(?:\s+([1-3]))?\]\s*/

// "[worried 2] Is it serious?" -> the mood, and what is left of the text.
function readMoodTag(text: string) {
  const match = MOOD_TAG.exec(text)
  const emotion = EMOTIONS.find((name) => name === match?.[1])
  if (!match || !emotion) return { mood: null, rest: text }
  const intensity = emotion === 'neutral' ? 0 : Number(match[2] ?? 2)
  return { mood: { emotion, intensity }, rest: text.slice(match[0].length) }
}

// The spoken reply to a typed question: a soft, wavering tone in 40 ms chunks, about as long
// as the text would take to say.
function typedReplyAudio(text: string) {
  const seconds = Math.max(1.5, text.length / 14)
  const samples = new Float32Array(SAMPLE_RATE * seconds)
  for (let i = 0; i < samples.length; i++) {
    const t = i / SAMPLE_RATE
    const envelope = Math.sin((Math.PI * t) / seconds) * (0.6 + 0.4 * Math.sin(2 * Math.PI * 3 * t))
    samples[i] = 0.15 * envelope * Math.sin(2 * Math.PI * 220 * t)
  }
  const chunk = SAMPLE_RATE * 0.04
  const toneChunks: string[] = []
  for (let start = 0; start < samples.length; start += chunk) {
    toneChunks.push(floatToPcm16Base64(samples.subarray(start, start + chunk)))
  }
  return toneChunks
}

export function openMockVoiceTransport(
  patient: PatientSummary,
  onEvent: (event: SessionEvent) => void,
): Transport {
  const timers = new Set<number>()
  let idleTimer: number | undefined
  let recent: string[] = []
  let utterance: string[] | null = null
  let loud = 0
  let quiet = 0
  let turns = 0
  let ended = false

  function emit(message: ServerMessage, delayMs = 0) {
    const timer = window.setTimeout(() => {
      timers.delete(timer)
      onEvent(message)
    }, delayMs)
    timers.add(timer)
  }

  function clearTimers() {
    timers.forEach((timer) => window.clearTimeout(timer))
    timers.clear()
    window.clearTimeout(idleTimer)
  }

  function reply() {
    window.clearTimeout(idleTimer)
    if (!utterance) return
    // Drop most of the trailing silence.
    const chunks = utterance.slice(0, Math.max(1, utterance.length - Math.max(0, quiet - 5)))
    utterance = null
    recent = []
    loud = 0
    quiet = 0
    turns += 1
    emit({ type: 'transcript.final', role: 'user', item_id: `user_${turns}`, text: '[mock] (your speech)' })
    const item_id = `patient_${turns}`
    const text = '[mock reply] Playing back what you said.'
    emit({ type: 'transcript.delta', role: 'patient', item_id, text }, 100)
    chunks.forEach((audio, i) => emit({ type: 'audio.delta', audio }, 100 + i * 10))
    emit({ type: 'transcript.final', role: 'patient', item_id, text }, 100 + chunks.length * 10)
    const silence_ms = SILENCE_CHUNKS * 40
    emit({ type: 'latency', turn: turns, ttfa_ms: 100, ttft_ms: 100, vad_silence_ms: silence_ms }, 100 + chunks.length * 10)
  }

  function replyToText(question: string) {
    turns += 1
    emit({ type: 'transcript.final', role: 'user', item_id: `user_${turns}`, text: question })
    const item_id = `patient_${turns}`
    const { mood, rest } = readMoodTag(question)
    if (mood) emit({ type: 'patient_state', ...mood, trigger: 'appraise' }, 100)
    const text = rest || 'Right.'
    const chunks = typedReplyAudio(text)
    emit({ type: 'transcript.delta', role: 'patient', item_id, text }, 300)
    chunks.forEach((audio, i) => emit({ type: 'audio.delta', audio }, 300 + i * 10))
    const end = 300 + chunks.length * 10
    emit({ type: 'transcript.final', role: 'patient', item_id, text }, end)
    emit({ type: 'latency', turn: turns, ttfa_ms: 300, ttft_ms: 300, vad_silence_ms: null }, end)
  }

  function listen(audio: string) {
    const isLoud = rms(audio) >= SPEECH_RMS
    if (!utterance) {
      recent = [...recent.slice(-(PRE_ROLL_CHUNKS - 1)), audio]
      loud = isLoud ? loud + 1 : 0
      if (loud < ONSET_CHUNKS) return
      // New speech: cancel whatever the fake patient was still sending.
      clearTimers()
      utterance = [...recent]
      quiet = 0
      emit({ type: 'speech.started' })
    } else {
      utterance.push(audio)
      quiet = isLoud ? 0 : quiet + 1
    }
    window.clearTimeout(idleTimer)
    if (quiet >= SILENCE_CHUNKS || utterance.length >= MAX_CHUNKS) reply()
    else idleTimer = window.setTimeout(reply, NO_AUDIO_MS)
  }

  emit({ type: 'session.ready', patient_public: patient.public_card, mode: 'voice' }, 300)

  return {
    send(message) {
      if (ended) return
      if (message.type === 'audio.append') listen(message.audio)
      if (message.type === 'text.send') replyToText(message.text)
      if (message.type === 'session.end') {
        ended = true
        clearTimers()
        if (turns >= EPILOGUE_MIN_TURNS) emit(MOCK_EPILOGUE)
        emit({ type: 'session.ended', reason: 'client', turns, usage: {} })
      }
    },
    close() {
      ended = true
      clearTimers()
    },
  }
}
