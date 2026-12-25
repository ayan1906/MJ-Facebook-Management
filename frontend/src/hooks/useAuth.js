import { createContext, useContext } from 'react'

export const AuthContext = createContext({
  user: null,
  session: null,
  appUser: null,
  workspace: null,
  loading: true,
  isAuthenticated: false,
  isConfigured: false,
  login: async () => ({}),
  register: async () => ({}),
  logout: async () => {},
  forgotPassword: async () => ({}),
  resetPassword: async () => ({}),
})

export function useAuth() {
  return useContext(AuthContext)
}
