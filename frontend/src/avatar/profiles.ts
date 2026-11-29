import { MARGARET_FACE, ROBERT_FACE, type Face } from './puppet2d/faces'

// How each patient looks and carries themselves. This file reaches the browser, so it may
// hold only what a student would see in the room: never a clinical fact, and no rule tied
// to one.

// If a patient's drawing cannot be loaded, the earlier simple drawing is shown instead.
export interface AvatarProfile {
  // Where the face is in the base drawing.
  face: Face
  // A faint smile when nothing else is happening, 0 to 1.
  restingSmile: number
  // How much the head moves by itself: 1 is calm.
  liveliness: number
  // How openly feelings show on the face and body (see moods.ts): 1 is fully.
  expressiveness: number
  // Time between nods while listening.
  nodEveryMs: number
  // Drawings in public/avatars/, all of the same pose (see puppet2d/draw.ts).
  drawings: {
    base: string
    // Optional: without them the face shows the discomfort.
    handChest: string
    handJaw: string
  }
}

const PROFILES: Record<string, AvatarProfile> = {
  // Reserved: little movement, few nods.
  case_01: {
    face: ROBERT_FACE,
    restingSmile: 0,
    liveliness: 1,
    expressiveness: 0.92,
    nodEveryMs: 6500,
    drawings: {
      base: '/avatars/robert_base.png',
      handChest: '/avatars/robert_hand_chest.png',
      handJaw: '/avatars/robert_hand_jaw.png',
    },
  },
  // Warm and animated: a gentle smile, more movement, frequent nods.
  case_02: {
    face: MARGARET_FACE,
    restingSmile: 0.35,
    liveliness: 1.7,
    expressiveness: 1.08,
    nodEveryMs: 4000,
    drawings: {
      base: '/avatars/margaret_base.png',
      handChest: '/avatars/margaret_hand_chest.png',
      handJaw: '/avatars/margaret_hand_jaw.png',
    },
  },
}

export const avatarProfile = (patientId: string): AvatarProfile | null =>
  Object.hasOwn(PROFILES, patientId) ? PROFILES[patientId] : null
