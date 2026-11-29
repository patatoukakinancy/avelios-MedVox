import { useState } from 'react'
import { RoleToggle } from './components/RoleToggle'
import type { PatientSummary, SessionMode } from './protocol'
import { useRole, type ViewRole } from './role'
import { Consultation } from './screens/Consultation'
import { CreatePatient } from './screens/CreatePatient'
import { PatientFile } from './screens/PatientFile'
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
  // The patient whose file the teacher has open.
  const [opened, setOpened] = useState<PatientSummary | null>(null)
  const [role, setRole] = useRole()

  function changeRole(next: ViewRole) {
    // A file is for the teacher only, and does not come back by switching again.
    setOpened(null)
    setRole(next)
  }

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

  function content() {
    if (screen === 'recordings') {
      // The key loads the list again on a switch, with whatever the other view has changed.
      return <Submissions key={role} role={role} onBack={() => setScreen('patients')} />
    }
    if (opened && role === 'teacher') {
      return (
        <PatientFile
          key={opened.patient_id}
          patient={opened}
          mode={mode}
          onModeChange={setMode}
          onBack={() => setOpened(null)}
          onTry={() => {
            setOpened(null)
            setPatient(opened)
          }}
        />
      )
    }
    return (
      <PatientSelect
        role={role}
        mode={mode}
        onModeChange={setMode}
        onStart={setPatient}
        onOpen={setOpened}
        onCreate={() => setScreen('create')}
        onRecordings={() => setScreen('recordings')}
      />
    )
  }

  // The role switch is not shown during a consultation or while creating: a click may not lose either.
  return (
    <>
      <div className="top-bar">
        <RoleToggle role={role} onRoleChange={changeRole} />
      </div>
      {content()}
    </>
  )
}
