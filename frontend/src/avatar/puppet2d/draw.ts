// Draws one frame of a 2D patient from a few drawings of the same pose.
// All coordinates are pixels of the source drawing, which is 896 x 1200. Where the face is
// in a particular drawing comes from faces.ts.
import type { Eyeball, Face } from './faces'

export const SOURCE = { width: 896, height: 1200 }

export interface Pose {
  // Mouth opening and how rounded it is, 0 to 1.
  mouthOpen: number
  mouthRound: number
  eyesClosed: number
  // Inner ends of the eyebrows raised (worry), and both eyebrows raised.
  browInner: number
  browRaise: number
  // Brows pulled down, most at the inner ends (anger).
  browLower: number
  // Brows drawn together: the creases between them.
  knit: number
  smile: number
  // The corners of the mouth turned down, and the lips pressed together.
  frown: number
  lipPress: number
  // Eyes opened wide, and the lower lids raised.
  eyeWide: number
  squint: number
  // Where the eyes look, -1 to 1: positive is to the right of the picture, and down.
  gazeX: number
  gazeY: number
  // Head movement in pixels: sideways, down, and a lean to the side.
  dx: number
  dy: number
  tilt: number
  // The shoulders in pixels, positive when raised, and a lean forward, 0 to 1.
  shoulders: number
  lean: number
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
  // One pixel wide: where the move changes fast, wider columns show as steps.
  for (let x = left; x < right; x += 1) warpColumn(target, source, x, 1, rows, moved(x + 0.5))
}

function lipHeight(line: Face['mouth']['lipLine'], x: number) {
  const next = line.findIndex(([px]) => px >= x)
  if (next <= 0) return line[next === 0 ? 0 : line.length - 1][1]
  const [x0, y0] = line[next - 1]
  const [x1, y1] = line[next]
  return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0)
}

function colourAt(image: HTMLImageElement, x: number, y: number, width = 6, height = 3) {
  const { context } = createCanvas(1, 1)
  context.drawImage(image, x, y, width, height, 0, 0, 1, 1)
  const [r, g, b] = context.getImageData(0, 0, 1, 1).data
  return `rgb(${r} ${g} ${b})`
}

// The outline of what shows between the lids.
function eyeOutline(c: Context, { upper, lower }: Eyeball) {
  c.beginPath()
  c.moveTo(...upper[0])
  for (const point of upper) c.lineTo(...point)
  for (const point of lower.toReversed()) c.lineTo(...point)
  c.closePath()
}

// The iris as the drawing shows it, with the lids cutting off its top and bottom.
function cutIris(image: HTMLImageElement, ball: Eyeball) {
  const { canvas, context } = createCanvas(SOURCE.width, SOURCE.height)
  eyeOutline(context, ball)
  context.clip()
  context.beginPath()
  context.arc(ball.iris.x, ball.iris.y, ball.iris.r, 0, Math.PI * 2)
  context.clip()
  context.drawImage(image, 0, 0, SOURCE.width, SOURCE.height)
  return canvas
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
  const { view, mouth, smile: smileShape, eyes, brows, furrow, head, hands, colours } = shape
  output.width = SOURCE.width
  output.height = view.height
  const out = output.getContext('2d')
  if (!out) throw new Error('This browser cannot draw the patient')

  const face = createCanvas(SOURCE.width, SOURCE.height)
  const copy = createCanvas(SOURCE.width, SOURCE.height)
  const lidColour = colourAt(drawings.base, eyes.lidSkin.x, eyes.lidSkin.y)
  const balls = eyes.balls.map((ball) => ({
    ball,
    iris: cutIris(drawings.base, ball),
    white: colourAt(drawings.base, ball.white.x, ball.white.y, 2, 2),
    rim: colourAt(drawings.base, ball.rim.x, ball.rim.y, 2, 2),
  }))

  function snapshot(left: number, top: number, right: number, bottom: number) {
    const width = right - left
    const height = bottom - top
    copy.context.drawImage(face.canvas, left, top, width, height, left, top, width, height)
  }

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

  // Pressed lips: both get thinner, and the line between them darker.
  function drawPress({ lipPress, mouthOpen }: Pose) {
    // Lips cannot be pressed while they are apart to speak.
    const press = clamp(lipPress) * (1 - clamp(mouthOpen * 3))
    if (press < 0.05) return
    const left = Math.floor(mouth.middle - mouth.halfWidth)
    const right = Math.ceil(mouth.middle + mouth.halfWidth)
    const above = mouth.lips.top - 7
    const below = mouth.lips.bottom + 7
    snapshot(left, above, right, below)
    for (let x = left; x < right; x += 2) {
      const across = (x + 1 - mouth.middle) / mouth.halfWidth
      const amount = 0.5 * press * Math.max(0, 1 - across * across) ** 0.5
      const lip = lipHeight(mouth.lipLine, x + 1)
      // Toward the corners the lips are thin: their edges close in on the line between them.
      const full = Math.max(0, 1 - across * across)
      const top = lip - (lip - mouth.lips.top) * full
      const bottom = lip + (mouth.lips.bottom - lip) * full
      warpColumn(
        face.context, copy.canvas, x, 2,
        [above, top, lip, bottom, below],
        [above, top + (lip - top) * amount, lip, bottom - (bottom - lip) * amount, below],
      )
    }
    const c = face.context
    c.save()
    c.globalAlpha = 0.7 * press
    c.strokeStyle = colours.lipEdge
    c.lineWidth = 2.4
    c.lineCap = 'round'
    c.lineJoin = 'round'
    c.beginPath()
    c.moveTo(...mouth.lipLine[0])
    for (const point of mouth.lipLine) c.lineTo(...point)
    c.stroke()
    c.restore()
  }

  // The corners of the mouth go up in a smile and down in a frown.
  function drawMouthCorners({ smile, frown }: Pose) {
    if (smile < 0.05 && frown < 0.05) return
    const corner = (x: number, at: number) => Math.exp(-(((x - at) / 11) ** 2))
    const [above, level, below] = smileShape.rows
    const [first, second] = smileShape.corners
    const centre = (first + second) / 2
    const half = (second - first) / 2
    warpFace(smileShape.left, smileShape.right, smileShape.rows, (x) => {
      const lifted = 4 * smile * (corner(x, first) + corner(x, second))
      // A frown bends the whole mouth: the ends go down and the middle up a little.
      const across = Math.abs(x - centre) / half
      const bend = across < 1 ? across * across : Math.exp(-((((across - 1) * half) / 12) ** 2))
      const turned = frown * (10 * bend - 2.6 * Math.max(0, 1 - across * across))
      return [above, level - lifted + turned, below]
    })
  }

  // The irises move between the lids, which stay where they are.
  function drawGaze({ gazeX, gazeY }: Pose) {
    const [rangeX, rangeY] = eyes.gazeRange
    const x = Math.max(-1, Math.min(1, gazeX)) * rangeX
    const y = Math.max(-1, Math.min(1, gazeY)) * rangeY
    if (Math.abs(x) + Math.abs(y) < 0.25) return
    const c = face.context
    const circle = (cx: number, cy: number, r: number, colour: string) => {
      c.fillStyle = colour
      c.beginPath()
      c.arc(cx, cy, r, 0, Math.PI * 2)
      c.fill()
    }
    for (const { ball, iris, white, rim } of balls) {
      c.save()
      eyeOutline(c, ball)
      c.clip()
      circle(ball.iris.x, ball.iris.y, ball.iris.r + 1.8, white)
      // Under the drawn part: the top and bottom of the iris that the lids were hiding.
      circle(ball.iris.x + x, ball.iris.y + y, ball.iris.r - 0.2, rim)
      c.drawImage(iris, x, y)
      c.restore()
    }
  }

  // Wide eyes: the upper lid goes up. A squint: the skin under the eye comes up over it.
  function drawLids({ eyeWide, squint }: Pose) {
    if (eyeWide < 0.05 && squint < 0.05) return
    const c = face.context
    for (const { ball } of balls) {
      const left = Math.floor(ball.upper[0][0])
      const right = Math.ceil(ball.upper[ball.upper.length - 1][0])
      const top = Math.min(...ball.upper.map(([, y]) => y))
      const bottom = Math.max(...ball.lower.map(([, y]) => y))
      // Most in the middle of the eye, nothing at its corners.
      const profile = (x: number) => Math.sin(Math.PI * clamp((x - left) / (right - left))) ** 0.7
      const areaTop = top - 6
      const areaBottom = bottom + 9
      snapshot(left, areaTop, right, areaBottom)
      const wide = 0.18 * (bottom - top) * clamp(eyeWide)
      const raised = 0.3 * (bottom - top) * clamp(squint)
      for (let x = left; x < right; x += 1) {
        const middle = x + 0.5
        if (wide > 0.2) {
          const lid = lipHeight(ball.upper, middle) - 1.5
          warpColumn(c, copy.canvas, x, 1, [areaTop, lid, ball.iris.y], [areaTop, lid - wide * profile(middle), ball.iris.y])
        }
        if (raised > 0.2) {
          const lid = lipHeight(ball.lower, middle) - 0.3
          warpColumn(c, copy.canvas, x, 1, [lid, areaBottom], [lid - raised * profile(middle), areaBottom])
        }
      }
      if (raised <= 0.2) continue
      // The edge of the raised lid.
      c.save()
      c.globalAlpha = 0.55 * clamp(squint * 1.5)
      c.strokeStyle = colours.lashes
      c.lineWidth = 1.2
      c.lineCap = 'round'
      c.beginPath()
      for (let x = left + 2; x <= right - 2; x += 2) {
        const y = lipHeight(ball.lower, x) - 0.3 - raised * profile(x)
        if (x === left + 2) c.moveTo(x, y)
        else c.lineTo(x, y)
      }
      c.stroke()
      c.restore()
    }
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

  function drawBrows({ browInner, browRaise, browLower }: Pose) {
    if (browInner < 0.05 && browRaise < 0.05 && browLower < 0.05) return
    const [leftOuter, leftInner, leftEnd] = brows.leftBrow
    const [rightInner, rightEnd, rightOuter] = brows.rightBrow
    // Most at the inner ends, nothing between the two brows' outer ends.
    const innerAt = (x: number) =>
      x < brows.middle
        ? ramp(x, leftOuter, leftInner) * (1 - 0.6 * ramp(x, leftEnd, brows.middle))
        : (1 - ramp(x, rightEnd, rightOuter)) * (0.4 + 0.6 * ramp(x, brows.middle, rightInner))
    // How far up the brows go at x; negative is down.
    const lift = (x: number) => {
      const inner = innerAt(x)
      // Inner ends up and outer ends a little down: the slant of sadness and worry.
      const raised = browInner * (9.5 * inner - 3 * (1 - inner) ** 2) + 4.5 * browRaise
      const lowered = browLower * (6 * inner ** 1.5 + 1)
      return plateau(x, ...brows.across) * (raised - lowered)
    }
    const [areaTop, browTop, browBottom, areaBottom] = brows.rows
    const low = brows.lowerRows
    const left = brows.across[0]
    const right = brows.across[3]
    snapshot(left, areaTop, right, Math.max(areaBottom, low[3]))
    for (let x = left; x < right; x += 1) {
      const up = lift(x + 0.5)
      if (up >= 0) {
        const moved = [areaTop, browTop - up, browBottom - up, areaBottom]
        warpColumn(face.context, copy.canvas, x, 1, brows.rows, moved)
      } else {
        warpColumn(face.context, copy.canvas, x, 1, low, [low[0], low[1] - up, low[2] - up, low[3]])
      }
    }
  }

  // Two short creases between brows that are drawn together or pulled down.
  function drawFurrow({ browLower, knit }: Pose) {
    const drawn = Math.max(browLower, knit)
    if (drawn < 0.15) return
    const c = face.context
    c.save()
    c.globalAlpha = 0.8 * clamp((drawn - 0.15) / 0.7)
    c.strokeStyle = furrow.colour
    c.lineWidth = 2
    c.lineCap = 'round'
    for (const side of [-1, 1]) {
      const x = brows.middle + side * furrow.offset
      c.beginPath()
      c.moveTo(x, furrow.top)
      c.quadraticCurveTo(x - side * 3.5, (furrow.top + furrow.bottom) / 2, x - side * 1.5, furrow.bottom)
      c.stroke()
    }
    c.restore()
  }

  // Lines across the forehead, as the inner ends of the brows pull upwards.
  function drawForehead({ browInner, browLower }: Pose) {
    // Brows that are pulled down smooth the forehead.
    const strength = clamp((browInner - browLower * 0.4 - 0.25) / 0.6)
    if (strength <= 0) return
    const c = face.context
    c.save()
    c.strokeStyle = furrow.colour
    c.lineCap = 'round'
    for (const [i, { y, half }] of furrow.forehead.entries()) {
      c.globalAlpha = (i === 0 ? 0.55 : 0.4) * strength
      c.lineWidth = 1.8
      c.beginPath()
      c.moveTo(brows.middle - half, y + 2.5)
      c.quadraticCurveTo(brows.middle - half * 0.45, y - 3, brows.middle, y)
      c.quadraticCurveTo(brows.middle + half * 0.45, y - 3, brows.middle + half, y + 2.5)
      c.stroke()
    }
    c.restore()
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

  // Moves the head over the still body, fading out through the neck, and the shoulders under
  // it. Leaning forward makes the whole patient a little larger, from the bottom of the picture.
  function present({ dx, dy, tilt, shoulders, lean }: Pose) {
    const c = out as Context
    const bottom = view.top + view.height
    const scale = 1 + 0.03 * clamp(lean)
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.clearRect(0, 0, output.width, output.height)
    c.setTransform(scale, 0, 0, scale, (output.width * (1 - scale)) / 2, output.height * (1 - scale))
    c.drawImage(face.canvas, 0, view.top, SOURCE.width, view.height, 0, 0, SOURCE.width, view.height)
    const headMoves = Math.abs(dx) + Math.abs(dy) + Math.abs(tilt) >= 0.2
    const shouldersMove = Math.abs(shoulders) >= 0.2
    if (headMoves || shouldersMove) {
      const end = shouldersMove ? bottom : head.still + 3
      for (let y = view.top; y < end; y += 3) {
        const below = ramp(y, head.moving, head.still)
        const weight = 1 - below
        const shiftX = (dx + (tilt * (head.tiltPivot - y)) / 250) * weight
        // The shoulders: most at their own height, nothing at the bottom of the picture.
        const shoulderWeight = below * (1 - ramp(y, head.shoulders, bottom))
        const sourceY = y - dy * weight + shoulders * shoulderWeight
        c.drawImage(face.canvas, 0, sourceY, SOURCE.width, 3, shiftX, y - view.top, SOURCE.width, 3.6)
      }
    }
    c.setTransform(1, 0, 0, 1, 0, 0)
  }

  return (pose: Pose) => {
    face.context.drawImage(drawings.base, 0, 0, SOURCE.width, SOURCE.height)
    drawHand(pose)
    drawPress(pose)
    drawMouth(pose)
    drawMouthCorners(pose)
    drawGaze(pose)
    drawLids(pose)
    drawEyes(pose)
    drawBrows(pose)
    drawFurrow(pose)
    drawForehead(pose)
    present(pose)
    fadeSides(out as Context)
  }
}
