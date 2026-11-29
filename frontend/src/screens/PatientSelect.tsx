import { useEffect, useState } from 'react'
import { listPatients } from '../api/patients'
import { ModePicker } from '../components/ModePicker'
import { PatientPortrait } from '../components/PatientPortrait'
import type { PatientSummary, SessionMode } from '../protocol'
import type { ViewRole } from '../role'

interface Props {
  role: ViewRole
  mode: SessionMode
  onModeChange: (mode: SessionMode) => void
  onStart: (patient: PatientSummary) => void
  onCreate: () => void
}

export function PatientSelect({ role, mode, onModeChange, onStart, onCreate }: Props) {
  const teacher = role === 'teacher'
  // null while loading
  const [patients, setPatients] = useState<PatientSummary[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    listPatients()
      .then(setPatients)
      .catch((error) => {
        console.error(error)
        setFailed(true)
      })
  }, [])

  return (
    <main>
      <header className="intro">
        <p className="brand">{teacher ? 'MedVox · Teacher' : 'MedVox'}</p>
        <h1>{teacher ? 'Manage patients' : 'Choose a patient'}</h1>
        <p className="muted">
          {teacher
            ? 'Create virtual patients and try them out yourself.'
            : 'Practise history-taking with a virtual patient.'}
        </p>
        {teacher && (
          <button type="button" className="create-link" onClick={onCreate}>
            <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
              <path d="M8 2.5v11M2.5 8h11" />
            </svg>
            Create new patient
          </button>
        )}
      </header>
      <ModePicker mode={mode} onModeChange={onModeChange} />
      {failed && (
        <p role="alert">Could not load patients. Check that the backend is running, then reload the page.</p>
      )}
      {!failed && patients === null && <p className="muted">Loading patients…</p>}
      <ul className="cards">
        {patients?.map((patient) => {
          const card = patient.public_card
          return (
            <li key={patient.patient_id} className="card">
              <div className="identity">
                <PatientPortrait patientId={patient.patient_id} name={card.display_name} />
                <div>
                  <h2>{card.display_name}</h2>
                  <p className="muted">
                    {card.age}, {card.sex} · {card.setting}
                  </p>
                </div>
              </div>
              <p className="complaint">{card.presenting_complaint}</p>
              <div className="meta">
                <span className={`badge ${card.difficulty}`}>{card.difficulty}</span>
                <span className="muted">about {card.estimated_minutes} min</span>
              </div>
              <button onClick={() => onStart(patient)}>Start consultation</button>
            </li>
          )
        })}
      </ul>
    </main>
  )
}
