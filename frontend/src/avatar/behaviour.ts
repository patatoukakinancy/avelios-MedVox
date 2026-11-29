// What the patient's body does at each moment of the conversation. Blinking, breathing and
// idle movement come from the avatar itself.
import type { PatientMood } from '../protocol'
import type { TranscriptItem } from '../session/sessionReducer'
import { cuesFor, type Cue } from './cues'
import type { AvatarProfile } from './profiles'
import { createTurnTracker } from './turns'
import type { PatientBody } from './types'

// The text arrives ahead of the voice, so a cue is timed by its position in the reply.
// A rough speaking rate: raise it if reactions come late.
const CHARS_PER_SECOND = 15

interface Input {
  now: number
  patientSpeaking: boolean
  studentLevel: number
  // Rises by one each time the student talks over the patient.
  interruptions: number
}

export function createBehaviour(profile: Pick<AvatarProfile, 'nodEveryMs'>) {
  const track = createTurnTracker()
  let phase: 'quiet' | 'listening' | 'speaking' = 'quiet'
  let nextNodAt = 0
  let lastFrameAt: number | null = null
  let seenInterruptions: number | null = null
  let questionId: string | null = null
  let newQuestion = false
  let mood: PatientMood | null = null
  // The body that already has the mood: a reloaded drawing is told again.
  let told: { body: PatientBody; mood: PatientMood } | null = null
  // The reply being spoken: its cues, how long it has been heard, and how many are done.
  let reply: { id: string; cues: Cue[]; heardMs: number; done: number; dropped: boolean } | null = null

  return {
    feel(next: PatientMood) {
      mood = next
    },

    hear(transcript: TranscriptItem[]) {
      const patient = transcript.findLast((item) => item.role === 'patient')
      if (patient) {
        const cues = cuesFor(patient.text)
        if (reply?.id === patient.item_id) reply.cues = cues
        else reply = { id: patient.item_id, cues, heardMs: 0, done: 0, dropped: false }
      }
      // A typed question has no voice to listen to.
      const last = transcript.at(-1)
      if (last?.role === 'user' && last.heldSince === undefined && last.item_id !== questionId) {
        questionId = last.item_id
        newQuestion = true
      }
    },

    // Called once per animation frame.
    frame(body: PatientBody, { now, patientSpeaking, studentLevel, interruptions }: Input) {
      // Real time between frames, so that a slow computer does not fall behind the voice.
      const elapsedMs = lastFrameAt === null ? 0 : now - lastFrameAt
      lastFrameAt = now

      if (mood && (told?.body !== body || told.mood !== mood)) {
        body.setMood(mood)
        told = { body, mood }
      }

      // Told directly: the student's voice may be too quiet, or between two words, for the
      // microphone level below to show it.
      if (seenInterruptions !== null && interruptions > seenInterruptions) {
        if (reply) reply.dropped = true
        body.stop()
        body.lookAtStudent()
      }
      seenInterruptions = interruptions

      const turn = track(now, patientSpeaking, studentLevel)
      const next = turn.patient ? 'speaking' : turn.student ? 'listening' : 'quiet'
      if (next !== phase) {
        body.setSpeaking(next === 'speaking')
        if (next === 'speaking') body.lookAtStudent()
        if (next === 'listening') {
          // Also covers an interruption: the rest of the reply was never said.
          if (reply && reply.heardMs > 0) reply.dropped = true
          body.stop()
          body.lookAtStudent()
          nextNodAt = now + profile.nodEveryMs * (0.5 + Math.random())
        }
        // The question has ended: a glance away while thinking.
        if (next === 'quiet' && phase === 'listening') body.lookAway(900)
        phase = next
      }

      if (newQuestion) {
        newQuestion = false
        if (phase === 'quiet') body.lookAway(900)
      }

      if (phase === 'listening' && now >= nextNodAt) {
        body.nod()
        nextNodAt = now + profile.nodEveryMs * (0.5 + Math.random())
      }

      if (!reply || reply.dropped || !patientSpeaking) return
      reply.heardMs += elapsedMs
      const cue = reply.cues[reply.done]
      if (cue && reply.heardMs >= (cue.at / CHARS_PER_SECOND) * 1000) {
        reply.done += 1
        body.react(cue.kind)
      }
    },
  }
}
