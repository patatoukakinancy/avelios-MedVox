// Loads the patient's avatar, 3D or 2D, with its lip-sync.
//
// For 3D, TalkingHead only draws. It never plays the patient's voice. It keeps an audio
// context of its own, because its stop() and dispose() suspend that context. The library is
// imported on demand, so it is not downloaded until a 3D consultation starts.
import { attachLipSync, type LipSync, type LipSyncOptions } from './lipSync'
import type { Avatar3D, AvatarProfile } from './profiles'
import type { BehaviourTarget, Head } from './types'

interface Options extends LipSyncOptions {
  container: HTMLElement
  profile: AvatarProfile
  // Called once per animation frame while the avatar is on screen.
  onFrame: (target: BehaviourTarget) => void
}

// Resolves to a function that removes the avatar, or to null if it was cancelled meanwhile.
export async function loadAvatar(options: Options): Promise<(() => void) | null> {
  const { profile } = options
  if (profile.kind === '2d') {
    const { loadPuppet } = await import('./puppet2d/loadPuppet')
    return loadPuppet(options, profile)
  }
  return load3D(options, profile)
}

async function load3D(options: Options, profile: Avatar3D): Promise<(() => void) | null> {
  const { container, isCancelled } = options
  const { TalkingHead } = await import('@met4citizen/talkinghead')
  if (isCancelled()) return null

  // Throws if the browser cannot draw 3D.
  const head: Head = new TalkingHead(container, {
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

  let lipSync: LipSync | null = null

  function remove() {
    head.opt.update = null
    lipSync?.detach()
    lipSync = null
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
    if (!isCancelled()) {
      lipSync = await attachLipSync(options, (shape, value) => {
        // Some avatars have no shape for silence.
        const target = head.mtAvatar[shape]
        if (target) Object.assign(target, { newvalue: value, needsUpdate: true })
      })
    }
    if (isCancelled()) {
      remove()
      return null
    }
    head.opt.update = (dtMs) => {
      lipSync?.update(dtMs)
      options.onFrame(head)
    }
    return remove
  } catch (error) {
    remove()
    throw error
  }
}
