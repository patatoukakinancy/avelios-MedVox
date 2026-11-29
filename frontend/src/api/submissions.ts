// Recordings sent to the teacher (CONTRACT.md "/submissions"). There is no mock: these routes call no model
// and cost nothing, so ?transport=mock uses the real ones too.
import type { Submission } from '../protocol'
import type { Recording } from '../video/useCallRecorder'

const UPLOAD_TIMEOUT_MS = 300_000
const TIMEOUT_MS = 20_000

// ---------- which recordings were sent from this browser ----------

// There is no login. The student's view lists what this browser sent; it is a filter, not protection.
const KEY = 'medvox.submissions'
// Kept as well, for a browser that does not allow localStorage.
const sentNow: string[] = []

function storedIds(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(value) ? value.filter((id) => typeof id === 'string') : []
  } catch {
    return []
  }
}

export const mySubmissionIds = () => new Set([...storedIds(), ...sentNow])

function remember(id: string) {
  sentNow.push(id)
  try {
    localStorage.setItem(KEY, JSON.stringify([...new Set([...storedIds(), id])]))
  } catch {
    // Then it is listed only until the page is reloaded.
  }
}

// ---------- requests ----------

const MESSAGES: Record<string, string> = {
  too_large: 'This recording is too large to send.',
  submission_limit: 'Your teacher’s inbox is full.',
  not_found: 'The server does not have this patient or recording.',
}

async function request<T>(url: string, what: string, options: RequestInit, timeoutMs = TIMEOUT_MS): Promise<T> {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(timeoutMs) })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const code = (body as { error?: { code?: string } } | null)?.error?.code ?? ''
    throw new Error(MESSAGES[code] ?? `${what} failed. Check that the backend is running and up to date.`)
  }
  if (body === null) throw new Error(`${what} failed: the server sent no answer.`)
  return body as T
}

export async function sendRecording(patientId: string, recording: Recording, studentName: string) {
  const query = new URLSearchParams({
    patient_id: patientId,
    kind: recording.kind,
    seconds: String(recording.seconds),
  })
  if (studentName.trim()) query.set('student_name', studentName.trim())
  const submission = await request<Submission>(
    `/submissions?${query}`,
    'Sending the recording',
    { method: 'POST', headers: { 'content-type': recording.blob.type }, body: recording.blob },
    UPLOAD_TIMEOUT_MS,
  )
  remember(submission.id)
  return submission
}

export const listSubmissions = () => request<Submission[]>('/submissions', 'Loading the recordings', {})

export const saveComment = (id: string, comment: string) =>
  request<Submission>(`/submissions/${encodeURIComponent(id)}/comment`, 'Saving the comment', {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ comment }),
  })

export const mediaUrl = (id: string) => `/submissions/${encodeURIComponent(id)}/media`
