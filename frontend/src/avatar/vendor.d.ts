// Neither avatar library ships types: only what this app uses is declared.

declare module '@met4citizen/talkinghead' {
  export const TalkingHead: new (
    node: HTMLElement,
    options: Record<string, unknown>,
  ) => import('./types').Head
}

declare module '@met4citizen/headaudio/modules/headaudio.mjs' {
  export const HeadAudio: new (context: AudioContext) => import('./types').LipSyncNode
}
