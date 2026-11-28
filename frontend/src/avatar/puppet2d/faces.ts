// Where things are in each patient's base drawing, in pixels of an 896 x 1200 image.
// A new drawing needs its own entry, measured on that drawing.

export interface Face {
  // The part of the drawing that is shown: head to mid-body, where the hands reach.
  view: { top: number; height: number }
  mouth: {
    // The line where the closed lips meet, as [x, y] points from corner to corner.
    lipLine: [number, number][]
    middle: number
    halfWidth: number
    maxOpening: number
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
  }
  brows: {
    // Where the lifted area starts, is full, and ends, across both brows.
    across: [number, number, number, number]
    // Top of the area, top and bottom of the brows, bottom of the area.
    rows: [number, number, number, number]
    // The left brow's outer end, inner end and end of the area between the brows.
    leftBrow: [number, number, number]
    middle: number
    // The right one's, from the middle outwards.
    rightBrow: [number, number, number]
  }
  // The head moves over the still body: fully above "moving", not at all below "still".
  head: { moving: number; still: number; tiltPivot: number }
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
  },
  brows: {
    across: [352, 368, 528, 544],
    rows: [262, 283, 307, 311],
    leftBrow: [385, 422, 430],
    middle: 447,
    rightBrow: [466, 474, 511],
  },
  head: { moving: 440, still: 545, tiltPivot: 500 },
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
  },
  brows: {
    // The brows' outer tips stay put: lifting them would leave a trace behind.
    across: [349, 372, 529, 552],
    // The area ends just above the crease of the eyelid, which must not be stretched.
    rows: [264, 282, 305.4, 306.4],
    leftBrow: [372, 420, 436],
    middle: 451,
    rightBrow: [466, 482, 530],
  },
  // The bob ends level with the chin: it moves with the head, the shoulders do not.
  head: { moving: 492, still: 578, tiltPivot: 525 },
  hands: { chest: [0, 600, 896, 600], jaw: [0, 390, 440, 810] },
  colours: {
    lashes: '#331a17',
    mouthInside: '#3d1a18',
    tongue: '#a65b57',
    teeth: '#f7f2ea',
    lipEdge: '#4a201c',
  },
}
