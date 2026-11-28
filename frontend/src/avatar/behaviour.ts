// What the patient's body does at each moment of the conversation. Blinking, breathing and
// idle movement come from TalkingHead itself.
import type { TranscriptItem } from '../session/sessionReducer'
import { BODY_CUES, cuesFor, type Cue } from './cues'
import { nod, perform, registerGestures, release } from './gestures'
import type { AvatarProfile } from './profiles'
import { createTurnTracker } from './turns'
import type { BehaviourTarget } from './types'

// The text arrives ahead of the voice, so a cue is timed by its position in the reply.
// A rough speaking rate: raise it if gestures come late.
const CHARS_PER_SECOND = 15
const EYE_CONTACT_EVERY_MS = 2000

interface Input {
  now: number
  patientSpeaking: boolean
  studentLevel: number
}

export function createBehaviour(profile: AvatarProfile) {
  const track = createTurnTracker()
  let prepared: BehaviourTarget | null = null
  let phase: 'quiet' | 'listening' | 'speaking' = 'quiet'
  let nextNodAt = 0
  let nextEyeContactAt = 0
  let lastFrameAt: number | null = null
  let questionId: string | null = null
  let newQuestion = false
  // The reply being spoken: its cues, how long it has been heard, and how many are done.
  let reply: { id: string; cues: Cue[]; heardMs: number; done: number; dropped: boolean } | null = null

  return {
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

    frame(head: BehaviourTarget, { now, patientSpeaking, studentLevel }: Input) {
      // Real time between frames. TalkingHead's own frame time is capped, so on a slow
      // computer it would fall behind the voice.
      const elapsedMs = lastFrameAt === null ? 0 : now - lastFrameAt
      lastFrameAt = now

      if (prepared !== head) {
        registerGestures(head)
        prepared = head
      }

      const turn = track(now, patientSpeaking, studentLevel)
      const next = turn.patient ? 'speaking' : turn.student ? 'listening' : 'quiet'
      if (next !== phase) {
        head.stateName = next === 'speaking' ? 'speaking' : 'idle'
        if (next === 'speaking') {
          head.lookAtCamera(1500)
          const touches = reply?.cues.some((cue) => BODY_CUES.has(cue.kind))
          if (!touches && Math.random() < profile.handTalk) head.speakWithHands(0, 1)
        }
        if (next === 'listening') {
          // Also covers an interruption: the rest of the reply was never said.
          if (reply && reply.heardMs > 0) reply.dropped = true
          release(head)
          head.lookAtCamera(1000)
          nextNodAt = now + profile.nodEveryMs * (0.5 + Math.random())
          nextEyeContactAt = now
        }
        // The question has ended: a glance away while thinking.
        if (next === 'quiet' && phase === 'listening') head.lookAhead(900)
        phase = next
      }

      if (newQuestion) {
        newQuestion = false
        if (phase === 'quiet') head.lookAhead(900)
      }

      if (phase === 'listening') {
        if (now >= nextEyeContactAt) {
          head.makeEyeContact(EYE_CONTACT_EVERY_MS + 200)
          nextEyeContactAt = now + EYE_CONTACT_EVERY_MS
        }
        if (now >= nextNodAt) {
          nod(head)
          nextNodAt = now + profile.nodEveryMs * (0.5 + Math.random())
        }
      }

      if (!reply || reply.dropped || !patientSpeaking) return
      reply.heardMs += elapsedMs
      const cue = reply.cues[reply.done]
      if (cue && reply.heardMs >= (cue.at / CHARS_PER_SECOND) * 1000) {
        reply.done += 1
        perform(head, cue.kind)
      }
    },
  }
}
