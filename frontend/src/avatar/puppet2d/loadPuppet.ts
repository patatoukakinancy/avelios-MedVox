// Loads a patient's drawings and animates them, with lip-sync.
import { attachLipSync, type LipSyncOptions } from '../lipSync'
import type { AvatarProfile } from '../profiles'
import type { PatientBody } from '../types'
import { createRenderer, SOURCE } from './draw'
import { createPuppet } from './puppet'

// Enough for a drawing, and half the work on a 60 Hz screen (with a little slack, so that
// every second screen frame is used).
const MIN_FRAME_MS = 1000 / 30 - 4

interface Options extends LipSyncOptions {
  container: HTMLElement
  profile: AvatarProfile
  // Called once per animation frame while the patient is on screen.
  onFrame: (body: PatientBody) => void
}

async function loadImage(url: string) {
  const image = new Image()
  image.src = url
  await image.decode()
  if (Math.abs(image.width / image.height - SOURCE.width / SOURCE.height) > 0.01) {
    throw new Error(`${url} does not have the shape of the base drawing`)
  }
  return image
}

// A drawing that is only an extra: without it the patient still works.
const loadOptional = (url: string) => loadImage(url).catch(() => null)

// The drawing's own wall colour, for the space beside it.
function wallColour(image: HTMLImageElement) {
  const canvas = document.createElement('canvas')
  canvas.width = 1
  canvas.height = 1
  const context = canvas.getContext('2d')
  if (!context) return ''
  context.drawImage(image, 6, image.height * 0.3, 8, 8, 0, 0, 1, 1)
  const [r, g, b] = context.getImageData(0, 0, 1, 1).data
  return `rgb(${r} ${g} ${b})`
}

// Resolves to a function that removes the patient, or to null if it was cancelled meanwhile.
export async function loadPuppet(options: Options): Promise<(() => void) | null> {
  const { container, profile, isCancelled } = options
  const [base, chest, jaw] = await Promise.all([
    loadImage(profile.drawings.base),
    loadOptional(profile.drawings.handChest),
    loadOptional(profile.drawings.handJaw),
  ])
  if (isCancelled()) return null

  const canvas = document.createElement('canvas')
  canvas.className = 'avatar-drawing'
  const draw = createRenderer(canvas, { base, chest, jaw }, profile.face)
  const puppet = createPuppet({ chest: chest !== null, jaw: jaw !== null }, profile)

  const lipSync = await attachLipSync(options, puppet.hear)
  if (!lipSync) return null

  container.style.background = wallColour(base)
  container.append(canvas)

  let previous = performance.now()
  let frame = 0
  function tick(now: number) {
    frame = requestAnimationFrame(tick)
    if (now - previous < MIN_FRAME_MS) return
    const dtMs = Math.min(100, Math.max(0, now - previous))
    previous = now
    lipSync?.update(dtMs)
    options.onFrame(puppet.body)
    draw(puppet.pose(performance.now(), dtMs))
  }
  draw(puppet.pose(previous, 16))
  frame = requestAnimationFrame(tick)

  return () => {
    cancelAnimationFrame(frame)
    lipSync.detach()
    container.replaceChildren()
  }
}
