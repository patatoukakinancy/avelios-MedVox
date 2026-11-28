// The 2D patient's movements. It answers the same requests as the 3D one, so that
// behaviour.ts does not need to know which of the two it is driving.
import type { BehaviourTarget } from '../types'
import type { Pose } from './draw'

type Channel = 'eyesClosed' | 'browInner' | 'browRaise' | 'smile' | 'dx' | 'dy' | 'tilt'

interface Expression {
  values: Partial<Record<Channel, number>>
  holdMs: number
  hand?: 'chest' | 'jaw'
}

const lookDown: Expression = { values: { eyesClosed: 0.55, dy: 9 }, holdMs: 1300 }
// "tilt" and "dx" are positive towards the patient's left, the right of the picture.
const EXPRESSIONS: Record<string, Expression> = {
  mv_smile: { values: { smile: 1 }, holdMs: 1300 },
  mv_worried: { values: { browInner: 1, dy: 3 }, holdMs: 1800 },
  mv_sad: { values: { browInner: 0.9, eyesClosed: 0.5, dy: 9 }, holdMs: 2200 },
  mv_averted: { values: { eyesClosed: 0.45, tilt: -9, dy: 4 }, holdMs: 1500 },
  mv_knee: lookDown,
  mv_tummy: lookDown,
  mv_arm: { values: { eyesClosed: 0.55, dy: 7, tilt: 9 }, holdMs: 1500 },
  mv_chest: { values: { browInner: 0.7, eyesClosed: 0.25 }, holdMs: 2400, hand: 'chest' },
  mv_jaw: { values: { browInner: 0.6, eyesClosed: 0.25, tilt: -4 }, holdMs: 2400, hand: 'jaw' },
  shrug: { values: { browRaise: 1, tilt: 8 }, holdMs: 1000 },
}
// Without a drawing of the hand, the discomfort shows in the face and a look down.
const WITHOUT_HAND: Partial<Record<Channel, number>> = { eyesClosed: 0.4, dy: 7 }

const RISE_MS = 300
const FALL_MS = 450
const HAND_FADE_MS = 160
const BLINK_MS = 170

const clamp = (value: number) => Math.max(0, Math.min(1, value))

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

// How one patient differs from another when nothing in particular is happening.
interface Temperament {
  restingSmile: number
  liveliness: number
}

export function createPuppet(hands: { chest: boolean; jaw: boolean }, temperament: Temperament) {
  const shapes = new Map<string, number>()
  let expression: { spec: Expression; start: number } | null = null
  let motion: { kind: 'shake' | 'nod'; start: number } | null = null
  let thinkingUntil = 0
  let nextBlinkAt = performance.now() + 2000
  let blinkStart = -1000
  let mouthOpen = 0
  let mouthRound = 0
  // Channels ease towards their targets, so that a stopped movement does not jump.
  const current: Record<Channel, number> = {
    eyesClosed: 0, browInner: 0, browRaise: 0, smile: 0, dx: 0, dy: 0, tilt: 0,
  }
  let handName: 'chest' | 'jaw' | null = null
  let handAlpha = 0

  const target: BehaviourTarget = {
    stateName: 'idle',
    animEmojis: {},
    playGesture(name) {
      const now = performance.now()
      if (name === 'no') motion = { kind: 'shake', start: now }
      else if (name === 'yes') motion = { kind: 'nod', start: now }
      else if (Object.hasOwn(EXPRESSIONS, name)) expression = { spec: EXPRESSIONS[name], start: now }
    },
    stopGesture() {
      expression = null
      motion = null
    },
    speakWithHands() {},
    lookAtCamera() {
      thinkingUntil = 0
    },
    lookAhead(ms) {
      thinkingUntil = performance.now() + ms
    },
    makeEyeContact() {
      thinkingUntil = 0
    },
  }

  return {
    target,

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

      const wanted: Record<Channel, number> = {
        eyesClosed: 0, browInner: 0, browRaise: 0, smile: 0, dx: 0, dy: 0, tilt: 0,
      }
      let wantedHand: 'chest' | 'jaw' | null = null

      if (expression) {
        const { spec, start } = expression
        const age = now - start
        const amount = envelope(age, spec.holdMs)
        const hand = spec.hand && hands[spec.hand] ? spec.hand : null
        const values = spec.hand && !hand ? { ...spec.values, ...WITHOUT_HAND } : spec.values
        for (const [channel, value] of Object.entries(values)) wanted[channel as Channel] = value * amount
        if (hand && age < RISE_MS + spec.holdMs) wantedHand = hand
        if (age > RISE_MS + spec.holdMs + FALL_MS) expression = null
      }

      // Thinking: the head leans away for a moment.
      if (now < thinkingUntil && !expression) {
        wanted.tilt = -6
        wanted.eyesClosed = 0.2
      }

      // The resting face returns once an expression is over.
      if (!expression) wanted.smile = temperament.restingSmile

      // Breathing and small idle movement.
      wanted.dy += 1.1 * Math.sin(now / 640)
      const sway = 1.4 * Math.sin(now / 2300) + (target.stateName === 'speaking' ? 1.6 * Math.sin(now / 410) : 0)
      wanted.tilt += temperament.liveliness * sway

      for (const channel of Object.keys(current) as Channel[]) {
        current[channel] = ease(current[channel], wanted[channel], 90)
      }

      // Quick movements are added after the smoothing, which would flatten them.
      let { dx, dy } = current
      if (motion) {
        const age = now - motion.start
        const length = motion.kind === 'shake' ? 1300 : 900
        if (age >= length) motion = null
        else if (motion.kind === 'shake') dx += 9 * Math.sin((age / 430) * Math.PI * 2) * (1 - age / length)
        else dy += 9 * Math.max(0, Math.sin((age / 450) * Math.PI * 2))
      }

      if (now >= nextBlinkAt) {
        blinkStart = now
        nextBlinkAt = now + 2200 + Math.random() * 3600
      }
      const blinkAge = now - blinkStart
      const blink = blinkAge < BLINK_MS ? Math.sin((blinkAge / BLINK_MS) * Math.PI) : 0

      if (wantedHand) handName = wantedHand
      handAlpha = clamp(handAlpha + ((wantedHand ? 1 : -1) * dtMs) / HAND_FADE_MS)

      return {
        ...current,
        dx,
        dy,
        eyesClosed: clamp(Math.max(current.eyesClosed, blink)),
        mouthOpen,
        mouthRound,
        hand: handName && handAlpha > 0 ? { name: handName, alpha: handAlpha } : null,
      }
    },
  }
}
