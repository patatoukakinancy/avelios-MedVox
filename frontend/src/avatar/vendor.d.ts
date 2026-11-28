// HeadAudio ships no types: only what this app uses is declared.

declare module '@met4citizen/headaudio/modules/headaudio.mjs' {
  export const HeadAudio: new (context: AudioContext) => import('./types').LipSyncNode
}
