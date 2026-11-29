import type { SessionMode } from '../protocol'

const MODES: { value: SessionMode; label: string }[] = [
  { value: 'voice', label: 'Voice' },
  { value: 'text', label: 'Text' },
]

interface Props {
  mode: SessionMode
  onModeChange: (mode: SessionMode) => void
}

export function ModePicker({ mode, onModeChange }: Props) {
  return (
    <fieldset className="mode-picker">
      <legend>Consultation mode</legend>
      {MODES.map(({ value, label }) => (
        <label key={value}>
          <input type="radio" name="mode" checked={mode === value} onChange={() => onModeChange(value)} />
          {label}
        </label>
      ))}
    </fieldset>
  )
}
