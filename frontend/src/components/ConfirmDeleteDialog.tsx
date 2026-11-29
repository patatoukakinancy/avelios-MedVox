import { useLayoutEffect, useRef, useState } from 'react'

interface Props {
  name: string
  onCancel: () => void
  // Resolves once the patient is gone; the parent then removes this dialog.
  onDelete: () => Promise<void>
}

// Asks before a patient is deleted. A native modal dialog keeps the focus inside and the page behind it inert.
export function ConfirmDeleteDialog({ name, onCancel, onDelete }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')

  // A layout effect: it closes the dialog while it is still on the page, so the focus goes back to where it was.
  useLayoutEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])

  async function confirm() {
    setDeleting(true)
    setError('')
    try {
      await onDelete()
    } catch (caught) {
      console.error(caught)
      setError('The patient could not be deleted. Please try again.')
      setDeleting(false)
    }
  }

  return (
    <dialog
      ref={ref}
      className="confirm"
      aria-labelledby="confirm-title"
      aria-describedby="confirm-text"
      // Escape cancels, except while the request is running.
      onCancel={(event) => {
        event.preventDefault()
        if (!deleting) onCancel()
      }}
      // Some browsers close the dialog on a second Escape whatever onCancel says.
      onClose={() => {
        if (!ref.current?.open) onCancel()
      }}
    >
      <h2 id="confirm-title">Delete {name}?</h2>
      <p id="confirm-text">This permanently deletes this patient. This cannot be undone.</p>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {/* Cancel comes first, so that it has the focus when the dialog opens. */}
      <div className="confirm-actions">
        <button type="button" className="secondary" disabled={deleting} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="danger-solid" disabled={deleting} onClick={() => void confirm()}>
          {deleting ? 'Deleting…' : 'Delete patient'}
        </button>
      </div>
    </dialog>
  )
}
