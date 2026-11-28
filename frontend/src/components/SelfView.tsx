import { useEffect, useRef } from 'react'

interface Props {
  stream: MediaStream
  // Tells the student whether this picture goes into a recording.
  label: string
}

// The student's small picture, in the lower left corner of the large one. It is mirrored, as
// students expect to see themselves.
export function SelfView({ stream, label }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)

  useEffect(() => {
    const video = videoRef.current
    if (video) video.srcObject = stream
  }, [stream])

  return (
    <div className="self-view">
      <video ref={videoRef} autoPlay muted playsInline aria-label="Your camera" />
      <span>{label}</span>
    </div>
  )
}
