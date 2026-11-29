import type { PatientMood } from '../protocol'
import type { CueKind } from './cues'

// What behaviour.ts can ask the patient's body to do.
export interface PatientBody {
  setSpeaking(speaking: boolean): void
  // The lasting feeling under everything else, until the next one.
  setMood(mood: PatientMood): void
  // Shows the body language for something the patient is saying.
  react(cue: CueKind): void
  // An encouraging nod while listening.
  nod(): void
  // Drops whatever the body is doing, for example when the student interrupts.
  stop(): void
  lookAtStudent(): void
  // A glance away, as when thinking.
  lookAway(ms: number): void
}

// The parts of HeadAudio that this app uses.
export interface LipSyncNode extends AudioWorkletNode {
  // The mouth shape being formed; -1 closes the mouth.
  visemeActive: number
  onvalue: ((shape: string, value: number) => void) | null
  loadModel(url: string): Promise<void>
  update(dtMs: number): void
  stop(): void
}
