// Listens to the patient's voice and reports mouth shapes, for either kind of avatar.
// It only listens: the sound is still played by audioPlayer.ts.
import modelUrl from '@met4citizen/headaudio/dist/model-en-mixed.bin?url'
import workletUrl from '@met4citizen/headaudio/dist/headworklet.min.mjs?url'

// The sound is held back this long, so that the mouth is not late.
const LIP_SYNC_DELAY_SECONDS = 0.1
// The mouth closes this long after playback stops (longer than the delay above).
const MOUTH_CLOSE_AFTER_MS = 200

export interface AudioTap {
  context: AudioContext
  node: AudioNode
}

export interface LipSyncOptions {
  tapOutput: () => AudioTap
  setOutputDelay: (seconds: number) => void
  isPatientSpeaking: () => boolean
  // True once the component no longer wants this avatar.
  isCancelled: () => boolean
}

export interface LipSync {
  // Call once per animation frame.
  update(dtMs: number): void
  detach(): void
}

// onShape receives Oculus viseme names ("viseme_aa", ...) with a strength from 0 to 1.
// Resolves to null if cancelled meanwhile.
export async function attachLipSync(
  options: LipSyncOptions,
  onShape: (shape: string, value: number) => void,
): Promise<LipSync | null> {
  const { HeadAudio } = await import('@met4citizen/headaudio/modules/headaudio.mjs')
  if (options.isCancelled()) return null
  const tap = options.tapOutput()
  await tap.context.audioWorklet.addModule(workletUrl)
  if (options.isCancelled()) return null
  const node = new HeadAudio(tap.context)
  await node.loadModel(modelUrl)
  if (options.isCancelled()) return null

  tap.node.connect(node)
  options.setOutputDelay(LIP_SYNC_DELAY_SECONDS)
  node.onvalue = onShape
  let lastSpeakingAt = 0

  return {
    update(dtMs) {
      const now = performance.now()
      if (options.isPatientSpeaking()) lastSpeakingAt = now
      else if (now - lastSpeakingAt > MOUTH_CLOSE_AFTER_MS) node.visemeActive = -1
      node.update(dtMs)
    },
    detach() {
      options.setOutputDelay(0)
      node.onvalue = null
      node.stop()
      // The player's context may already be closed, which also removes the connection.
      try {
        tap.node.disconnect(node)
      } catch {
        // Not connected any more.
      }
    },
  }
}
