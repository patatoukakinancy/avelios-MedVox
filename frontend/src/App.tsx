import { useState } from 'react'
import type { PatientSummary, SessionMode } from './protocol'
import { Consultation } from './screens/Consultation'
import { CreatePatient } from './screens/CreatePatient'
import { PatientSelect } from './screens/PatientSelect'

// The student can switch to Text before starting a consultation.
const DEFAULT_MODE: SessionMode = 'voice'

export default function App() {
  const [patient, setPatient] = useState<PatientSummary | null>(null)
  const [mode, setMode] = useState<SessionMode>(DEFAULT_MODE)
  // A new key remounts Consultation, which starts a new session with the same patient.
  const [attempt, setAttempt] = useState(0)
  // The teacher's screen for creating a patient.
  const [creating, setCreating] = useState(false)

  if (!patient && creating) {
    return (
      <CreatePatient
        mode={mode}
        onModeChange={setMode}
        onBack={() => setCreating(false)}
        onStart={(created) => {
          setCreating(false)
          setPatient(created)
        }}
      />
    )
  }
  if (!patient) {
    return <PatientSelect mode={mode} onModeChange={setMode} onStart={setPatient} onCreate={() => setCreating(true)} />
  }
  return (
    <Consultation
      key={attempt}
      patient={patient}
      mode={mode}
      onExit={() => setPatient(null)}
      onRestart={() => setAttempt((n) => n + 1)}
    />
  )
}
