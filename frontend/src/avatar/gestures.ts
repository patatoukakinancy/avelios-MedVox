// How each cue looks. Faces leave the mouth mostly alone, so that lip-sync stays readable.
import type { CueKind } from './cues'
import type { Animation, BehaviourTarget } from './types'

// Where the right hand goes, measured from the right shoulder: x towards the patient's left,
// y up, z forward. Tune here if an avatar has different proportions.
const HAND_TARGETS = {
  chest: { x: 0.07, y: -0.12, z: 0.3 },
  jaw: { x: 0.08, y: 0.18, z: 0.24 },
}

// Reach the expression, hold it, let it go.
const face = (values: Record<string, number>, holdMs: number): Animation => ({
  dt: [350, holdMs, 500],
  vs: Object.fromEntries(Object.entries(values).map(([shape, v]) => [shape, [v, v, 0]])),
})

// The same with the gaze away from the student.
const lookingAway = (values: Record<string, number>, holdMs: number): Animation => {
  const animation = face(values, holdMs)
  animation.vs.eyeContact = [0, 0, null]
  return animation
}

// The hand goes out, stays, and returns to where the pose had it.
const touch = (target: { x: number; y: number; z: number }): Animation => ({
  dt: [100, 2400, 700],
  vs: {
    handRight: [{ ...target, d: 700 }, { d: 700 }, null],
    browInnerUp: [0.5, 0.5, 0],
    eyeSquintLeft: [0.35, 0.35, 0],
    eyeSquintRight: [0.35, 0.35, 0],
    bodyRotateX: [0.07, 0.07, 0],
  },
})

const ANIMATIONS: Record<string, Animation> = {
  mv_chest: touch(HAND_TARGETS.chest),
  mv_jaw: touch(HAND_TARGETS.jaw),
  // The hand cannot reach the other arm convincingly (it ends up on the ribs, which would
  // read as chest pain), so the patient looks down at the left arm instead.
  mv_arm: lookingAway({ eyesRotateY: 0.6, eyesLookDown: 0.6, bodyRotateY: 0.25, bodyRotateX: 0.15 }, 1500),
  // A hand on the tummy would be below the picture: a look down instead.
  mv_tummy: lookingAway({ eyesLookDown: 0.8, bodyRotateX: 0.2, browInnerUp: 0.4 }, 1400),
  // The knee is out of the picture: a look down towards it.
  mv_knee: lookingAway({ eyesLookDown: 0.7, bodyRotateX: 0.25, browInnerUp: 0.3 }, 1200),
  mv_sad: lookingAway(
    { browInnerUp: 0.9, mouthFrownLeft: 0.35, mouthFrownRight: 0.35, eyesLookDown: 0.6, bodyRotateX: 0.18 },
    2200,
  ),
  mv_worried: lookingAway(
    { browInnerUp: 0.8, mouthFrownLeft: 0.2, mouthFrownRight: 0.2, eyesLookDown: 0.35, bodyRotateX: 0.1 },
    1800,
  ),
  mv_averted: lookingAway({ eyesRotateY: 0.5, bodyRotateY: 0.25, eyesLookDown: 0.35, browInnerUp: 0.35 }, 1500),
  mv_smile: face({ mouthSmileLeft: 0.4, mouthSmileRight: 0.4, eyeSquintLeft: 0.3, eyeSquintRight: 0.3 }, 1300),
  // Brings the hand back after an interrupted touch.
  mv_release: { dt: [20, 400], vs: { handRight: [{ d: 400 }, null] } },
}

export function registerGestures(head: BehaviourTarget) {
  Object.assign(head.animEmojis, ANIMATIONS)
}

export function perform(head: BehaviourTarget, kind: CueKind) {
  // A duration of 0 keeps the timing written above.
  if (kind === 'shake') head.playGesture('no', 0)
  else if (kind === 'shrug') head.playGesture('shrug', 2)
  else head.playGesture(`mv_${kind}`, 0)
}

// Stops whatever the body is doing, for example when the student interrupts.
export function release(head: BehaviourTarget) {
  head.stopGesture(300)
  head.playGesture('mv_release', 0)
}

export function nod(head: BehaviourTarget) {
  head.playGesture('yes', 0)
}
