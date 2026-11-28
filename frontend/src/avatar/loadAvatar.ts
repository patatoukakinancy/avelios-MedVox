// Loads the 3D patient and its lip-sync. The libraries are imported on demand, so they are
// not downloaded until a voice consultation starts.
//
// TalkingHead only draws. It never plays the patient's voice: that stays in audioPlayer.ts,
// and the lip-sync node merely listens to it. TalkingHead keeps an audio context of its own,
// because its stop() and dispose() suspend that context.
import modelUrl from '@met4citizen/headaudio/dist/model-en-mixed.bin?url'
import workletUrl from '@met4citizen/headaudio/dist/headworklet.min.mjs?url'
import type { AvatarProfile } from './profiles'
import type { Head, LipSyncNode } from './types'

// The sound is held back this long, so that the mouth is not late.
const LIP_SYNC_DELAY_SECONDS = 0.1
// The mouth closes this long after playback stops (longer than the delay above).
const MOUTH_CLOSE_AFTER_MS = 200

export interface AudioTap {
  context: AudioContext
  node: AudioNode
}

interface Options {
  container: HTMLElement
  profile: AvatarProfile
  tapOutput: () => AudioTap
  setOutputDelay: (seconds: number) => void
  isPatientSpeaking: () => boolean
  // Called once per animation frame while the avatar is on screen.
  onFrame: (head: Head) => void
  // True once the component no longer wants this avatar.
  isCancelled: () => boolean
}

// Resolves to a function that removes the avatar, or to null if it was cancelled meanwhile.
export async function loadAvatar(options: Options): Promise<(() => void) | null> {
  const { container, profile, isCancelled } = options
  const [{ TalkingHead }, { HeadAudio }] = await Promise.all([
    import('@met4citizen/talkinghead'),
    import('@met4citizen/headaudio/modules/headaudio.mjs'),
  ])
  if (isCancelled()) return null

  // Throws if the browser cannot draw 3D.
  const head = new TalkingHead(container, {
    // No text-to-speech and no text-based lip-sync.
    lipsyncModules: [],
    cameraView: profile.view,
    // Moves the picture up: less empty wall above the head, more room for the hands.
    cameraY: 0.25,
    cameraRotateEnable: false,
    modelPixelRatio: 1,
    modelFPS: 30,
    avatarIdleEyeContact: profile.idleEyeContact,
    avatarSpeakingEyeContact: profile.speakingEyeContact,
    avatarIdleHeadMove: profile.headMove,
    avatarSpeakingHeadMove: profile.headMove,
  })

  let tap: AudioTap | null = null
  let lipSync: LipSyncNode | null = null

  function remove() {
    head.opt.update = null
    options.setOutputDelay(0)
    if (lipSync) {
      lipSync.onvalue = null
      lipSync.stop()
      // The player's context may already be closed, which also removes the connection.
      try {
        tap?.node.disconnect(lipSync)
      } catch {
        // Not connected any more.
      }
      lipSync = null
    }
    const ownContext = head.audioCtx
    try {
      head.dispose()
    } catch (error) {
      console.warn('[avatar] could not dispose', error)
    }
    if (ownContext.state !== 'closed') void ownContext.close()
    container.replaceChildren()
  }

  try {
    await head.showAvatar({
      url: profile.url,
      body: profile.body,
      avatarMood: 'neutral',
      baseline: profile.baseline,
    })
    if (isCancelled()) {
      remove()
      return null
    }

    tap = options.tapOutput()
    await tap.context.audioWorklet.addModule(workletUrl)
    if (isCancelled()) {
      remove()
      return null
    }
    const node = new HeadAudio(tap.context)
    lipSync = node
    await node.loadModel(modelUrl)
    if (isCancelled()) {
      remove()
      return null
    }
    tap.node.connect(node)
    options.setOutputDelay(LIP_SYNC_DELAY_SECONDS)

    node.onvalue = (shape, value) => {
      // Some avatars have no shape for silence.
      const target = head.mtAvatar[shape]
      if (target) Object.assign(target, { newvalue: value, needsUpdate: true })
    }

    let lastSpeakingAt = 0
    head.opt.update = (dtMs) => {
      const now = performance.now()
      if (options.isPatientSpeaking()) lastSpeakingAt = now
      else if (now - lastSpeakingAt > MOUTH_CLOSE_AFTER_MS) node.visemeActive = -1
      node.update(dtMs)
      options.onFrame(head)
    }
    return remove
  } catch (error) {
    remove()
    throw error
  }
}
