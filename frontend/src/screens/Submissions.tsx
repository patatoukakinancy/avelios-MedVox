import { useEffect, useState, type SubmitEvent } from 'react'
import { listSubmissions, mediaUrl, mySubmissionIds, saveComment } from '../api/submissions'
import { BackButton } from '../components/BackButton'
import { formatClock, formatMegabytes } from '../format'
import type { Submission } from '../protocol'
import type { ViewRole } from '../role'
import { Field } from '../teacher/fields'

// The backend's limit (CONTRACT.md).
const MAX_COMMENT = 2000

const dateTime = (iso: string) => new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })

interface CommentProps {
  submission: Submission
  onSaved: (submission: Submission) => void
}

// The teacher writes or changes the comment.
function CommentForm({ submission, onSaved }: CommentProps) {
  const [draft, setDraft] = useState(submission.comment ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const changed = draft.trim() !== '' && draft.trim() !== submission.comment

  async function save(event: SubmitEvent) {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      const updated = await saveComment(submission.id, draft.trim())
      setDraft(updated.comment ?? '')
      onSaved(updated)
    } catch (caught) {
      console.warn('[submissions]', caught)
      setError(caught instanceof Error ? caught.message : 'Saving the comment failed.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="comment-form" onSubmit={(event) => void save(event)}>
      <Field label="Your comment">
        <textarea rows={3} maxLength={MAX_COMMENT} value={draft} onChange={(event) => setDraft(event.target.value)} />
      </Field>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <button type="submit" disabled={saving || !changed}>
        {saving ? 'Saving…' : 'Save comment'}
      </button>
    </form>
  )
}

interface Props {
  role: ViewRole
  onBack: () => void
}

// The teacher sees every recording sent and comments on it; the student sees their own and the comments.
export function Submissions({ role, onBack }: Props) {
  const teacher = role === 'teacher'
  // null while loading
  const [submissions, setSubmissions] = useState<Submission[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    listSubmissions()
      .then(setSubmissions)
      .catch((error) => {
        console.error(error)
        setFailed(true)
      })
  }, [])

  const mine = mySubmissionIds()
  const shown = teacher ? submissions : (submissions?.filter((s) => mine.has(s.id)) ?? null)

  function replace(updated: Submission) {
    setSubmissions((previous) => previous?.map((s) => (s.id === updated.id ? updated : s)) ?? null)
  }

  return (
    <main>
      <header className="intro split">
        <p className="brand">{teacher ? 'MedVox · Teacher' : 'MedVox · Student'}</p>
        <div>
          <h1>{teacher ? 'Student recordings' : 'My recordings and feedback'}</h1>
          <p className="muted">
            {teacher
              ? 'Watch or listen to what students sent, then leave a comment.'
              : 'Recordings you sent from this browser, with your teacher’s comments.'}
          </p>
        </div>
        <div className="intro-actions">
          <BackButton onClick={onBack} />
        </div>
      </header>
      {failed && (
        <p role="alert">Could not load the recordings. Check that the backend is running, then open this page again.</p>
      )}
      {!failed && shown === null && <p className="muted">Loading recordings…</p>}
      {shown?.length === 0 && (
        <p className="muted">
          {teacher
            ? 'No student has sent a recording yet.'
            : 'You have not sent any recording yet. After a voice consultation, press “Send to teacher” next to your recording.'}
        </p>
      )}
      <ul className="submissions">
        {shown?.map((submission) => (
          <li key={submission.id} className="card">
            <div className="submission-head">
              <div>
                <h2>{submission.patient_name}</h2>
                <p className="muted">
                  {teacher && `${submission.student_name ?? 'Name not given'} · `}
                  {dateTime(submission.created_at)} · {formatClock(submission.seconds)} ·{' '}
                  {formatMegabytes(submission.bytes)}
                </p>
              </div>
              <span className={`badge status ${submission.comment ? 'easy' : 'medium'}`}>
                {submission.comment ? 'Reviewed' : 'Awaiting comment'}
              </span>
            </div>
            {submission.kind === 'video' ? (
              <video controls preload="none" src={mediaUrl(submission.id)} />
            ) : (
              <audio controls preload="none" src={mediaUrl(submission.id)} />
            )}
            {teacher ? (
              <CommentForm submission={submission} onSaved={replace} />
            ) : submission.comment ? (
              <blockquote className="teacher-comment">
                <span className="speaker">Teacher’s comment</span>
                {submission.comment}
              </blockquote>
            ) : (
              <p className="muted">Waiting for your teacher’s comment.</p>
            )}
          </li>
        ))}
      </ul>
    </main>
  )
}
