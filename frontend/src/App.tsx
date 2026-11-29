import { useState } from 'react'
import { RoleToggle } from './components/RoleToggle'
import type { PatientSummary, SessionMode } from './protocol'
import { useRole } from './role'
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
  const [role, setRole] = useRole()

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
    // The switch is not shown during a consultation or while creating: neither may be lost by a click.
    return (
      <>
        <div className="top-bar">
          <RoleToggle role={role} onRoleChange={setRole} />
        </div>
        <PatientSelect
          role={role}
          mode={mode}
          onModeChange={setMode}
          onStart={setPatient}
          onCreate={() => setCreating(true)}
        />
      </>
    )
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
