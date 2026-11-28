// The student's own camera, for the small picture in the call. Its images stay in the browser:
// nothing is sent to the server. It is separate from the microphone (audio/micCapture.ts), so
// that a camera problem cannot disturb the consultation.
import { useCallback, useEffect, useRef, useState } from 'react'

export type CameraState = 'off' | 'starting' | 'on'

function describeCameraError(error: unknown) {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError') return 'Camera access was blocked. Allow it in the browser to use the camera.'
  if (name === 'NotFoundError') return 'No camera was found.'
  if (name === 'NotReadableError') return 'The camera is being used by another program.'
  return 'Could not start the camera.'
}

// The camera starts only through start(). It is switched off when "active" stops being true.
export function useCamera(active: boolean) {
  const [state, setState] = useState<CameraState>('off')
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [error, setError] = useState<string | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  // Changes on every start and stop, so that a late permission answer is discarded.
  const requestRef = useRef(0)

  const stop = useCallback(() => {
    requestRef.current += 1
    streamRef.current?.getTracks().forEach((track) => track.stop())
    streamRef.current = null
    setStream(null)
    setState('off')
  }, [])

  const start = useCallback(async () => {
    const request = ++requestRef.current
    const isCurrent = () => request === requestRef.current
    setError(null)
    setState('starting')
    try {
      const next = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      })
      if (!isCurrent()) {
        next.getTracks().forEach((track) => track.stop())
        return
      }
      // The device disappeared, for example an unplugged webcam.
      next.getVideoTracks().forEach((track) => {
        track.onended = () => {
          if (isCurrent()) stop()
        }
      })
      streamRef.current = next
      setStream(next)
      setState('on')
    } catch (caught) {
      if (!isCurrent()) return
      console.warn('[camera]', caught)
      setError(describeCameraError(caught))
      setState('off')
    }
  }, [stop])

  useEffect(() => {
    if (!active) return
    return stop
  }, [active, stop])

  return { state, stream, error, start, stop }
}
