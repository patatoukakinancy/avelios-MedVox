// One picture of a video recording: the student fills it, and the patient is small in its lower
// left corner. With the camera off there is no large picture, so there is no small one either.

export const FRAME = { width: 1280, height: 720 }

// The same rule as .self-view in the call: 4:3, at most 24% of the width and 30% of the
// height of the large picture, 2.5% from its edges.
const INSET_HEIGHT = Math.round(Math.min((FRAME.width * 0.24 * 3) / 4, FRAME.height * 0.3))
const INSET = {
  width: Math.round((INSET_HEIGHT * 4) / 3),
  height: INSET_HEIGHT,
  margin: Math.round(FRAME.width * 0.025),
}

const WALL = '#cfdfdd'

function drawLabel(context: CanvasRenderingContext2D, text: string, x: number, y: number, size: number, colour: string) {
  context.fillStyle = colour
  context.font = `600 ${size}px system-ui, sans-serif`
  context.textAlign = 'center'
  context.textBaseline = 'middle'
  context.fillText(text, x, y)
}

// source is the element that holds the call's large picture. It is read on every frame,
// because the camera can be switched off and on during a recording.
export function drawCallFrame(context: CanvasRenderingContext2D, source: HTMLElement | null) {
  context.fillStyle = '#10191b'
  context.fillRect(0, 0, FRAME.width, FRAME.height)

  const video = source?.querySelector<HTMLVideoElement>('.self-view video')
  if (!video || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth) {
    drawLabel(context, 'Camera off', FRAME.width / 2, FRAME.height / 2, 40, '#c9d7d9')
    return
  }

  // The student fills the frame, as others see them: not mirrored.
  const cover = Math.max(FRAME.width / video.videoWidth, FRAME.height / video.videoHeight)
  const width = video.videoWidth * cover
  const height = video.videoHeight * cover
  context.drawImage(video, (FRAME.width - width) / 2, (FRAME.height - height) / 2, width, height)

  const x = INSET.margin
  const y = FRAME.height - INSET.margin - INSET.height
  const outline = () => {
    context.beginPath()
    context.roundRect(x, y, INSET.width, INSET.height, 18)
  }

  const patient = source?.querySelector<HTMLCanvasElement>('canvas.avatar-drawing')
  context.save()
  outline()
  context.clip()
  // The drawing's own wall colour, which the avatar sets behind it.
  context.fillStyle = patient?.parentElement?.style.backgroundColor || WALL
  context.fillRect(x, y, INSET.width, INSET.height)
  if (patient) {
    // All of the patient, standing on the lower edge.
    const contain = Math.min(INSET.width / patient.width, INSET.height / patient.height)
    const drawnWidth = patient.width * contain
    const drawnHeight = patient.height * contain
    context.drawImage(
      patient,
      x + (INSET.width - drawnWidth) / 2,
      y + INSET.height - drawnHeight,
      drawnWidth,
      drawnHeight,
    )
  } else {
    drawLabel(context, 'Virtual patient', x + INSET.width / 2, y + INSET.height / 2, 26, '#142a2e')
  }
  context.restore()

  outline()
  context.strokeStyle = 'rgb(255 255 255 / 75%)'
  context.lineWidth = 2
  context.stroke()
}
