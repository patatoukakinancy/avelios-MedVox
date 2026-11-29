import type { ViewRole } from '../role'

interface Props {
  role: ViewRole
  onRoleChange: (role: ViewRole) => void
}

// A pill-shaped switch with the current role written inside it.
export function RoleToggle({ role, onRoleChange }: Props) {
  const teacher = role === 'teacher'
  return (
    <button
      type="button"
      role="switch"
      aria-checked={teacher}
      aria-label="Teacher view"
      className="role-toggle"
      onClick={() => onRoleChange(teacher ? 'student' : 'teacher')}
    >
      <span className="role-knob" aria-hidden="true" />
      <span className="role-name" aria-hidden="true">
        {teacher ? 'Teacher' : 'Student'}
      </span>
    </button>
  )
}
