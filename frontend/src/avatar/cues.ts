// Chooses body language from the words the patient is saying. Plain rules: no model call,
// no extra delay. The rules are the same for every patient and hold no case information.
//
// A gesture towards the body is a clinical sign, so it is made only when the patient says
// something about their own body in a sentence with no negation. When in doubt, no gesture.

export type CueKind =
  | 'chest'
  | 'jaw'
  | 'arm'
  | 'tummy'
  | 'knee'
  | 'shrug'
  | 'sad'
  | 'worried'
  | 'averted'
  | 'shake'
  | 'smile'

export interface Cue {
  // Position in the reply, in characters: used to time the cue against the voice.
  at: number
  kind: CueKind
}

export const BODY_CUES: ReadonlySet<CueKind> = new Set(['chest', 'jaw', 'arm', 'tummy', 'knee'])

// A second expression sooner than this (about 3 s of speech) looks restless.
const MIN_GAP_CHARS = 45

const NEGATION = /\b(?:no|not|never|nothing|none|nor|neither|without|cannot)\b|n't\b/i

// "my" is required: it keeps "her heart" or "his knee" from moving the patient's body.
const BODY_PART = /\bmy (?:(?:left|right|own|poor|bad|dodgy) )?(chest|jaw|arm|tummy|stomach|knee)s?\b/i

const SHRUG = /\b(?:i suppose|not (?:really |too |quite )?sure|i don't know|i couldn't (?:say|tell)|hard to say|maybe|perhaps)\b/i
const SAD = /\b(?:passed away|passed on|died|lonely|loneliness|miss (?:him|her|them)|felt (?:\w+ )?low)\b/i
const WORRIED = /\b(?:scared|scares|scary|worried|worry|worries|worrying|afraid|frightened|frightens|frightening|anxious|heart attack|i hope not)\b/i
const AVERTED = /\b(?:between (?:us|you and me)|embarrass\w*|a bit awkward|didn't like to say|to be honest|honestly)\b/i
const SMILE = /\b(?:thank you|thanks|dear|mustn't grumble|lovely)\b/i
// Only a "no" that opens the sentence is shaken: "I didn't like to say" is not a "no".
const OPENING_NO = /^\W*(?:(?:oh|well|um|er|ah)\W+)?(?!no (?:problem|worries)|not (?:too )?bad)(?:no|nope|never|not)\b/i

// "not worried" and "don't worry" are not worry.
function isNegated(sentence: string, index: number) {
  const before = sentence.slice(0, index).split(/\s+/).filter(Boolean).slice(-3).join(' ')
  return NEGATION.test(before.split(/[,;:]/).at(-1) ?? '')
}

function cueFor(sentence: string): Cue | null {
  const find = (pattern: RegExp) => pattern.exec(sentence)

  const body = find(BODY_PART)
  if (body && !NEGATION.test(sentence) && !sentence.trimEnd().endsWith('?')) {
    const part = body[1].toLowerCase()
    return { at: body.index, kind: part === 'stomach' ? 'tummy' : (part as CueKind) }
  }

  const shrug = find(SHRUG)
  if (shrug) return { at: shrug.index, kind: 'shrug' }

  const feelings: [CueKind, RegExp][] = [
    ['sad', SAD],
    ['worried', WORRIED],
  ]
  for (const [kind, pattern] of feelings) {
    const match = find(pattern)
    // "I hope not" contains its own "not", which comes after the start of the match.
    if (match && !isNegated(sentence, match.index)) return { at: match.index, kind }
  }

  const averted = find(AVERTED)
  if (averted) return { at: averted.index, kind: 'averted' }

  if (OPENING_NO.test(sentence)) return { at: 0, kind: 'shake' }

  const smile = find(SMILE)
  return smile ? { at: smile.index, kind: 'smile' } : null
}

// At most one cue per finished sentence, in order. Text still being received is ignored, so
// the cues already returned stay the same while the reply grows.
export function cuesFor(reply: string): Cue[] {
  const text = reply.replaceAll('’', "'")
  const cues: Cue[] = []
  let lastAt = -MIN_GAP_CHARS
  for (const match of text.matchAll(/[^.!?]+[.!?]+(?=\s|$)/g)) {
    const sentence = match[0].trimStart()
    const start = match.index + match[0].length - sentence.length
    const cue = cueFor(sentence)
    if (!cue) continue
    const at = start + cue.at
    // Body gestures are never dropped for being close to another cue.
    if (!BODY_CUES.has(cue.kind) && at - lastAt < MIN_GAP_CHARS) continue
    cues.push({ at, kind: cue.kind })
    lastAt = at
  }
  return cues
}
