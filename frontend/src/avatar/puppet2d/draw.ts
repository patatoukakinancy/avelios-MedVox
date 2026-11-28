// Draws one frame of a 2D patient from a few drawings of the same pose.
// All coordinates are pixels of the source drawing, which is 896 x 1200. Where the face is
// in a particular drawing comes from faces.ts.
import type { Face } from './faces'

export const SOURCE = { width: 896, height: 1200 }

export interface Pose {
  // Mouth opening and how rounded it is, 0 to 1.
  mouthOpen: number
  mouthRound: number
  eyesClosed: number
  // Inner ends of the eyebrows raised (worry), and both eyebrows raised.
  browInner: number
  browRaise: number
  smile: number
  // Head movement in pixels: sideways, down, and a lean to the side.
  dx: number
  dy: number
  tilt: number
  hand: { name: 'chest' | 'jaw'; alpha: number } | null
}

export interface Drawings {
  base: HTMLImageElement
  chest: HTMLImageElement | null
  jaw: HTMLImageElement | null
}

type Context = CanvasRenderingContext2D

function createCanvas(width: number, height: number) {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) throw new Error('This browser cannot draw the patient')
  return { canvas, context }
}

const clamp = (value: number) => Math.max(0, Math.min(1, value))
const smooth = (value: number) => value * value * (3 - 2 * value)
// 0 before "from", 1 after "to".
const ramp = (x: number, from: number, to: number) => smooth(clamp((x - from) / (to - from)))
// 1 between the inner pair, falling to 0 at the outer pair.
const plateau = (x: number, a: number, b: number, c: number, d: number) => ramp(x, a, b) * (1 - ramp(x, c, d))

// Redraws a strip of columns, moving the rows between the given heights. "from" and "to" are
// matching lists of heights: the band from[i]..from[i+1] is stretched to to[i]..to[i+1].
function warpColumn(target: Context, source: CanvasImageSource, x: number, w: number, from: number[], to: number[]) {
  for (let i = 0; i < from.length - 1; i++) {
    const height = to[i + 1] - to[i]
    if (height <= 0) continue
    target.drawImage(source, x, from[i], w, from[i + 1] - from[i], x, to[i], w, height)
  }
}

function warp(
  target: Context,
  source: CanvasImageSource,
  left: number,
  right: number,
  rows: number[],
  moved: (x: number) => number[],
) {
  for (let x = left; x < right; x += 2) warpColumn(target, source, x, 2, rows, moved(x + 1))
}

function lipHeight(line: Face['mouth']['lipLine'], x: number) {
  const next = line.findIndex(([px]) => px >= x)
  if (next <= 0) return line[next === 0 ? 0 : line.length - 1][1]
  const [x0, y0] = line[next - 1]
  const [x1, y1] = line[next]
  return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0)
}

function colourAt(image: HTMLImageElement, x: number, y: number) {
  const { context } = createCanvas(1, 1)
  context.drawImage(image, x, y, 6, 3, 0, 0, 1, 1)
  const [r, g, b] = context.getImageData(0, 0, 1, 1).data
  return `rgb(${r} ${g} ${b})`
}

// How wide the soft join between a hand drawing and the base is.
const HAND_JOIN = 24

// Only the part of a hand drawing with the arm is taken, so that the face cannot change.
// Its edges inside the picture fade in: two drawings never match exactly, and a straight cut
// would show.
function cutHand(image: HTMLImageElement, [x, y, width, height]: [number, number, number, number]) {
  const { canvas, context } = createCanvas(SOURCE.width, SOURCE.height)
  context.beginPath()
  context.rect(x, y, width, height)
  context.clip()
  context.drawImage(image, 0, 0, SOURCE.width, SOURCE.height)
  context.globalCompositeOperation = 'destination-out'
  const fade = (from: [number, number], to: [number, number], area: [number, number, number, number]) => {
    const gradient = context.createLinearGradient(...from, ...to)
    gradient.addColorStop(0, '#000')
    gradient.addColorStop(1, 'transparent')
    context.fillStyle = gradient
    context.fillRect(...area)
  }
  const right = x + width
  const bottom = y + height
  if (y > 0) fade([0, y], [0, y + HAND_JOIN], [x, y, width, HAND_JOIN])
  if (bottom < SOURCE.height) fade([0, bottom], [0, bottom - HAND_JOIN], [x, bottom - HAND_JOIN, width, HAND_JOIN])
  if (x > 0) fade([x, 0], [x + HAND_JOIN, 0], [x, y, HAND_JOIN, height])
  if (right < SOURCE.width) fade([right, 0], [right - HAND_JOIN, 0], [right - HAND_JOIN, y, HAND_JOIN, height])
  return canvas
}

export function createRenderer(output: HTMLCanvasElement, drawings: Drawings, shape: Face) {
  const { view, mouth, smile: smileShape, eyes, brows, head, hands, colours } = shape
  output.width = SOURCE.width
  output.height = view.height
  const out = output.getContext('2d')
  if (!out) throw new Error('This browser cannot draw the patient')

  const face = createCanvas(SOURCE.width, SOURCE.height)
  const copy = createCanvas(SOURCE.width, SOURCE.height)
  const lidColour = colourAt(drawings.base, eyes.lidSkin.x, eyes.lidSkin.y)

  // A warp must not read from the canvas it writes to. Only the part it reads is copied:
  // copying the whole drawing every time is slow.
  function warpFace(left: number, right: number, rows: number[], moved: (x: number) => number[]) {
    const top = rows[0]
    const height = rows[rows.length - 1] - top
    copy.context.drawImage(face.canvas, left, top, right - left, height, left, top, right - left, height)
    warp(face.context, copy.canvas, left, right, rows, moved)
  }

  // Made once: cutting and softening on every frame would be wasted work.
  const handParts = {
    chest: drawings.chest && cutHand(drawings.chest, hands.chest),
    jaw: drawings.jaw && cutHand(drawings.jaw, hands.jaw),
  }

  function drawHand(pose: Pose) {
    const part = pose.hand ? handParts[pose.hand.name] : null
    if (!pose.hand || !part) return
    const c = face.context
    c.save()
    c.globalAlpha = pose.hand.alpha
    c.drawImage(part, 0, 0)
    c.restore()
  }

  // The patient's own lips part: the upper lip stays, the lower lip, beard and chin drop, and
  // the inside of the mouth is drawn in the gap.
  function drawMouth({ mouthOpen, mouthRound }: Pose) {
    if (mouthOpen < 0.04) return
    const depth = mouth.maxOpening * clamp(mouthOpen)
    const lipAt = (x: number) => lipHeight(mouth.lipLine, x)
    // The corners draw in as the mouth opens: a wide shallow opening reads as a grin.
    const halfWidth = mouth.halfWidth * (1 - 0.2 * clamp(mouthOpen) - 0.3 * mouthRound)
    const left = Math.floor(mouth.middle - halfWidth)
    const right = Math.ceil(mouth.middle + halfWidth)
    // How far the lips are apart at x: nothing at the corners, most in the middle.
    const gap = (x: number) => {
      const across = (x - mouth.middle) / halfWidth
      return Math.abs(across) < 1 ? depth * (1 - across * across) ** 0.55 : 0
    }
    // The opening goes partly up (upper lip) and mostly down (jaw).
    const upper = (x: number) => lipAt(x) - mouth.upperLipLift * gap(x)
    const lower = (x: number) => lipAt(x) + (1 - mouth.upperLipLift) * gap(x)

    // The jaw drops a little wider than the opening, so that the chin moves without a step.
    const drop = (x: number) => {
      const across = (x - mouth.middle) / (mouth.halfWidth + 22)
      const jaw = Math.abs(across) < 1 ? depth * 0.55 * (1 - across * across) ** 1.5 : 0
      return Math.max((1 - mouth.upperLipLift) * gap(x), jaw * (1 - mouth.upperLipLift))
    }
    const top = mouth.upperLipTop
    const jawLeft = mouth.middle - mouth.halfWidth - 22
    const jawRight = mouth.middle + mouth.halfWidth + 22
    const c = face.context
    copy.context.drawImage(
      face.canvas, jawLeft, top, jawRight - jawLeft, mouth.chinBottom - top,
      jawLeft, top, jawRight - jawLeft, mouth.chinBottom - top,
    )
    for (let x = jawLeft; x < jawRight; x += 1) {
      const middle = x + 0.5
      const lip = lipAt(middle)
      const moved = drop(middle)
      // The lips start exactly where the opening ends, so that no old line is left.
      warpColumn(c, copy.canvas, x, 1, [top, lip], [top, upper(middle)])
      warpColumn(
        c, copy.canvas, x, 1,
        [lip, mouth.lipBottom, mouth.rigidBottom, mouth.chinBottom],
        [lower(middle), mouth.lipBottom + moved, mouth.rigidBottom + moved, mouth.chinBottom],
      )
    }

    const outline = () => {
      c.beginPath()
      c.moveTo(left, lipAt(left))
      for (let x = left; x <= right; x += 1) c.lineTo(x, upper(x) - 0.4)
      for (let x = right; x >= left; x -= 1) c.lineTo(x, lower(x) + 0.6)
      c.closePath()
    }

    c.save()
    outline()
    c.fillStyle = colours.mouthInside
    c.fill()
    c.clip()
    // Tongue, low in the mouth.
    if (depth > 6) {
      c.fillStyle = colours.tongue
      c.beginPath()
      c.ellipse(mouth.middle, lower(mouth.middle) + depth * 0.1, halfWidth * 0.66, depth * 0.44, 0, 0, Math.PI * 2)
      c.fill()
    }
    // Upper teeth, just under the upper lip.
    const teeth = Math.min(4.2, depth * 0.42)
    c.fillStyle = colours.teeth
    c.beginPath()
    const teethHalf = halfWidth * 0.7
    const start = mouth.middle - teethHalf
    c.moveTo(start, upper(start) - 1)
    for (let x = start; x <= mouth.middle + teethHalf; x += 1) c.lineTo(x, upper(x) - 1)
    c.quadraticCurveTo(mouth.middle, upper(mouth.middle) + teeth * 2, start, upper(start) - 1)
    c.fill()
    c.restore()

    c.save()
    outline()
    c.strokeStyle = colours.lipEdge
    c.lineWidth = 1.5
    c.lineJoin = 'round'
    c.stroke()
    c.restore()
  }

  function drawSmile({ smile }: Pose) {
    if (smile < 0.05) return
    const corner = (x: number, at: number) => Math.exp(-(((x - at) / 11) ** 2))
    const [above, level, below] = smileShape.rows
    const [first, second] = smileShape.corners
    warpFace(smileShape.left, smileShape.right, smileShape.rows, (x) => [
      above,
      level - 4 * smile * (corner(x, first) + corner(x, second)),
      below,
    ])
  }

  // An eyelid in the skin's colour comes down over each eye, with the lashes at its edge.
  function drawEyes({ eyesClosed }: Pose) {
    if (eyesClosed < 0.05) return
    const c = face.context
    const edge = eyes.lidOpen + (eyes.lidClosed - eyes.lidOpen) * clamp(eyesClosed)
    const corner = eyes.cornerY
    for (const { left, right } of eyes.openings) {
      const middle = (left + right) / 2
      c.save()
      c.fillStyle = lidColour
      c.beginPath()
      c.moveTo(left, corner)
      c.quadraticCurveTo(middle, eyes.lidTop, right, corner - 1)
      c.quadraticCurveTo(middle, edge, left, corner)
      c.fill()
      c.strokeStyle = colours.lashes
      c.lineWidth = 2.6
      c.lineCap = 'round'
      c.beginPath()
      c.moveTo(left + 1, corner)
      c.quadraticCurveTo(middle, edge, right - 1, corner - 1)
      c.stroke()
      c.restore()
    }
  }

  function drawBrows({ browInner, browRaise }: Pose) {
    if (browInner < 0.05 && browRaise < 0.05) return
    const [leftOuter, leftInner, leftEnd] = brows.leftBrow
    const [rightInner, rightEnd, rightOuter] = brows.rightBrow
    const lift = (x: number) => {
      const across = plateau(x, ...brows.across)
      // Most at the inner ends, nothing between the two brows' outer ends.
      const inner =
        x < brows.middle
          ? ramp(x, leftOuter, leftInner) * (1 - 0.6 * ramp(x, leftEnd, brows.middle))
          : (1 - ramp(x, rightEnd, rightOuter)) * (0.4 + 0.6 * ramp(x, brows.middle, rightInner))
      return across * (6.5 * browInner * inner + 4.5 * browRaise)
    }
    const [areaTop, browTop, browBottom, areaBottom] = brows.rows
    warpFace(brows.across[0], brows.across[3], brows.rows, (x) => {
      const up = lift(x)
      return [areaTop, browTop - up, browBottom - up, areaBottom]
    })
  }

  // The drawing's sides fade out, so that no edge shows against the wall behind it.
  function fadeSides(c: Context) {
    const width = 48
    c.save()
    c.globalCompositeOperation = 'destination-out'
    for (const [from, to] of [[0, width], [SOURCE.width, SOURCE.width - width]]) {
      const gradient = c.createLinearGradient(from, 0, to, 0)
      gradient.addColorStop(0, '#000')
      gradient.addColorStop(1, 'transparent')
      c.fillStyle = gradient
      c.fillRect(Math.min(from, to), 0, width, output.height)
    }
    c.restore()
  }

  // Moves the head over the still body, fading out through the neck.
  function present({ dx, dy, tilt }: Pose) {
    const c = out as Context
    c.clearRect(0, 0, output.width, output.height)
    c.drawImage(face.canvas, 0, view.top, SOURCE.width, view.height, 0, 0, SOURCE.width, view.height)
    if (Math.abs(dx) + Math.abs(dy) + Math.abs(tilt) < 0.2) return
    for (let y = view.top; y < head.still + 3; y += 3) {
      const weight = 1 - ramp(y, head.moving, head.still)
      const shiftX = (dx + (tilt * (head.tiltPivot - y)) / 250) * weight
      const sourceY = y - dy * weight
      c.drawImage(face.canvas, 0, sourceY, SOURCE.width, 3, shiftX, y - view.top, SOURCE.width, 3.6)
    }
  }

  return (pose: Pose) => {
    face.context.drawImage(drawings.base, 0, 0, SOURCE.width, SOURCE.height)
    drawHand(pose)
    drawMouth(pose)
    drawSmile(pose)
    drawEyes(pose)
    drawBrows(pose)
    present(pose)
    fadeSides(out as Context)
  }
}
