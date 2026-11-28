import { useState } from 'react'
import { avatarProfile } from '../avatar/profiles'
import { SOURCE } from '../avatar/puppet2d/draw'
import { Avatar } from './Avatar'

// The side of the square that is cut from the drawing around the head, in the drawing's pixels.
const CROP = 520

const percent = (pixels: number) => `${(100 * pixels) / CROP}%`

interface Props {
  patientId: string
  name: string
}

// The head from the patient's drawing, as in the call. The initials if there is no drawing.
export function PatientPortrait({ patientId, name }: Props) {
  const profile = avatarProfile(patientId)
  const [failed, setFailed] = useState(false)
  if (!profile || failed) return <Avatar name={name} />

  return (
    // Decoration: the name is written next to it.
    <span className="portrait" aria-hidden="true">
      <img
        src={profile.drawings.base}
        alt=""
        // The head is in the middle of the drawing, and starts where the call's picture does.
        style={{
          width: percent(SOURCE.width),
          left: percent((CROP - SOURCE.width) / 2),
          top: percent(-profile.face.view.top),
        }}
        onError={() => setFailed(true)}
      />
    </span>
  )
}
