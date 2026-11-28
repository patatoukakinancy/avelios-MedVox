// How each patient looks and carries themselves. This file reaches the browser, so it may
// hold only what a student would see in the room: never a clinical fact, and no rule tied
// to one.

export interface AvatarProfile {
  // A GLB in public/avatars/. If it cannot be loaded, the drawing is shown instead.
  url: string
  body: 'M' | 'F'
  // 'upper' is close enough to read the face and still shows a hand raised to the chest.
  view: 'mid' | 'upper'
  // Share of the time spent looking at the student, 0 to 1.
  idleEyeContact: number
  speakingEyeContact: number
  // How much the head moves, 0 to 1.
  headMove: number
  // Chance of moving the hands while starting to answer, 0 to 1.
  handTalk: number
  // Time between nods while listening.
  nodEveryMs: number
  // Resting face, as blendshape values.
  baseline?: Record<string, number>
}

const PROFILES: Record<string, AvatarProfile> = {
  // Reserved: steady gaze, little movement.
  case_01: {
    url: '/avatars/case_01.glb',
    body: 'M',
    view: 'upper',
    idleEyeContact: 0.35,
    speakingEyeContact: 0.5,
    headMove: 0.3,
    handTalk: 0.15,
    nodEveryMs: 6500,
  },
  // Warm and animated. The placeholder is the CC0 sample avatar until she has her own.
  case_02: {
    url: '/avatars/placeholder.glb',
    body: 'F',
    view: 'upper',
    idleEyeContact: 0.5,
    speakingEyeContact: 0.7,
    headMove: 0.6,
    handTalk: 0.6,
    nodEveryMs: 4000,
    baseline: { mouthSmileLeft: 0.15, mouthSmileRight: 0.15 },
  },
}

export const avatarProfile = (patientId: string): AvatarProfile | null =>
  Object.hasOwn(PROFILES, patientId) ? PROFILES[patientId] : null
