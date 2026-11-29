interface Props {
  onClick: () => void
}

// Every way back to the patient list looks the same: an arrow, then the words.
export function BackButton({ onClick }: Props) {
  return (
    <button type="button" className="secondary back" onClick={onClick}>
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
        <path d="M13.5 8h-11M7 3.5 2.5 8 7 12.5" />
      </svg>
      Back to patients
    </button>
  )
}
