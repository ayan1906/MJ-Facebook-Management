import { useCallback, useEffect, useRef, useState } from 'react'
import { AuthContext } from '../hooks/useAuth'
import {
  getEmailConfirmationRedirectUrl,
  getPasswordResetRedirectUrl,
} from '../lib/authRedirect'
import { queryClient } from '../lib/queryClient'
import { isSupabaseConfigured, supabase } from '../lib/supabase'
import apiClient, { setOnAuthInvalidHandler } from '../services/api'

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [user, setUser] = useState(null)
  const [appUser, setAppUser] = useState(null)
  const [workspace, setWorkspace] = useState(null)
  const [loading, setLoading] = useState(isSupabaseConfigured)
  const syncedUserIdRef = useRef(null)
  const syncedProfileRef = useRef(null)
  const syncInFlightRef = useRef(null)

  const clearLocalAuth = useCallback(() => {
    syncedUserIdRef.current = null
    syncedProfileRef.current = null
    syncInFlightRef.current = null
    queryClient.clear()
    setSession(null)
    setUser(null)
    setAppUser(null)
    setWorkspace(null)
  }, [])

  const syncBackendProfile = useCallback(async (activeSession, { force = false } = {}) => {
    if (!activeSession?.access_token) {
      syncedUserIdRef.current = null
      syncedProfileRef.current = null
      setAppUser(null)
      setWorkspace(null)
      return null
    }
    const targetUserId = activeSession.user?.id || null
    if (
      !force &&
      targetUserId &&
      syncedUserIdRef.current === targetUserId &&
      syncedProfileRef.current
    ) {
      return syncedProfileRef.current
    }
    if (!force && syncInFlightRef.current?.userId === targetUserId) {
      return syncInFlightRef.current.promise
    }

    const promise = apiClient
      .get('/api/v1/auth/me', {
        headers: {
          Authorization: `Bearer ${activeSession.access_token}`,
        },
      })
      .then(({ data }) => {
        if (syncInFlightRef.current?.promise !== promise) {
          return data
        }
        syncedUserIdRef.current = targetUserId
        syncedProfileRef.current = data || null
        setAppUser(data?.user || null)
        setWorkspace(data?.workspace || null)
        return data
      })
      .catch(() => null)
      .finally(() => {
        if (syncInFlightRef.current?.promise === promise) {
          syncInFlightRef.current = null
        }
      })

    syncInFlightRef.current = { userId: targetUserId, promise }
    return promise
  }, [])

  useEffect(() => {
    if (!isSupabaseConfigured || !supabase) {
      return undefined
    }

    let mounted = true

    setOnAuthInvalidHandler(() => {
      if (!mounted) return
      supabase.auth.signOut().catch(() => {})
      clearLocalAuth()
    })

    supabase.auth.getSession().then(async ({ data: { session: initialSession } }) => {
      if (!mounted) return
      setSession(initialSession)
      setUser(initialSession?.user || null)
      if (initialSession && syncedUserIdRef.current !== initialSession.user?.id) {
        await syncBackendProfile(initialSession)
      }
      if (mounted) setLoading(false)
    })

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange(async (event, nextSession) => {
      if (!mounted) return
      setSession(nextSession)
      setUser(nextSession?.user || null)
      if (nextSession) {
        if (syncedUserIdRef.current && syncedUserIdRef.current !== nextSession.user?.id) {
          queryClient.clear()
        }
        // Only sync on new user identity (skip redundant TOKEN_REFRESHED / INITIAL_SESSION calls).
        if (
          event !== 'TOKEN_REFRESHED' &&
          syncedUserIdRef.current !== nextSession.user?.id
        ) {
          await syncBackendProfile(nextSession)
        }
      } else {
        clearLocalAuth()
      }
      setLoading(false)
    })

    return () => {
      mounted = false
      setOnAuthInvalidHandler(null)
      subscription.unsubscribe()
    }
  }, [clearLocalAuth, syncBackendProfile])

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
        emailRedirectTo: getEmailConfirmationRedirectUrl(),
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

  async function resendConfirmationEmail(email) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const { error } = await supabase.auth.resend({
      type: 'signup',
      email,
      options: {
        emailRedirectTo: getEmailConfirmationRedirectUrl(),
      },
    })
    if (error) throw error
  }

  async function logout() {
    if (supabase) {
      await supabase.auth.signOut().catch(() => {})
    }
    clearLocalAuth()
  }

  async function forgotPassword(email) {
    if (!supabase) {
      throw new Error('Authentication service is not configured.')
    }
    const { error } = await supabase.auth.resetPasswordForEmail(email, {
      redirectTo: getPasswordResetRedirectUrl(),
    })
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
    if (data && session?.user?.id) {
      syncedUserIdRef.current = session.user.id
      syncedProfileRef.current = data
    }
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
        resendConfirmationEmail,
        logout,
        forgotPassword,
        resetPassword,
        updateProfile,
        refreshProfile: () => syncBackendProfile(session, { force: true }),
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
