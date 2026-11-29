// Where things are in each patient's base drawing, in pixels of an 896 x 1200 image.
// A new drawing needs its own entry, measured on that drawing.

export interface Eyeball {
  // The edges of the two lids, as [x, y] points from the corner on the picture's left to the
  // other one. Both lists start and end at the same corners.
  upper: [number, number][]
  lower: [number, number][]
  iris: { x: number; y: number; r: number }
  // Where the colours of the white of the eye and of the iris's rim are taken from.
  white: { x: number; y: number }
  rim: { x: number; y: number }
}

export interface Face {
  // The part of the drawing that is shown: head to mid-body, where the hands reach.
  view: { top: number; height: number }
  mouth: {
    // The line where the closed lips meet, as [x, y] points from corner to corner.
    lipLine: [number, number][]
    middle: number
    halfWidth: number
    maxOpening: number
    // The top of the upper lip and the bottom of the lower one, in the middle.
    lips: { top: number; bottom: number }
    // The top of the part of the upper lip that moves, and its share of the opening.
    upperLipTop: number
    upperLipLift: number
    // Under the lips, the jaw (down to rigidBottom) drops as one piece, and what is below
    // gives way down to chinBottom. The lower lip takes up the difference down to lipBottom.
    lipBottom: number
    rigidBottom: number
    chinBottom: number
  }
  smile: {
    left: number
    right: number
    // Top, mouth corners, bottom.
    rows: [number, number, number]
    corners: [number, number]
  }
  eyes: {
    // Corners of each eye opening.
    openings: { left: number; right: number }[]
    cornerY: number
    // Heights of the curves that bound an eye: above it, and the lid's edge open and closed.
    lidTop: number
    lidOpen: number
    lidClosed: number
    // Where the colour of the eyelid is taken from.
    lidSkin: { x: number; y: number }
    // What shows between the lids of each eye, used to move the gaze and the lids.
    balls: Eyeball[]
    // How far the iris can move, sideways and up or down.
    gazeRange: [number, number]
  }
  brows: {
    // Where the lifted area starts, is full, and ends, across both brows.
    across: [number, number, number, number]
    // Top of the area, top and bottom of the brows, bottom of the area.
    rows: [number, number, number, number]
    // The same for brows that come down: they need more room under them.
    lowerRows: [number, number, number, number]
    // The left brow's outer end, inner end and end of the area between the brows.
    leftBrow: [number, number, number]
    middle: number
    // The right one's, from the middle outwards.
    rightBrow: [number, number, number]
  }
  // Lines that appear with a feeling. Two creases between the brows: their distance from the
  // middle, and where they run. And lines across the forehead, as height and half width.
  furrow: {
    offset: number
    top: number
    bottom: number
    forehead: { y: number; half: number }[]
    colour: string
  }
  // The head moves over the still body: fully above "moving", not at all below "still".
  // "shoulders" is the height at which the shoulders rise and drop the most.
  head: { moving: number; still: number; tiltPivot: number; shoulders: number }
  // The part of a hand drawing that is used, [x, y, width, height]: never the face.
  hands: { chest: [number, number, number, number]; jaw: [number, number, number, number] }
  colours: { lashes: string; mouthInside: string; tongue: string; teeth: string; lipEdge: string }
}

// public/avatars/robert_base.png
export const ROBERT_FACE: Face = {
  view: { top: 90, height: 790 },
  mouth: {
    lipLine: [
      [411, 416.8], [420, 418.6], [430, 419.5], [440, 419], [450, 420.6], [460, 419], [470, 418.6],
      [480, 417.8], [489, 416.8],
    ],
    middle: 450,
    halfWidth: 36,
    maxOpening: 17,
    lips: { top: 411, bottom: 429 },
    upperLipTop: 402,
    upperLipLift: 0.28,
    lipBottom: 443,
    rigidBottom: 462,
    chinBottom: 508,
  },
  smile: { left: 388, right: 512, rows: [398, 421, 446], corners: [412, 487] },
  eyes: {
    openings: [
      { left: 370, right: 424 },
      { left: 472, right: 520 },
    ],
    cornerY: 321,
    lidTop: 298,
    lidOpen: 303,
    lidClosed: 332,
    lidSkin: { x: 392, y: 304 },
    balls: [
      {
        upper: [[383, 320], [390, 315.4], [398, 313.4], [408, 314.2], [416, 317.4], [422, 320.6]],
        lower: [[383, 320], [390, 322.4], [398, 323.6], [408, 323.4], [416, 322], [422, 320.6]],
        iris: { x: 398.6, y: 317.6, r: 8.6 },
        white: { x: 408.5, y: 318.5 },
        rim: { x: 392, y: 317.5 },
      },
      {
        upper: [[472.5, 320.8], [479, 317], [487, 314], [497, 313.2], [506, 315], [516.5, 319.6]],
        lower: [[472.5, 320.8], [479, 322.2], [487, 323.4], [497, 323.6], [506, 322.4], [516.5, 319.6]],
        iris: { x: 496.8, y: 317.6, r: 8.5 },
        white: { x: 485.5, y: 318.5 },
        rim: { x: 490.5, y: 317.5 },
      },
    ],
    gazeRange: [3.6, 1.8],
  },
  brows: {
    across: [352, 368, 528, 544],
    rows: [262, 283, 307, 311],
    lowerRows: [262, 283, 306, 317],
    leftBrow: [385, 422, 430],
    middle: 447,
    rightBrow: [466, 474, 511],
  },
  furrow: {
    offset: 8.5,
    top: 289,
    bottom: 305,
    forehead: [{ y: 274, half: 30 }, { y: 262, half: 22 }],
    colour: '#8a4a35',
  },
  head: { moving: 440, still: 545, tiltPivot: 500, shoulders: 590 },
  hands: { chest: [0, 515, 896, 685], jaw: [0, 360, 440, 840] },
  colours: {
    lashes: '#3a2119',
    mouthInside: '#2c1210',
    tongue: '#8c4743',
    teeth: '#f1ebe2',
    lipEdge: '#4b221b',
  },
}

// public/avatars/margaret_base.png
export const MARGARET_FACE: Face = {
  view: { top: 60, height: 820 },
  mouth: {
    lipLine: [
      [402, 439.5], [410, 441.5], [420, 443], [430, 443.7], [440, 444.3], [450, 445.2],
      [460, 444.2], [470, 443], [480, 442], [490, 441], [500, 439.3],
    ],
    middle: 451,
    halfWidth: 40,
    maxOpening: 15,
    lips: { top: 433, bottom: 456 },
    upperLipTop: 425,
    upperLipLift: 0.28,
    lipBottom: 457,
    rigidBottom: 494,
    chinBottom: 534,
  },
  smile: { left: 380, right: 523, rows: [420, 440, 462], corners: [403, 499] },
  eyes: {
    openings: [
      { left: 361, right: 421 },
      { left: 480, right: 541 },
    ],
    cornerY: 334.5,
    lidTop: 294.5,
    lidOpen: 305,
    lidClosed: 350,
    lidSkin: { x: 377, y: 302 },
    balls: [
      {
        upper: [[367, 334.8], [373, 328.4], [381, 324], [391.5, 322.4], [401.5, 324], [410, 328.4], [417.5, 334.8]],
        lower: [[367, 334.8], [374, 338.6], [383, 340.8], [391.5, 341.6], [401, 340.6], [410, 338], [417.5, 334.8]],
        iris: { x: 391.8, y: 329.2, r: 12.2 },
        white: { x: 374.5, y: 333.5 },
        rim: { x: 383, y: 330 },
      },
      {
        upper: [[484, 334.8], [491, 328.4], [499, 324], [510.5, 322.4], [520, 324], [529, 328.4], [537, 334.8]],
        lower: [[484, 334.8], [491.5, 338.4], [500, 340.8], [510, 341.6], [519.5, 340.6], [529, 338.4], [537, 334.8]],
        iris: { x: 509.4, y: 329.2, r: 12.2 },
        white: { x: 491, y: 333 },
        rim: { x: 500.5, y: 330 },
      },
    ],
    gazeRange: [4.5, 2.6],
  },
  brows: {
    // The brows' outer tips stay put: lifting them would leave a trace behind.
    across: [349, 372, 529, 552],
    // The area ends just above the crease of the eyelid, which must not be stretched.
    rows: [264, 282, 305.4, 306.4],
    lowerRows: [264, 282, 303, 320],
    leftBrow: [372, 420, 436],
    middle: 451,
    rightBrow: [466, 482, 530],
  },
  // The bob ends level with the chin: it moves with the head, the shoulders do not.
  furrow: {
    offset: 9.5,
    top: 291,
    bottom: 307,
    forehead: [{ y: 274, half: 32 }, { y: 263, half: 24 }],
    colour: '#8a5a48',
  },
  head: { moving: 492, still: 578, tiltPivot: 525, shoulders: 625 },
  hands: { chest: [0, 600, 896, 600], jaw: [0, 390, 440, 810] },
  colours: {
    lashes: '#331a17',
    mouthInside: '#3d1a18',
    tongue: '#a65b57',
    teeth: '#f7f2ea',
    lipEdge: '#4a201c',
  },
}
