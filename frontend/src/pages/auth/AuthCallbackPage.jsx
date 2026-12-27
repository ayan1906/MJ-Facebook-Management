import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react'
import AuthLayout from '../../components/AuthLayout'
import { useAuth } from '../../hooks/useAuth'
import { formatAuthError } from '../../lib/authRedirect'
import { supabase } from '../../lib/supabase'

function parseAuthParams() {
  const searchParams = new URLSearchParams(window.location.search)
  const hashRaw = window.location.hash.startsWith('#')
    ? window.location.hash.slice(1)
    : window.location.hash
  const hashParams = new URLSearchParams(hashRaw)

  return {
    code: searchParams.get('code'),
    error: searchParams.get('error') || hashParams.get('error'),
    errorCode: searchParams.get('error_code') || hashParams.get('error_code'),
    errorDescription:
      searchParams.get('error_description') || hashParams.get('error_description'),
    type: searchParams.get('type') || hashParams.get('type'),
  }
}

export default function AuthCallbackPage() {
  const navigate = useNavigate()
  const { refreshProfile } = useAuth()
  const handledRef = useRef(false)
  const [status, setStatus] = useState('verifying') // 'verifying' | 'success' | 'error'
  const [message, setMessage] = useState('Verifying your email confirmation link...')

  useEffect(() => {
    if (handledRef.current) return
    handledRef.current = true

    async function runCallback() {
      if (!supabase) {
        setStatus('error')
        setMessage('Authentication service is not configured.')
        return
      }

      const { code, error, errorCode, errorDescription, type } = parseAuthParams()

      if (error || errorCode) {
        const formatted = formatAuthError(
          {
            code: errorCode || error,
            message: errorDescription || error,
          },
          'This confirmation link is invalid or has expired. Please request a new one.',
        )
        setStatus('error')
        setMessage(formatted.message)
        return
      }

      try {
        let activeSession = null

        if (code) {
          const { data, error: exchangeErr } = await supabase.auth.exchangeCodeForSession(code)
          if (exchangeErr) throw exchangeErr
          activeSession = data?.session || null
        } else {
          // Implicit flow (#access_token=...) or already processed session.
          const { data, error: sessionErr } = await supabase.auth.getSession()
          if (sessionErr) throw sessionErr
          activeSession = data?.session || null
        }

        // Remove one-time confirmation params from the address bar immediately.
        if (window.location.search || window.location.hash) {
          window.history.replaceState({}, document.title, window.location.pathname)
        }

        if (!activeSession) {
          setStatus('success')
          setMessage('Email confirmed. Please sign in to access your workspace.')
          window.setTimeout(() => navigate('/login', { replace: true }), 1800)
          return
        }

        if (type === 'recovery') {
          navigate('/reset-password', { replace: true })
          return
        }

        const profile = await refreshProfile?.()
        const role = profile?.user?.role
        setStatus('success')
        setMessage('Email confirmed. Redirecting to your dashboard...')
        window.setTimeout(() => {
          navigate(role === 'super_admin' ? '/admin' : '/dashboard', { replace: true })
        }, 900)
      } catch (err) {
        const formatted = formatAuthError(
          err,
          'This confirmation link is invalid or has expired. Please sign in or request a new link.',
        )
        setStatus('error')
        setMessage(formatted.message)
      }
    }

    runCallback()
  }, [navigate, refreshProfile])

  return (
    <AuthLayout
      title="Email confirmation"
      subtitle="Completing your MJ Management sign-in securely."
    >
      {status === 'verifying' && (
        <div
          className="flex items-center justify-center gap-2.5 rounded-xl border px-4 py-5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-subtle)',
            color: 'var(--text-secondary)',
          }}
        >
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          <span>{message}</span>
        </div>
      )}

      {status === 'success' && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border px-4 py-4 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{message}</span>
        </div>
      )}

      {status === 'error' && (
        <div className="space-y-4">
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl px-4 py-3.5 text-xs font-medium"
            style={{
              backgroundColor: 'var(--bg-offwhite)',
              color: 'var(--text-on-offwhite)',
            }}
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{message}</span>
          </div>
          <div className="flex flex-wrap justify-center gap-2">
            <Link
              to="/login"
              className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium"
            >
              Go to sign in
            </Link>
            <Link
              to="/register"
              className="mj-btn-secondary rounded-lg px-4 py-2 text-xs font-medium"
            >
              Create account
            </Link>
          </div>
        </div>
      )}
    </AuthLayout>
  )
}
