// The patient's movements: what behaviour.ts asks for, turned into a pose for each frame.
// Underneath is the mood, which lasts until the server changes it. On top of it come the
// short reactions to the patient's own words, and the small movements any person makes.
import type { PatientMood } from '../../protocol'
import type { CueKind } from '../cues'
import { FACE_CHANNELS, LOOKS, strengthOf, type FaceChannel, type MoodLook } from '../moods'
import type { PatientBody } from '../types'
import type { Pose } from './draw'

type BodyChannel = 'dx' | 'dy' | 'tilt' | 'shoulders' | 'lean' | 'gazeX' | 'gazeY'
type Channel = FaceChannel | BodyChannel
type Values = Record<Channel, number>

const CHANNELS: readonly Channel[] = [
  ...FACE_CHANNELS, 'dx', 'dy', 'tilt', 'shoulders', 'lean', 'gazeX', 'gazeY',
]
const zeroes = () => Object.fromEntries(CHANNELS.map((channel) => [channel, 0])) as Values

interface Expression {
  values: Partial<Values>
  holdMs: number
  hand?: 'chest' | 'jaw'
}

const lookDown: Expression = { values: { eyesClosed: 0.45, gazeY: 1, dy: 9 }, holdMs: 1300 }
// "tilt" and "dx" are positive towards the patient's left, the right of the picture.
// A "shake" of the head is a movement, handled apart from these.
const EXPRESSIONS: Record<Exclude<CueKind, 'shake'>, Expression> = {
  smile: { values: { smile: 1, squint: 0.4 }, holdMs: 1300 },
  worried: { values: { browInner: 1, eyeWide: 0.5, lipPress: 0.25, dy: 3 }, holdMs: 1800 },
  sad: { values: { browInner: 0.9, frown: 0.7, eyesClosed: 0.25, gazeY: 0.8, dy: 9 }, holdMs: 2200 },
  averted: { values: { eyesClosed: 0.3, gazeX: -0.9, gazeY: 0.5, tilt: -9, dy: 4 }, holdMs: 1500 },
  knee: lookDown,
  tummy: lookDown,
  arm: { values: { eyesClosed: 0.45, gazeX: 0.7, gazeY: 0.8, dy: 7, tilt: 9 }, holdMs: 1500 },
  chest: { values: { browInner: 0.7, frown: 0.35, squint: 0.4, eyesClosed: 0.2 }, holdMs: 2400, hand: 'chest' },
  jaw: {
    values: { browInner: 0.6, frown: 0.3, squint: 0.4, eyesClosed: 0.2, tilt: -4 },
    holdMs: 2400,
    hand: 'jaw',
  },
  shrug: { values: { browRaise: 1, frown: 0.25, shoulders: 11, tilt: 8 }, holdMs: 1000 },
}
// Without a drawing of the hand, the discomfort shows in the face and a look down.
const WITHOUT_HAND: Partial<Values> = { eyesClosed: 0.4, gazeY: 0.8, dy: 7 }

const RISE_MS = 300
const FALL_MS = 450
// A feeling comes faster than it goes.
const MOOD_RISE_MS = 220
const MOOD_FALL_MS = 650
// Short, so that the hand is not seen twice on the way: it reads as a quick change of pose.
const HAND_FADE_MS = 90
const SIGH_MS = 2600

const clamp = (value: number) => Math.max(0, Math.min(1, value))
const between = (from: number, to: number) => from + Math.random() * (to - from)

// Rises, holds, falls: 0 to 1.
const envelope = (age: number, holdMs: number) =>
  clamp(Math.min(age / RISE_MS, (RISE_MS + holdMs + FALL_MS - age) / FALL_MS))

// How open each mouth shape is.
const OPENNESS: Record<string, number> = {
  viseme_aa: 1, viseme_O: 0.75, viseme_E: 0.6, viseme_I: 0.45, viseme_U: 0.4, viseme_RR: 0.4,
  viseme_CH: 0.35, viseme_kk: 0.35, viseme_DD: 0.3, viseme_nn: 0.25, viseme_SS: 0.22, viseme_TH: 0.3,
  viseme_FF: 0.12, viseme_PP: 0, viseme_sil: 0,
}
// HeadAudio gives each shape at most this strength.
const FULL_VISEME = 0.65
// Most shapes of ordinary speech are small: enlarged so that they can be seen on screen.
const MOUTH_GAIN = 1.25

// How one patient differs from another.
interface Temperament {
  restingSmile: number
  liveliness: number
  // How openly feelings show: 1 is as drawn up in moods.ts.
  expressiveness: number
}

export function createPuppet(hands: { chest: boolean; jaw: boolean }, temperament: Temperament) {
  const shapes = new Map<string, number>()
  let expression: { spec: Expression; start: number } | null = null
  let motion: { kind: 'shake' | 'nod'; start: number } | null = null
  let thinkingUntil = 0
  let mood: PatientMood = { emotion: 'neutral', intensity: 0 }
  let nextBlinkAt = performance.now() + 2000
  let blinkStart = -1000
  let nextGlanceAt = 0
  let glance: { until: number; x: number; y: number } | null = null
  let nextDartAt = 0
  let dart: [number, number] = [0, 0]
  let nextSighAt = Number.POSITIVE_INFINITY
  let sighStart = Number.NEGATIVE_INFINITY
  let mouthOpen = 0
  let mouthRound = 0
  // The loudness of speech, followed slowly: what rises above it is a stress on a word.
  let speechLevel = 0
  let beat = 0
  // The mood as it shows now, on its way to the one the server set.
  const felt = zeroes()
  // Channels ease towards their targets, so that a stopped movement does not jump.
  const current = zeroes()
  let handName: 'chest' | 'jaw' | null = null
  let handAlpha = 0

  let speaking = false

  const lookOf = (): MoodLook => LOOKS[mood.emotion]

  const body: PatientBody = {
    setSpeaking(value) {
      speaking = value
    },
    setMood(next) {
      const now = performance.now()
      const changed = next.emotion !== mood.emotion
      mood = next
      if (!changed) return
      const { glance: glances, sighEveryMs } = lookOf()
      // The new feeling shows in the eyes at once.
      glance = null
      nextGlanceAt = now + (glances?.everyMs ?? 0) * 0.6
      nextBlinkAt = Math.min(nextBlinkAt, now + 250)
      nextSighAt = sighEveryMs === null ? Number.POSITIVE_INFINITY : now + sighEveryMs * 0.35
      // Relief is a breath out.
      if (next.emotion === 'relieved') sighStart = now
    },
    react(cue) {
      const now = performance.now()
      if (cue === 'shake') motion = { kind: 'shake', start: now }
      else expression = { spec: EXPRESSIONS[cue], start: now }
    },
    nod() {
      if (lookOf().nods) motion = { kind: 'nod', start: performance.now() }
    },
    stop() {
      expression = null
      motion = null
    },
    lookAtStudent() {
      thinkingUntil = 0
    },
    lookAway(ms) {
      thinkingUntil = performance.now() + ms
    },
  }

  return {
    body,

    hear(shape: string, value: number) {
      shapes.set(shape, value)
    },

    pose(now: number, dtMs: number): Pose {
      const ease = (from: number, to: number, ms: number) => from + (to - from) * clamp(dtMs / ms)

      let open = 0
      let rounded = 0
      let total = 0
      for (const [shape, value] of shapes) {
        const strength = value / FULL_VISEME
        open += strength * (OPENNESS[shape] ?? 0)
        total += strength
        if (shape === 'viseme_O' || shape === 'viseme_U') rounded += strength
      }
      mouthOpen = ease(mouthOpen, clamp(open * MOUTH_GAIN), 45)
      mouthRound = ease(mouthRound, total > 0.05 ? clamp(rounded / total) : 0, 80)
      speechLevel = ease(speechLevel, mouthOpen, 450)
      beat = ease(beat, speaking ? clamp((mouthOpen - speechLevel) * 2.5) : 0, 110)

      // The mood.
      const look = lookOf()
      const amount = strengthOf(mood) * temperament.expressiveness
      const target = zeroes()
      for (const channel of FACE_CHANNELS) target[channel] = clamp((look.face[channel] ?? 0) * amount)
      target.dy = look.dy * amount
      target.tilt = look.tilt * amount
      target.shoulders = look.shoulders * amount
      target.lean = clamp(look.lean * amount)
      for (const channel of CHANNELS) {
        const rising = Math.abs(target[channel]) > Math.abs(felt[channel])
        felt[channel] = ease(felt[channel], target[channel], rising ? MOOD_RISE_MS : MOOD_FALL_MS)
      }
      const wanted: Values = { ...felt }
      let wantedHand: 'chest' | 'jaw' | null = null

      // Where the eyes are: the mood's resting place, with glances away from it.
      if (look.glance && now >= nextGlanceAt) {
        const [x, y] = look.glance.to
        const side = look.glance.mirror && Math.random() < 0.5 ? -1 : 1
        glance = { until: now + look.glance.holdMs * between(0.7, 1.3), x: x * side, y }
        nextGlanceAt = glance.until + look.glance.everyMs * between(0.6, 1.4)
      }
      if (glance && now >= glance.until) glance = null
      // Eyes are never quite still. Anger holds its stare.
      if (now >= nextDartAt) {
        dart = [between(-0.18, 0.18), between(-0.12, 0.12)]
        nextDartAt = now + between(700, 2600)
      }
      const steady = mood.emotion === 'defensive' ? 0.15 : 1
      const [eyesX, eyesY] = glance ? [glance.x, glance.y] : look.gaze
      const pull = glance ? 1 : Math.min(1, amount * 1.15)
      wanted.gazeX = eyesX * pull + dart[0] * steady
      wanted.gazeY = eyesY * pull + dart[1] * steady

      // A reaction to the patient's own words, over the mood.
      if (expression) {
        const { spec, start } = expression
        const age = now - start
        const share = envelope(age, spec.holdMs)
        const hand = spec.hand && hands[spec.hand] ? spec.hand : null
        const values = spec.hand && !hand ? { ...spec.values, ...WITHOUT_HAND } : spec.values
        // A polite smile, for example, loosens a tight mouth for a moment.
        const smiling = (values.smile ?? 0) * share
        wanted.frown *= 1 - smiling
        wanted.lipPress *= 1 - smiling
        for (const channel of CHANNELS) {
          const value = values[channel]
          if (value === undefined) continue
          if (channel === 'gazeX' || channel === 'gazeY') {
            wanted[channel] += (value - wanted[channel]) * share
          } else if (channel === 'dx' || channel === 'dy' || channel === 'tilt' || channel === 'shoulders') {
            wanted[channel] += value * share
          } else {
            wanted[channel] = Math.max(wanted[channel], value * share)
          }
        }
        // The head cannot sink further than the neck allows.
        wanted.dy = Math.min(13, wanted.dy)
        if (hand && age < RISE_MS + spec.holdMs) wantedHand = hand
        if (age > RISE_MS + spec.holdMs + FALL_MS) expression = null
      }

      // Thinking: the eyes go up and aside, and the head leans away for a moment.
      if (now < thinkingUntil && !expression) {
        wanted.tilt -= 6
        wanted.eyesClosed = Math.max(wanted.eyesClosed, 0.1)
        // Only a patient at ease looks up to think.
        if (mood.emotion === 'neutral') {
          wanted.gazeX = -0.8
          wanted.gazeY = -0.6
        }
      }

      // The resting face returns once an expression is over.
      if (!expression && mood.emotion === 'neutral') wanted.smile = temperament.restingSmile

      // Stresses in speech: the brows and head go with them, harder in anger.
      const stress = beat * look.beat
      if (mood.emotion === 'defensive') wanted.browLower = clamp(wanted.browLower + 0.25 * stress)
      else wanted.browRaise = clamp(wanted.browRaise + 0.3 * stress)
      wanted.dy += 2.6 * stress

      // Breathing and small idle movement. The pace is the same in every mood.
      wanted.dy += 0.5 * Math.sin(now / 640)
      wanted.shoulders += 1.4 * Math.sin(now / 640 - 0.5)
      const sway = 1.4 * Math.sin(now / 2300) + (speaking ? 1.6 * Math.sin(now / 410) : 0)
      wanted.tilt += temperament.liveliness * sway

      for (const channel of CHANNELS) current[channel] = ease(current[channel], wanted[channel], 90)

      // Quick movements are added after the smoothing, which would flatten them.
      let { dx, dy, shoulders } = current
      const restless = look.fidget * amount
      dx += restless * (0.7 * Math.sin(now / 530) + 0.3 * Math.sin(now / 150))
      dy += restless * 0.4 * Math.sin(now / 370)
      if (now >= nextSighAt && !speaking) {
        sighStart = now
        nextSighAt = now + (look.sighEveryMs ?? 0) * between(0.8, 1.3)
      }
      const sighAge = now - sighStart
      if (sighAge >= 0 && sighAge < SIGH_MS) {
        // In, up; then out, and the shoulders drop.
        const breath = Math.sin((sighAge / SIGH_MS) * Math.PI * 2)
        shoulders += 6 * breath
        dy -= 1.5 * breath
      }
      if (motion) {
        const age = now - motion.start
        const length = motion.kind === 'shake' ? 1300 : 900
        if (age >= length) motion = null
        else if (motion.kind === 'shake') dx += 9 * Math.sin((age / 430) * Math.PI * 2) * (1 - age / length)
        else dy += 9 * Math.max(0, Math.sin((age / 450) * Math.PI * 2))
      }

      if (now >= nextBlinkAt) {
        blinkStart = now
        nextBlinkAt = now + look.blinkEveryMs * between(0.6, 1.5)
      }
      const blinkAge = now - blinkStart
      const blink = blinkAge < look.blinkMs ? Math.sin((blinkAge / look.blinkMs) * Math.PI) : 0

      if (wantedHand) handName = wantedHand
      handAlpha = clamp(handAlpha + ((wantedHand ? 1 : -1) * dtMs) / HAND_FADE_MS)

      return {
        ...current,
        dx,
        dy,
        shoulders,
        eyesClosed: clamp(Math.max(current.eyesClosed, blink)),
        mouthOpen: Math.max(mouthOpen, speaking ? 0 : look.parted * amount),
        mouthRound,
        hand: handName && handAlpha > 0 ? { name: handName, alpha: handAlpha } : null,
      }
    },
  }
}
