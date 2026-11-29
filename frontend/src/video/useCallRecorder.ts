// Records a voice consultation in the browser, only between start() and stop(). Each recording stays
// in memory until the student leaves the page. This file uploads nothing: a recording leaves the browser
// only if the student presses "Send to teacher" afterwards.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { useVoice } from '../session/useVoice'
import { drawCallFrame, FRAME } from './drawCallFrame'

export type RecordingKind = 'audio' | 'video'

export interface Recording {
  url: string
  blob: Blob
  fileName: string
  kind: RecordingKind
  seconds: number
  bytes: number
}

const FPS = 25

// In order of preference. MP4 plays in most players; WebM is for browsers that cannot write it.
const MIME_TYPES: Record<RecordingKind, string[]> = {
  audio: ['audio/mp4;codecs=mp4a.40.2', 'audio/mp4', 'audio/webm;codecs=opus', 'audio/webm'],
  video: [
    'video/mp4;codecs=avc1.42E01F,mp4a.40.2',
    'video/mp4;codecs=avc1,mp4a.40.2',
    'video/mp4',
    'video/webm;codecs=vp8,opus',
    'video/webm',
  ],
}

export const canRecord = typeof MediaRecorder !== 'undefined'

function fileName(patientId: string, kind: RecordingKind, mimeType: string, started: Date) {
  const two = (value: number) => String(value).padStart(2, '0')
  const date = `${started.getFullYear()}-${two(started.getMonth() + 1)}-${two(started.getDate())}`
  const time = `${two(started.getHours())}${two(started.getMinutes())}${two(started.getSeconds())}`
  const mp4 = mimeType.includes('mp4')
  const extension = mp4 ? (kind === 'audio' ? 'm4a' : 'mp4') : 'webm'
  return `consultation-${patientId}-${date}-${time}.${extension}`
}

interface Running {
  recorder: MediaRecorder
  context: AudioContext
  mix: MediaStreamAudioDestinationNode
  mic: MediaStreamAudioSourceNode | null
}

// A recording stops when "active" stops being true; what was recorded is kept.
export function useCallRecorder(voice: ReturnType<typeof useVoice>, patientId: string, active: boolean) {
  const { micState, getMicStream, tapRecording } = voice
  const [kind, setKind] = useState<RecordingKind | null>(null)
  const [recordings, setRecordings] = useState<Recording[]>([])
  const [error, setError] = useState<string | null>(null)
  const runningRef = useRef<Running | null>(null)
  const urlsRef = useRef<string[]>([])
  // The screen has gone: a recording that is still closing is thrown away.
  const goneRef = useRef(false)

  // The microphone goes into the recording only, never to the speakers. It exists only while
  // it is on, so the student is not recorded while it is off.
  const connectMic = useCallback(
    (running: Running) => {
      running.mic?.disconnect()
      const stream = getMicStream()
      running.mic = stream ? running.context.createMediaStreamSource(stream) : null
      running.mic?.connect(running.mix)
    },
    [getMicStream],
  )

  const stop = useCallback(() => {
    const running = runningRef.current
    if (!running) return
    runningRef.current = null
    setKind(null)
    // The last piece and onstop arrive after this call.
    if (running.recorder.state !== 'inactive') running.recorder.stop()
  }, [])

  // source: the element with the call's large picture, needed for video.
  const start = useCallback(
    (nextKind: RecordingKind, source: () => HTMLElement | null) => {
      if (runningRef.current) return
      setError(null)
      const cleanups: (() => void)[] = []
      const cleanUp = () => cleanups.splice(0).forEach((cleanup) => cleanup())

      try {
        // Its own audio graph: ending the consultation closes the player's, not this one.
        const context = new AudioContext()
        cleanups.push(() => void context.close())
        void context.resume()
        const mix = context.createMediaStreamDestination()
        const patient = tapRecording()
        cleanups.push(patient.disconnect)
        context.createMediaStreamSource(patient.stream).connect(mix)

        const tracks = [...mix.stream.getAudioTracks()]
        if (nextKind === 'video') {
          const canvas = document.createElement('canvas')
          canvas.width = FRAME.width
          canvas.height = FRAME.height
          const drawing = canvas.getContext('2d')
          if (!drawing) throw new Error('This browser cannot draw the video')
          const draw = () => drawCallFrame(drawing, source())
          draw()
          const timer = window.setInterval(draw, 1000 / FPS)
          const video = canvas.captureStream(FPS)
          cleanups.push(() => {
            window.clearInterval(timer)
            video.getTracks().forEach((track) => track.stop())
          })
          tracks.push(...video.getVideoTracks())
        }

        const mimeType = MIME_TYPES[nextKind].find((type) => MediaRecorder.isTypeSupported(type))
        const recorder = new MediaRecorder(new MediaStream(tracks), {
          mimeType,
          videoBitsPerSecond: 1_000_000,
          audioBitsPerSecond: 96_000,
        })
        const running: Running = { recorder, context, mix, mic: null }
        const pieces: Blob[] = []
        const started = new Date()
        const startedAt = performance.now()

        recorder.ondataavailable = (event) => {
          if (event.data.size > 0) pieces.push(event.data)
        }
        recorder.onerror = (event) => {
          console.warn('[recording]', event)
          setError('The recording stopped because of an error.')
        }
        // Also runs if the browser stops the recorder by itself, for example after an error.
        recorder.onstop = () => {
          cleanUp()
          if (runningRef.current === running) {
            runningRef.current = null
            setKind(null)
          }
          if (goneRef.current || pieces.length === 0) return
          const type = recorder.mimeType || mimeType || ''
          const blob = new Blob(pieces, { type })
          const url = URL.createObjectURL(blob)
          urlsRef.current.push(url)
          const recording: Recording = {
            url,
            blob,
            fileName: fileName(patientId, nextKind, type, started),
            kind: nextKind,
            seconds: Math.round((performance.now() - startedAt) / 1000),
            bytes: blob.size,
          }
          setRecordings((previous) => [...previous, recording])
        }

        connectMic(running)
        // In pieces of 1 s, so that an error loses little.
        recorder.start(1000)
        runningRef.current = running
        setKind(nextKind)
      } catch (caught) {
        console.warn('[recording]', caught)
        cleanUp()
        setError('Could not start the recording.')
      }
    },
    [patientId, tapRecording, connectMic],
  )

  // Each time the microphone is switched on it is a new stream.
  useEffect(() => {
    if (runningRef.current) connectMic(runningRef.current)
  }, [micState, connectMic])

  useEffect(() => {
    if (!active) return
    return stop
  }, [active, stop])

  useEffect(() => {
    goneRef.current = false
    const urls = urlsRef.current
    return () => {
      goneRef.current = true
      urls.splice(0).forEach((url) => URL.revokeObjectURL(url))
    }
  }, [])

  return { kind, recordings, error, start, stop }
}
