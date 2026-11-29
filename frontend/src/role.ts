import { useState } from 'react'

// Which view is shown. There is no login: this changes the screen only and protects nothing.
export type Role = 'student' | 'teacher'

const KEY = 'medvox.role'

function storedRole(): Role {
  try {
    return localStorage.getItem(KEY) === 'teacher' ? 'teacher' : 'student'
  } catch {
    return 'student'
  }
}

export function useRole() {
  const [role, setRole] = useState<Role>(storedRole)

  function changeRole(next: Role) {
    setRole(next)
    try {
      localStorage.setItem(KEY, next)
    } catch {
      // Remembering the view is only a convenience.
    }
  }

  return [role, changeRole] as const
}
