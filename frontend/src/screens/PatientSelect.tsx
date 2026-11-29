import { useEffect, useState } from 'react'
import { deleteCase } from '../api/cases'
import { listPatients } from '../api/patients'
import { ConfirmDeleteDialog } from '../components/ConfirmDeleteDialog'
import { ModePicker } from '../components/ModePicker'
import { PatientPortrait } from '../components/PatientPortrait'
import type { PatientSummary, SessionMode } from '../protocol'
import type { ViewRole } from '../role'

interface Props {
  role: ViewRole
  mode: SessionMode
  onModeChange: (mode: SessionMode) => void
  // Student: starts a consultation.
  onStart: (patient: PatientSummary) => void
  // Teacher: opens the patient file.
  onOpen: (patient: PatientSummary) => void
  onCreate: () => void
  onRecordings: () => void
}

export function PatientSelect({ role, mode, onModeChange, onStart, onOpen, onCreate, onRecordings }: Props) {
  const teacher = role === 'teacher'
  // null while loading
  const [patients, setPatients] = useState<PatientSummary[] | null>(null)
  const [failed, setFailed] = useState(false)
  // The patient the teacher asked to delete, until confirmed or cancelled.
  const [pendingDelete, setPendingDelete] = useState<PatientSummary | null>(null)

  useEffect(() => {
    listPatients()
      .then(setPatients)
      .catch((error) => {
        console.error(error)
        setFailed(true)
      })
  }, [])

  async function remove(patientId: string) {
    await deleteCase(patientId)
    setPatients((previous) => previous?.filter((patient) => patient.patient_id !== patientId) ?? null)
    setPendingDelete(null)
  }

  return (
    <main className="patient-list">
      <header className="intro split">
        <p className="brand">{teacher ? 'MedVox · Teacher' : 'MedVox · Student'}</p>
        <div>
          <h1>{teacher ? 'Manage patients' : 'Choose a patient'}</h1>
          <p className="muted">
            {teacher
              ? 'Create virtual patients and try them out yourself.'
              : 'Practise history-taking with a virtual patient.'}
          </p>
        </div>
        <div className="intro-actions">
          {teacher && (
            <button type="button" className="create-link" onClick={onCreate}>
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                <path d="M8 2.5v11M2.5 8h11" />
              </svg>
              Create new patient
            </button>
          )}
          <button type="button" className="secondary" onClick={onRecordings}>
            {teacher ? 'Student recordings' : 'My recordings and feedback'}
          </button>
        </div>
      </header>
      {/* The teacher chooses the mode in the patient file, next to "Try this patient". */}
      {!teacher && <ModePicker mode={mode} onModeChange={onModeChange} />}
      {failed && (
        <p role="alert">Could not load patients. Check that the backend is running, then reload the page.</p>
      )}
      {!failed && patients === null && <p className="muted">Loading patients…</p>}
      <ul className="cards">
        {patients?.map((patient) => {
          const card = patient.public_card
          return (
            <li key={patient.patient_id} className="card">
              {teacher && patient.deletable && (
                <button
                  type="button"
                  className="card-delete"
                  aria-label={`Delete ${card.display_name}`}
                  title="Delete patient"
                  onClick={() => setPendingDelete(patient)}
                >
                  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                    <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" />
                  </svg>
                </button>
              )}
              <div className="identity">
                <PatientPortrait patientId={patient.patient_id} name={card.display_name} />
                <div>
                  <h2>
                    {teacher ? (
                      // Stretched over the whole card by the stylesheet, so a click anywhere opens the file.
                      <button
                        type="button"
                        className="card-open"
                        aria-label={`${card.display_name}: view patient file`}
                        onClick={() => onOpen(patient)}
                      >
                        {card.display_name}
                      </button>
                    ) : (
                      card.display_name
                    )}
                  </h2>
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
              {teacher ? (
                <span className="card-more" aria-hidden="true">
                  View patient file →
                </span>
              ) : (
                <button className="start" onClick={() => onStart(patient)}>
                  Start consultation
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {pendingDelete && (
        <ConfirmDeleteDialog
          name={pendingDelete.public_card.display_name}
          onCancel={() => setPendingDelete(null)}
          onDelete={() => remove(pendingDelete.patient_id)}
        />
      )}
    </main>
  )
}
