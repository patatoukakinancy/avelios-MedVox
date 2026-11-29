import { useState, type ReactNode } from 'react'

interface FieldProps {
  label: string
  hint?: string
  children: ReactNode
}

export function Field({ label, hint, children }: FieldProps) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}

interface TextInputProps {
  label: string
  value: string
  onChange: (value: string) => void
  hint?: string
  maxLength?: number
}

export function TextInput({ label, value, onChange, hint, maxLength }: TextInputProps) {
  return (
    <Field label={label} hint={hint}>
      <input type="text" value={value} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

interface TextAreaProps {
  label: string
  value: string
  onChange: (value: string) => void
  hint?: string
  rows?: number
}

export function TextArea({ label, value, onChange, hint, rows = 3 }: TextAreaProps) {
  return (
    <Field label={label} hint={hint}>
      <textarea rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

interface NumberInputProps {
  label: string
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
}

export function NumberInput({ label, value, onChange, min, max }: NumberInputProps) {
  return (
    <Field label={label}>
      <input
        type="number"
        value={Number.isFinite(value) ? value : ''}
        min={min}
        max={max}
        onChange={(e) => onChange(e.target.value === '' ? Number.NaN : Number(e.target.value))}
      />
    </Field>
  )
}

interface SelectInputProps<T extends string> {
  label: string
  value: T | undefined
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
  hint?: string
}

export function SelectInput<T extends string>({ label, value, options, onChange, hint }: SelectInputProps<T>) {
  return (
    <Field label={label} hint={hint}>
      <select value={value ?? ''} onChange={(e) => onChange(e.target.value as T)}>
        {value === undefined && <option value="" />}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  )
}

interface ListInputProps {
  label: string
  value: string[]
  onChange: (value: string[]) => void
  parse: (text: string) => string[]
  hint?: string
  rows?: number
}

// A text box that holds a list. It keeps its own text, so that a half-typed line or a blank line is not lost,
// and takes the text from the list again when the list was changed from outside (another fact, a JSON edit).
export function ListInput({ label, value, onChange, parse, hint, rows = 3 }: ListInputProps) {
  const [text, setText] = useState(() => value.join('\n'))
  if (parse(text).join('\n') !== value.join('\n')) setText(value.join('\n'))
  return (
    <Field label={label} hint={hint}>
      <textarea
        rows={rows}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          onChange(parse(e.target.value))
        }}
      />
    </Field>
  )
}
