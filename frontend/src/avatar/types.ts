// The parts of TalkingHead and HeadAudio that this app uses.

export interface Animation {
  dt: number[]
  rescale?: number[]
  vs: Record<string, unknown[]>
}

export interface Head {
  audioCtx: AudioContext
  // One entry per blendshape of the loaded avatar.
  mtAvatar: Record<string, { newvalue: number | null; needsUpdate: boolean } | undefined>
  // Selects the idle or speaking variant of the library's own animations.
  stateName: 'idle' | 'speaking'
  animEmojis: Record<string, Animation>
  // Called once per animation frame, before the face is drawn.
  opt: { update: ((dt: number) => void) | null }
  showAvatar(avatar: {
    url: string
    body: 'M' | 'F'
    avatarMood: string
    baseline?: Record<string, number>
  }): Promise<void>
  playGesture(name: string, seconds?: number, mirror?: boolean, transitionMs?: number): void
  stopGesture(transitionMs?: number): void
  speakWithHands(delayMs?: number, probability?: number): void
  lookAtCamera(ms: number): void
  lookAhead(ms: number): void
  makeEyeContact(ms: number): void
  dispose(): void
}

// What behaviour.ts needs from an avatar. The 2D patient provides only this much.
export type BehaviourTarget = Pick<
  Head,
  | 'stateName'
  | 'animEmojis'
  | 'playGesture'
  | 'stopGesture'
  | 'speakWithHands'
  | 'lookAtCamera'
  | 'lookAhead'
  | 'makeEyeContact'
>

export interface LipSyncNode extends AudioWorkletNode {
  // The mouth shape being formed; -1 closes the mouth.
  visemeActive: number
  onvalue: ((shape: string, value: number) => void) | null
  loadModel(url: string): Promise<void>
  update(dtMs: number): void
  stop(): void
}
