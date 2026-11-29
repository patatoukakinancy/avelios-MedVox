// 75 -> "1:15"
export const formatClock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

// 1234567 -> "1.2 MB"
export const formatMegabytes = (bytes: number) => `${Math.max(0.1, bytes / 1_000_000).toFixed(1)} MB`

// 1234 -> "1.2 s"
export const formatSeconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`
