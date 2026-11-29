import { useEffect, useRef, useState } from 'react'
import { CaseApiError, generateCase, saveCase } from '../api/cases'
import { ModePicker } from '../components/ModePicker'
import { PatientPortrait } from '../components/PatientPortrait'
import type { PatientSummary, SessionMode } from '../protocol'
import { CaseEditor } from '../teacher/CaseEditor'
import { blankCase, cleanCase, parseCaseJson } from '../teacher/caseHelpers'
import { PERSONAS, type CaseData, type Difficulty, type GenerateRequest, type Persona, type Sex } from '../teacher/caseTypes'
import { Field, NumberInput } from '../teacher/fields'
import { SUGGESTIONS, type Suggestion } from '../teacher/suggestions'

const MIN_VIGNETTE = 20
const MAX_VIGNETTE = 4000

type Stage = 'describe' | 'generating' | 'review' | 'saved'

interface Props {
  mode: SessionMode
  onModeChange: (mode: SessionMode) => void
  onBack: () => void
  // Starts a consultation with the new patient.
  onStart: (patient: PatientSummary) => void
}

const messageOf = (error: unknown) => (error instanceof Error ? error.message : 'Something went wrong.')
const problemsOf = (error: unknown) => (error instanceof CaseApiError ? error.problems : [])

// The teacher describes a patient, checks and edits what the model wrote, saves it and can then talk to the patient.
export function CreatePatient({ mode, onModeChange, onBack, onStart }: Props) {
  const [stage, setStage] = useState<Stage>('describe')
  const [vignette, setVignette] = useState('')
  const [age, setAge] = useState(Number.NaN)
  const [sex, setSex] = useState<Sex | ''>('')
  const [persona, setPersona] = useState<Persona | ''>('')
  const [difficulty, setDifficulty] = useState<Difficulty | ''>('')
  const [seconds, setSeconds] = useState(0)

  const [data, setData] = useState<CaseData | null>(null)
  const [notice, setNotice] = useState('')
  const [problems, setProblems] = useState<string[]>([])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<PatientSummary | null>(null)
  // The JSON editor: null while the form is shown.
  const [jsonText, setJsonText] = useState<string | null>(null)
  const [jsonError, setJsonError] = useState('')
  const request = useRef<AbortController | null>(null)

  // Leaving the screen cancels a running request.
  useEffect(() => () => request.current?.abort(), [])

  useEffect(() => {
    if (stage !== 'generating') return
    const timer = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [stage])

  const vignetteLength = vignette.trim().length
  const canGenerate = vignetteLength >= MIN_VIGNETTE && vignetteLength <= MAX_VIGNETTE

  function applySuggestion(suggestion: Suggestion) {
    setVignette(suggestion.vignette)
    setAge(suggestion.age)
    setSex(suggestion.sex)
    setPersona(suggestion.persona)
    setDifficulty(suggestion.difficulty)
    setError('')
  }

  async function generate() {
    const body: GenerateRequest = { vignette: vignette.trim() }
    if (Number.isFinite(age)) body.age = age
    if (sex) body.sex = sex
    if (persona) body.persona = persona
    if (difficulty) body.difficulty = difficulty
    const controller = new AbortController()
    request.current = controller
    setError('')
    setSeconds(0)
    setStage('generating')
    try {
      const draft = await generateCase(body, controller.signal)
      setData(draft.case)
      setNotice(draft.notice)
      setProblems(draft.problems)
      setJsonText(null)
      setStage('review')
    } catch (caught) {
      if (controller.signal.aborted) return
      console.error(caught)
      setError(messageOf(caught))
      setProblems(problemsOf(caught))
      setStage('describe')
    }
  }

  function cancelGenerate() {
    request.current?.abort()
    setStage('describe')
  }

  function writeMyself() {
    setData(blankCase())
    setNotice('')
    setProblems([])
    setError('')
    setJsonText(null)
    setStage('review')
  }

  async function save() {
    if (!data) return
    const controller = new AbortController()
    request.current = controller
    setSaving(true)
    setError('')
    try {
      const patient = await saveCase(cleanCase(data), controller.signal)
      setSaved(patient)
      setProblems([])
      setStage('saved')
    } catch (caught) {
      if (controller.signal.aborted) return
      console.error(caught)
      setError(messageOf(caught))
      setProblems(problemsOf(caught))
    } finally {
      setSaving(false)
    }
  }

  function openJson() {
    if (data) setJsonText(JSON.stringify(cleanCase(data), null, 2))
    setJsonError('')
  }

  function applyJson() {
    if (jsonText === null) return
    try {
      setData(parseCaseJson(jsonText))
      setJsonText(null)
      setJsonError('')
    } catch (caught) {
      setJsonError(caught instanceof SyntaxError ? `Not valid JSON: ${caught.message}` : messageOf(caught))
    }
  }

  function createAnother() {
    setData(null)
    setSaved(null)
    setVignette('')
    setProblems([])
    setError('')
    setStage('describe')
  }

  return (
    <main className="create">
      <header className="intro">
        <p className="brand">MedVox · Teacher</p>
        <h1>Create a patient</h1>
        <p className="muted">
          Describe a patient, check what the AI wrote, then talk to the patient yourself as a student.
        </p>
        <button type="button" className="secondary" onClick={onBack}>
          Back to patients
        </button>
      </header>

      {stage === 'describe' && (
        <section className="editor-section">
          <h2>Who is the patient?</h2>
          <div className="suggestions">
            <p className="muted">Start from an idea, then change anything you like:</p>
            <ul>
              {SUGGESTIONS.map((suggestion) => (
                <li key={suggestion.title}>
                  <button type="button" className="secondary suggestion" onClick={() => applySuggestion(suggestion)}>
                    <strong>{suggestion.title}</strong>
                    <span className="muted">{suggestion.summary}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <Field
            label="Description"
            hint={`${vignetteLength}/${MAX_VIGNETTE} characters. Say the disease or complaint, who the patient is, and how they behave.`}
          >
            <textarea
              rows={6}
              value={vignette}
              placeholder="A 58 year old bus driver with chest tightness on the stairs. He smokes, plays it down and says his wife made him come."
              onChange={(e) => setVignette(e.target.value)}
            />
          </Field>
          <div className="grid">
            <NumberInput label="Age (optional)" value={age} min={0} max={120} onChange={setAge} />
            <Field label="Sex (optional)">
              <select value={sex} onChange={(e) => setSex(e.target.value as Sex | '')}>
                <option value="">Let the AI decide</option>
                <option value="female">female</option>
                <option value="male">male</option>
              </select>
            </Field>
            <Field label="Style (optional)">
              <select value={persona} onChange={(e) => setPersona(e.target.value as Persona | '')}>
                <option value="">Let the AI decide</option>
                {PERSONAS.map(({ value, label }) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Difficulty (optional)">
              <select value={difficulty} onChange={(e) => setDifficulty(e.target.value as Difficulty | '')}>
                <option value="">Let the AI decide</option>
                <option value="easy">easy</option>
                <option value="medium">medium</option>
                <option value="hard">hard</option>
              </select>
            </Field>
          </div>
          {error && (
            <div role="alert" className="alert">
              <p>{error}</p>
              {problems.length > 0 && (
                <ul>
                  {problems.map((problem) => (
                    <li key={problem}>{problem}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <div className="actions">
            <button type="button" disabled={!canGenerate} onClick={() => void generate()}>
              Generate patient
            </button>
            <button type="button" className="secondary" onClick={writeMyself}>
              Write a patient myself
            </button>
          </div>
        </section>
      )}

      {stage === 'generating' && (
        <section className="editor-section generating" aria-live="polite">
          <h2>Writing the patient…</h2>
          <p className="muted">
            The AI is writing the medical story, the personality and the checklist. This usually takes 15 to 45 seconds.
          </p>
          <p className="timer-line">{seconds} s</p>
          <button type="button" className="secondary" onClick={cancelGenerate}>
            Cancel
          </button>
        </section>
      )}

      {stage === 'review' && data && (
        <>
          <div className="notice">
            <strong>Check this patient before saving.</strong>{' '}
            {notice || 'A teacher is responsible for the medical accuracy of every case.'} You can change everything below.
          </div>
          {(error || problems.length > 0) && (
            <div role="alert" className="alert">
              {error && <p>{error}</p>}
              {problems.length > 0 && (
                <>
                  <p>Fix these before saving:</p>
                  <ul>
                    {problems.map((problem) => (
                      <li key={problem}>{problem}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
          {jsonText === null ? (
            <CaseEditor data={data} onChange={setData} />
          ) : (
            <section className="editor-section">
              <h2>Edit as JSON</h2>
              <p className="muted">Full control over every field. The patient id is chosen by the server.</p>
              <textarea
                className="json"
                rows={26}
                spellCheck={false}
                value={jsonText}
                onChange={(e) => setJsonText(e.target.value)}
              />
              {jsonError && (
                <p role="alert" className="alert">
                  {jsonError}
                </p>
              )}
              <div className="actions">
                <button type="button" onClick={applyJson}>
                  Apply and go back to the form
                </button>
                <button type="button" className="secondary" onClick={() => setJsonText(null)}>
                  Discard JSON changes
                </button>
              </div>
            </section>
          )}
          <div className="actions sticky">
            <button type="button" disabled={saving || jsonText !== null} onClick={() => void save()}>
              {saving ? 'Saving…' : 'Save patient'}
            </button>
            {jsonText === null && (
              <button type="button" className="secondary" onClick={openJson}>
                Edit as JSON
              </button>
            )}
            <button type="button" className="secondary" onClick={createAnother}>
              Start over
            </button>
          </div>
        </>
      )}

      {stage === 'saved' && saved && (
        <section className="editor-section saved">
          <h2>Patient saved</h2>
          <div className="identity">
            <PatientPortrait patientId={saved.patient_id} name={saved.public_card.display_name} />
            <div>
              <h2>{saved.public_card.display_name}</h2>
              <p className="muted">
                {saved.public_card.age}, {saved.public_card.sex} · {saved.public_card.setting}
              </p>
            </div>
          </div>
          <p className="complaint">{saved.public_card.presenting_complaint}</p>
          <p className="muted">
            This patient has no drawn avatar, so the call shows a generic picture. The voice, personality and story
            work as for every other patient.
          </p>
          <ModePicker mode={mode} onModeChange={onModeChange} />
          <div className="actions">
            <button type="button" onClick={() => onStart(saved)}>
              Talk to this patient
            </button>
            <button type="button" className="secondary" onClick={createAnother}>
              Create another patient
            </button>
            <button type="button" className="secondary" onClick={onBack}>
              Back to patients
            </button>
          </div>
        </section>
      )}
    </main>
  )
}
