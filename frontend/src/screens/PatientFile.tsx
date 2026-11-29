import { useEffect, useState } from 'react'
import { getPatientFile } from '../api/cases'
import { BackButton } from '../components/BackButton'
import { ModePicker } from '../components/ModePicker'
import { PatientPortrait } from '../components/PatientPortrait'
import type { PatientSummary, SessionMode } from '../protocol'
import { SECTION_TITLES } from '../sections'
import { DISCLOSURES, FACT_CATEGORIES, isLocked, type PatientFileData } from '../teacher/caseTypes'

type Result =
  | { kind: 'loading' }
  | { kind: 'done'; file: PatientFileData }
  | { kind: 'off' }
  | { kind: 'failed' }

const disclosureLabel = (value: string) => DISCLOSURES.find((d) => d.value === value)?.label ?? value

function Details({ file }: { file: PatientFileData }) {
  const { clinical_background: background, osce_behavior: behaviour } = file
  const views = behaviour.ideas_concerns_expectations
  const manner = [
    ['Personality', behaviour.personality],
    ['Way of speaking', behaviour.speaking_style],
    ['Emotional state', behaviour.emotional_state],
    ['Opening line', `“${behaviour.opening_line}”`],
    ['Ideas', views.ideas],
    ['Concerns', views.concerns],
    ['Expectations', views.expectations],
    ['Question for the doctor', behaviour.question_for_doctor],
  ]

  return (
    <>
      <section className="editor-section">
        <h2>About the patient</h2>
        <dl className="file-list">
          <div>
            <dt>Occupation</dt>
            <dd>{background.occupation}</dd>
          </div>
          <div>
            <dt>Home and social life</dt>
            <dd>{background.social_context}</dd>
          </div>
        </dl>
      </section>

      <section className="editor-section">
        <h2>Clinical history</h2>
        {FACT_CATEGORIES.map((category) => {
          const facts = background.facts.filter((fact) => fact.category === category)
          if (facts.length === 0) return null
          return (
            <div key={category}>
              <h3>{SECTION_TITLES[category]}</h3>
              <ul className="file-facts">
                {facts.map((fact) => (
                  <li key={fact.id}>
                    <p className="file-truth">{fact.truth}</p>
                    <p className="muted">Says: “{fact.patient_says}”</p>
                    {fact.first_answer && <p className="muted">At first only: “{fact.first_answer}”</p>}
                    {fact.reveal_when && <p className="muted">Unlocks when: {fact.reveal_when}</p>}
                    <p className="file-tags">
                      <span className={isLocked(fact) ? 'badge locked' : 'badge disclosure'}>
                        {disclosureLabel(fact.disclosure)}
                      </span>
                      {/* A relevant negative is locked too, although its label does not say so. */}
                      {isLocked(fact) && fact.disclosure !== 'specific_follow_up' && (
                        <span className="badge locked">Locked</span>
                      )}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )
        })}
      </section>

      <section className="editor-section">
        <h2>How the patient behaves</h2>
        <dl className="file-list">
          {manner.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </>
  )
}

interface Props {
  patient: PatientSummary
  mode: SessionMode
  onModeChange: (mode: SessionMode) => void
  onBack: () => void
  // The teacher talks to the patient, as a student would.
  onTry: () => void
}

// Everything about one patient, for the teacher.
export function PatientFile({ patient, mode, onModeChange, onBack, onTry }: Props) {
  const card = patient.public_card
  const [result, setResult] = useState<Result>({ kind: 'loading' })

  // The list may have been scrolled down. The braces matter: in newer browsers scrollTo returns a value,
  // which React would take for the effect's clean-up function.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    getPatientFile(patient.patient_id, controller.signal)
      .then((file) => setResult(file ? { kind: 'done', file } : { kind: 'off' }))
      .catch((error) => {
        if (controller.signal.aborted) return
        console.warn('[patient file]', error)
        setResult({ kind: 'failed' })
      })
    return () => controller.abort()
  }, [patient.patient_id])

  return (
    <main className="patient-file">
      <header className="intro">
        <p className="brand">MedVox · Teacher</p>
        <BackButton onClick={onBack} />
      </header>

      <section className="editor-section">
        <div className="identity">
          <PatientPortrait patientId={patient.patient_id} name={card.display_name} />
          <div>
            <h1>{card.display_name}</h1>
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
        <div className="file-try">
          <ModePicker mode={mode} onModeChange={onModeChange} />
          <button type="button" className="secondary" onClick={onTry}>
            Try this patient
          </button>
        </div>
      </section>

      {result.kind === 'loading' && <p className="muted">Loading the patient file…</p>}
      {result.kind === 'off' && (
        <div className="notice">
          <strong>Clinical details are switched off on this server.</strong> To read them, start the backend with{' '}
          <code>TEACHER_VIEW=1</code>. While it is on, anyone who can reach the server can read them too.
        </div>
      )}
      {result.kind === 'failed' && (
        <p role="alert" className="alert">
          Could not load the patient file. Check that the backend is running and up to date, then open this page again.
        </p>
      )}
      {result.kind === 'done' && <Details file={result.file} />}
    </main>
  )
}
