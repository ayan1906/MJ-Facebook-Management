import { useCallback, useEffect, useRef, useState } from 'react'
import { AuthContext } from '../hooks/useAuth'
import { queryClient } from '../lib/queryClient'
import { isSupabaseConfigured, supabase } from '../lib/supabase'
import apiClient from '../services/api'

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [user, setUser] = useState(null)
  const [appUser, setAppUser] = useState(null)
  const [workspace, setWorkspace] = useState(null)
  const [loading, setLoading] = useState(isSupabaseConfigured)
  const syncedUserIdRef = useRef(null)

  const syncBackendProfile = useCallback(async (activeSession) => {
    if (!activeSession?.access_token) {
      syncedUserIdRef.current = null
      setAppUser(null)
      setWorkspace(null)
      return null
    }
    try {
      const { data } = await apiClient.get('/api/v1/auth/me', {
        headers: {
          Authorization: `Bearer ${activeSession.access_token}`,
        },
      })
      syncedUserIdRef.current = activeSession.user?.id || null
      setAppUser(data?.user || null)
      setWorkspace(data?.workspace || null)
      return data
    } catch {
      // Keep Supabase session active even if backend API is temporarily unreachable
      return null
    }
  }, [])

  useEffect(() => {
    if (!isSupabaseConfigured || !supabase) {
      return undefined
    }

    let mounted = true

    supabase.auth.getSession().then(async ({ data: { session: initialSession } }) => {
      if (!mounted) return
      setSession(initialSession)
      setUser(initialSession?.user || null)
      if (initialSession) {
        await syncBackendProfile(initialSession)
      }
      if (mounted) setLoading(false)
    })

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange(async (_event, nextSession) => {
      if (!mounted) return
      setSession(nextSession)
      setUser(nextSession?.user || null)
      if (nextSession) {
        if (syncedUserIdRef.current && syncedUserIdRef.current !== nextSession.user?.id) {
          queryClient.clear()
        }
        if (syncedUserIdRef.current !== nextSession.user?.id) {
          await syncBackendProfile(nextSession)
        }
      } else {
        syncedUserIdRef.current = null
        queryClient.clear()
        setAppUser(null)
        setWorkspace(null)
      }
      setLoading(false)
    })

    return () => {
      mounted = false
      subscription.unsubscribe()
    }
  }, [syncBackendProfile])

  async function login(email, password) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const { data, error } = await supabase.auth.signInWithPassword({ email, password })
    if (error) throw error
    let profile = null
    if (data?.session) {
      profile = await syncBackendProfile(data.session)
    }
    return { ...data, profile }
  }

  async function register({ email, password, fullName }) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: {
        data: {
          full_name: fullName || '',
        },
      },
    })
    if (error) throw error
    if (data?.session) {
      await syncBackendProfile(data.session)
    }
    return data
  }

  async function logout() {
    if (supabase) {
      await supabase.auth.signOut()
    }
    syncedUserIdRef.current = null
    queryClient.clear()
    setSession(null)
    setUser(null)
    setAppUser(null)
    setWorkspace(null)
  }

  async function forgotPassword(email) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const redirectTo = `${window.location.origin}/reset-password`
    const { error } = await supabase.auth.resetPasswordForEmail(email, { redirectTo })
    if (error) throw error
  }

  async function resetPassword(newPassword) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const { data, error } = await supabase.auth.updateUser({ password: newPassword })
    if (error) throw error
    return data
  }

  async function updateProfile(payload) {
    const { data } = await apiClient.patch('/api/v1/auth/me', payload)
    if (data?.user) setAppUser(data.user)
    if (data?.workspace) setWorkspace(data.workspace)
    return data
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        session,
        appUser,
        workspace,
        loading,
        isAuthenticated: Boolean(session && user),
        isConfigured: isSupabaseConfigured,
        login,
        register,
        logout,
        forgotPassword,
        resetPassword,
        updateProfile,
        refreshProfile: () => syncBackendProfile(session),
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
