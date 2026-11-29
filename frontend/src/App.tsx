import { useState } from 'react'
import { RoleToggle } from './components/RoleToggle'
import type { PatientSummary, SessionMode } from './protocol'
import { useRole } from './role'
import { Consultation } from './screens/Consultation'
import { CreatePatient } from './screens/CreatePatient'
import { PatientSelect } from './screens/PatientSelect'
import { Submissions } from './screens/Submissions'

// The student can switch to Text before starting a consultation.
const DEFAULT_MODE: SessionMode = 'voice'

// What is shown while no consultation is running. "create" is the teacher's screen for a new patient.
type Screen = 'patients' | 'create' | 'recordings'

export default function App() {
  const [patient, setPatient] = useState<PatientSummary | null>(null)
  const [mode, setMode] = useState<SessionMode>(DEFAULT_MODE)
  // A new key remounts Consultation, which starts a new session with the same patient.
  const [attempt, setAttempt] = useState(0)
  const [screen, setScreen] = useState<Screen>('patients')
  const [role, setRole] = useRole()

  if (patient) {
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
  if (screen === 'create') {
    return (
      <CreatePatient
        mode={mode}
        onModeChange={setMode}
        onBack={() => setScreen('patients')}
        onStart={(created) => {
          setScreen('patients')
          setPatient(created)
        }}
      />
    )
  }
  // The role switch is not shown during a consultation or while creating: a click may not lose either.
  return (
    <>
      <div className="top-bar">
        <RoleToggle role={role} onRoleChange={setRole} />
      </div>
      {screen === 'recordings' ? (
        // The key loads the list again on a switch, with whatever the other view has changed.
        <Submissions key={role} role={role} onBack={() => setScreen('patients')} />
      ) : (
        <PatientSelect
          role={role}
          mode={mode}
          onModeChange={setMode}
          onStart={setPatient}
          onCreate={() => setScreen('create')}
          onRecordings={() => setScreen('recordings')}
        />
      )}
    </>
  )
}
