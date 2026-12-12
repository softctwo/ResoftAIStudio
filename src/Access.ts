import { createContext, useContext } from 'react'

export type Session = {
  team: boolean
  member?: string
  name?: string
  role?: string
  admin?: boolean
  browser?: boolean
  label?: string
  permissions?: string[]
}
export const AccessContext = createContext<Session>({ team: false })
export function useAccess() {
  const session = useContext(AccessContext)
  return { ...session, can: (right: string) => !session.team || !!session.permissions?.includes(right) }
}
export function requireLogin() {
  window.dispatchEvent(new Event('regpilot-login'))
}
