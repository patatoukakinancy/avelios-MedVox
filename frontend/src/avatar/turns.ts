// Who is talking right now, shared by the call view and the avatar.

// Mic loudness (RMS) that counts as the student talking. Raise it if room noise triggers it.
export const STUDENT_SPEECH_RMS = 0.04
// Keeps a speaker "talking" through the short pauses between words.
const HOLD_MS = 300

export function createTurnTracker() {
  let studentUntil = 0
  let patientUntil = 0

  return (now: number, patientSpeaking: boolean, studentLevel: number) => {
    // While the patient talks, the mic mostly hears echo. A real interruption stops the
    // patient's audio (speech.started), and then the student takes over.
    if (patientSpeaking) {
      patientUntil = now + HOLD_MS
      studentUntil = 0
    } else if (studentLevel >= STUDENT_SPEECH_RMS) {
      studentUntil = now + HOLD_MS
      patientUntil = 0
    }
    return { student: now < studentUntil, patient: now < patientUntil }
  }
}
