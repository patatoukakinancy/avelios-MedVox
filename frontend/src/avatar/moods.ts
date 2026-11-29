// How each feeling from the server (CONTRACT.md, patient_state) looks. The same for every
// patient, with no case information.
//
// A drawing must not show signs of illness, and neither may its movements: a face here is
// always symmetric, the skin never changes, and breathing keeps its pace.
import type { Emotion, PatientMood } from '../protocol'

// Parts of the face, each 0 to 1.
export const FACE_CHANNELS = [
  'eyesClosed', 'browInner', 'browRaise', 'browLower', 'knit', 'smile', 'frown', 'lipPress', 'eyeWide',
  'squint',
] as const
export type FaceChannel = (typeof FACE_CHANNELS)[number]

export interface MoodLook {
  face: Partial<Record<FaceChannel, number>>
  // Pixels down, a lean to the side, shoulders raised (+) or dropped (-), and a lean forward.
  dy: number
  tilt: number
  shoulders: number
  lean: number
  // Where the eyes rest, -1 to 1: positive is to the right of the picture, and down.
  gaze: [number, number]
  // Now and then the eyes leave that place for a moment. "mirror" picks either side.
  glance: { everyMs: number; holdMs: number; to: [number, number]; mirror: boolean } | null
  blinkEveryMs: number
  blinkMs: number
  // Small restless movements of the head, in pixels.
  fidget: number
  // A slow deep breath out, now and then.
  sighEveryMs: number | null
  // How much the head and brows beat in time with speech.
  beat: number
  // Whether the patient still nods along while listening.
  nods: boolean
  // Lips slightly apart while silent.
  parted: number
}

const CALM: MoodLook = {
  face: {},
  dy: 0,
  tilt: 0,
  shoulders: 0,
  lean: 0,
  gaze: [0, 0],
  glance: null,
  blinkEveryMs: 3800,
  blinkMs: 170,
  fidget: 0,
  sighEveryMs: null,
  beat: 1,
  nods: true,
  parted: 0,
}

export const LOOKS: Record<Emotion, MoodLook> = {
  neutral: CALM,
  // Sadness: inner brows up, mouth down, eyes on the floor. The lids only a little lowered:
  // more would look sleepy or unwell.
  hurt: {
    ...CALM,
    face: { browInner: 1, frown: 1, eyesClosed: 0.15 },
    dy: 8,
    tilt: -5,
    shoulders: -6,
    gaze: [-0.25, 0.85],
    glance: { everyMs: 3400, holdMs: 900, to: [0, 0.1], mirror: false },
    blinkEveryMs: 4300,
    blinkMs: 280,
    sighEveryMs: 8000,
    beat: 0.4,
    nods: false,
  },
  // Anxiety: brows up and knitted, wide eyes that will not settle, tense shoulders.
  worried: {
    ...CALM,
    face: { browInner: 1, browRaise: 0.5, browLower: 0.12, knit: 0.8, eyeWide: 0.95, lipPress: 0.45, frown: 0.45 },
    dy: 2,
    shoulders: 6,
    glance: { everyMs: 1300, holdMs: 520, to: [0.85, 0.15], mirror: true },
    blinkEveryMs: 1800,
    blinkMs: 150,
    fidget: 1.6,
    beat: 1.2,
  },
  // Anger: brows down in a V, narrowed eyes that hold the student's, tight mouth, chin down.
  defensive: {
    ...CALM,
    face: { browLower: 1, squint: 0.75, lipPress: 0.9, frown: 0.5, eyesClosed: 0.07 },
    dy: 5,
    shoulders: 3,
    lean: 1,
    blinkEveryMs: 6500,
    blinkMs: 140,
    beat: 1.6,
    nods: false,
  },
  shocked: {
    ...CALM,
    face: { browRaise: 1, browInner: 0.35, eyeWide: 1, frown: 0.4 },
    dy: -4,
    shoulders: 5,
    blinkEveryMs: 7000,
    beat: 0.6,
    nods: false,
    parted: 0.22,
  },
  embarrassed: {
    ...CALM,
    face: { browInner: 0.5, smile: 0.25, lipPress: 0.55, eyesClosed: 0.18 },
    dy: 5,
    tilt: -9,
    shoulders: 4,
    gaze: [-0.85, 0.75],
    glance: { everyMs: 2600, holdMs: 600, to: [0, 0], mirror: false },
    blinkEveryMs: 2300,
    beat: 0.6,
    nods: false,
  },
  relieved: {
    ...CALM,
    face: { browRaise: 0.25, smile: 0.55, squint: 0.25, eyesClosed: 0.14 },
    dy: 2,
    tilt: 4,
    shoulders: -3,
  },
  warm: {
    ...CALM,
    face: { smile: 0.95, squint: 0.5, browRaise: 0.2 },
    tilt: 6,
  },
}

// How strongly intensity 0 to 3 shows. Even 1 has to be seen on a small screen.
const STRENGTH = [0, 0.65, 0.85, 1]

export const strengthOf = ({ emotion, intensity }: PatientMood) =>
  emotion === 'neutral' ? 0 : (STRENGTH[intensity] ?? 1)
