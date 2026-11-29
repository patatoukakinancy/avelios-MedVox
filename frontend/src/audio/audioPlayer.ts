import { pcm16Base64ToFloat, rms, SAMPLE_RATE } from './pcm'

// Head start whenever the queue is empty (the start of a reply, or after running out), to
// absorb uneven chunk arrival. It delays the patient by as much. Tune if there are gaps.
const LEAD_SECONDS = 0.2

interface Segment {
  start: number
  duration: number
}

// Plays audio.delta chunks back to back.
export function createAudioPlayer(onPlayingChange: (playing: boolean) => void) {
  let context: AudioContext | null = null
  // All sources play through the analyser, which only measures them for the call animation.
  let analyser: AnalyserNode | null = null
  // Holds the sound back while the avatar works out its mouth shapes. 0 without an avatar.
  let delay: DelayNode | null = null
  let outputDelay = 0
  const waveform = new Float32Array(1024) // about 43 ms
  const active = new Set<AudioBufferSourceNode>()
  let segments: Segment[] = []
  let nextStart = 0

  function stop() {
    active.forEach((source) => {
      source.onended = null
      source.stop()
    })
    active.clear()
    segments = []
    nextStart = 0
    onPlayingChange(false)
  }

  function ensureContext() {
    context ??= new AudioContext({ sampleRate: SAMPLE_RATE })
    if (!analyser) {
      analyser = context.createAnalyser()
      analyser.fftSize = waveform.length
      delay = context.createDelay(1)
      delay.delayTime.value = outputDelay
      analyser.connect(delay)
      delay.connect(context.destination)
    }
    void context.resume()
    return { output: context, input: analyser }
  }

  return {
    // The audio output can take a few hundred ms to start: do it before the first reply.
    prepare() {
      ensureContext()
    },
    enqueue(base64: string) {
      let samples
      try {
        samples = pcm16Base64ToFloat(base64)
      } catch {
        console.warn('[audio] ignored a chunk that is not valid base64')
        return
      }
      if (samples.length === 0) return

      const { output, input } = ensureContext()
      const buffer = output.createBuffer(1, samples.length, SAMPLE_RATE)
      buffer.copyToChannel(samples, 0)
      const source = output.createBufferSource()
      source.buffer = buffer
      source.connect(input)

      const now = output.currentTime
      // Not active.size: onended can run after the next chunk has already arrived.
      const queueIsDry = nextStart <= now
      // Changed only between sounds: moving the delay during one is audible.
      if (queueIsDry && delay) delay.delayTime.value = outputDelay
      const start = queueIsDry ? now + LEAD_SECONDS : nextStart
      nextStart = start + buffer.duration
      segments.push({ start, duration: buffer.duration })
      active.add(source)
      source.onended = () => {
        active.delete(source)
        if (active.size === 0) onPlayingChange(false)
      }
      source.start(start)
      onPlayingChange(true)
    },
    stop,
    // How much of the audio queued since the last stop() has actually been heard.
    playedMs() {
      // outputLatency and the delay: rendered audio that has not reached the speakers yet.
      const held = delay?.delayTime.value ?? 0
      const now = context ? context.currentTime - (context.outputLatency || 0) - held : 0
      const seconds = segments.reduce(
        (sum, { start, duration }) => sum + Math.max(0, Math.min(duration, now - start)),
        0,
      )
      return Math.round(seconds * 1000)
    },
    isPlaying: () => active.size > 0,
    // A copy of what the speakers get, for a recording. Taken after the delay, so that it
    // matches the avatar's lips. Playback is not changed.
    recordingTap() {
      ensureContext()
      const source = delay as DelayNode
      const destination = (context as AudioContext).createMediaStreamDestination()
      source.connect(destination)
      return { stream: destination.stream, disconnect: () => source.disconnect(destination) }
    },
    // Where a listener (the avatar's lip-sync) can hear the audio before it is delayed.
    tap() {
      const { output, input } = ensureContext()
      return { context: output, node: input }
    },
    // Takes effect when the queue is next empty (see enqueue).
    setOutputDelay(seconds: number) {
      outputDelay = seconds
    },
    // Loudness of what is playing right now.
    level() {
      if (!analyser || active.size === 0) return 0
      analyser.getFloatTimeDomainData(waveform)
      return rms(waveform)
    },
    // The player can be used again afterwards; a new context is created on demand.
    close() {
      stop()
      void context?.close()
      context = null
      analyser = null
      delay = null
    },
  }
}
