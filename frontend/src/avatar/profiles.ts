import { MARGARET_FACE, ROBERT_FACE, type Face } from './puppet2d/faces'

// How each patient looks and carries themselves. This file reaches the browser, so it may
// hold only what a student would see in the room: never a clinical fact, and no rule tied
// to one.

interface Manner {
  // Chance of moving the hands while starting to answer, 0 to 1.
  handTalk: number
  // Time between nods while listening.
  nodEveryMs: number
}

export interface Avatar3D extends Manner {
  kind: '3d'
  // A GLB in public/avatars/.
  url: string
  body: 'M' | 'F'
  // 'upper' is close enough to read the face and still shows a hand raised to the chest.
  view: 'mid' | 'upper'
  // Share of the time spent looking at the student, 0 to 1.
  idleEyeContact: number
  speakingEyeContact: number
  // How much the head moves, 0 to 1.
  headMove: number
  // Resting face, as blendshape values.
  baseline?: Record<string, number>
}

export interface Avatar2D extends Manner {
  kind: '2d'
  // Where the face is in the base drawing.
  face: Face
  // A faint smile when nothing else is happening, 0 to 1.
  restingSmile: number
  // How much the head moves by itself: 1 is calm.
  liveliness: number
  // Drawings in public/avatars/, all of the same pose (see puppet2d/draw.ts).
  drawings: {
    base: string
    // Optional: without them the face shows the discomfort.
    handChest: string
    handJaw: string
  }
}

// If an avatar cannot be loaded, the earlier simple drawing is shown instead.
export type AvatarProfile = Avatar3D | Avatar2D

const PROFILES: Record<string, AvatarProfile> = {
  // Reserved: little movement, few nods.
  case_01: {
    kind: '2d',
    face: ROBERT_FACE,
    restingSmile: 0,
    liveliness: 1,
    drawings: {
      base: '/avatars/robert_base.png',
      handChest: '/avatars/robert_hand_chest.png',
      handJaw: '/avatars/robert_hand_jaw.png',
    },
    handTalk: 0,
    nodEveryMs: 6500,
  },
  // Warm and animated: a gentle smile, more movement, frequent nods.
  case_02: {
    kind: '2d',
    face: MARGARET_FACE,
    restingSmile: 0.35,
    liveliness: 1.7,
    drawings: {
      base: '/avatars/margaret_base.png',
      handChest: '/avatars/margaret_hand_chest.png',
      handJaw: '/avatars/margaret_hand_jaw.png',
    },
    handTalk: 0,
    nodEveryMs: 4000,
  },
}

export const avatarProfile = (patientId: string): AvatarProfile | null =>
  Object.hasOwn(PROFILES, patientId) ? PROFILES[patientId] : null
