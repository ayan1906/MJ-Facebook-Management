import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowRight, Eye, EyeOff, Loader2, Lock, Mail } from 'lucide-react'
import { useAuth } from '../../hooks/useAuth'
import { formatAuthError } from '../../lib/authRedirect'

export default function LoginPage() {
  const { login, resendConfirmationEmail, isConfigured } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const from = location.state?.from?.pathname || '/'
  const inFlightRef = useRef(false)

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [resending, setResending] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [needsConfirm, setNeedsConfirm] = useState(false)
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (cooldown <= 0) return undefined
    const timer = window.setInterval(() => {
      setCooldown((prev) => (prev <= 1 ? 0 : prev - 1))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [cooldown])

  async function handleSubmit(e) {
    e.preventDefault()
    if (inFlightRef.current || cooldown > 0) return
    setError('')
    setNotice('')
    setNeedsConfirm(false)

    const trimmedEmail = email.trim()
    if (!trimmedEmail || !password) {
      setError('Please enter your email and password.')
      return
    }

    inFlightRef.current = true
    setSubmitting(true)
    try {
      const result = await login(trimmedEmail, password)
      const role = result?.profile?.user?.role
      if (role === 'super_admin') {
        const target = from.startsWith('/admin') ? from : '/admin'
        navigate(target, { replace: true })
      } else {
        const target = from.startsWith('/admin') || from === '/' ? '/dashboard' : from
        navigate(target, { replace: true })
      }
    } catch (err) {
      const formatted = formatAuthError(
        err,
        'Unable to sign in. Please check your credentials.',
      )
      setError(formatted.message)
      setNeedsConfirm(formatted.isEmailNotConfirmed)
      if (formatted.isRateLimit && formatted.retryAfterSeconds > 0) {
        setCooldown(formatted.retryAfterSeconds)
      }
    } finally {
      inFlightRef.current = false
      setSubmitting(false)
    }
  }

  async function handleResendConfirmation() {
    if (resending || cooldown > 0) return
    const trimmedEmail = email.trim()
    if (!trimmedEmail) {
      setError('Enter your email address first to resend the confirmation link.')
      return
    }
    setResending(true)
    setError('')
    setNotice('')
    try {
      await resendConfirmationEmail(trimmedEmail)
      setNotice('Confirmation email sent. Check your inbox (and spam folder) and open the latest link.')
      setCooldown(60)
    } catch (err) {
      const formatted = formatAuthError(err, 'Unable to resend confirmation email right now.')
      setError(formatted.message)
      if (formatted.isRateLimit && formatted.retryAfterSeconds > 0) {
        setCooldown(formatted.retryAfterSeconds)
      }
    } finally {
      setResending(false)
    }
  }

  return (
    <div>
      <div className="mb-7">
        <p
          className="mb-2 text-[11px] font-medium"
          style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
        >
          Sign in
        </p>
        <h1
          className="text-xl font-medium tracking-tight sm:text-2xl"
          style={{ color: 'var(--text-primary)' }}
        >
          Sign in to MJ
        </h1>
        <p
          className="mt-1.5 text-[13px] leading-relaxed"
          style={{ color: 'var(--text-secondary)' }}
        >
          Enter your email and password to open your workspace
        </p>
      </div>

      {!isConfigured && (
        <div
          className="mb-4 rounded-lg border px-3 py-2.5 text-xs"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-secondary)',
          }}
        >
          Authentication service is not configured yet.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mb-4 space-y-2 rounded-lg px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <p>{error}</p>
          {needsConfirm && (
            <button
              type="button"
              disabled={resending || cooldown > 0}
              onClick={handleResendConfirmation}
              className="cursor-pointer rounded border border-current px-3 py-1.5 text-[11px] font-medium transition-opacity disabled:opacity-60"
            >
              {resending
                ? 'Sending...'
                : cooldown > 0
                  ? `Resend available in ${cooldown}s`
                  : 'Resend confirmation email'}
            </button>
          )}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="mb-4 rounded-lg border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          {notice}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="login-email"
            className="mb-1.5 block text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            Email address
          </label>
          <div className="relative">
            <Mail
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2"
              strokeWidth={1.5}
              style={{ color: 'var(--text-muted)' }}
              aria-hidden="true"
            />
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              required
              className="mj-input h-11 w-full rounded-lg pl-9 pr-3 text-base sm:text-sm"
            />
          </div>
        </div>

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <label
              htmlFor="login-password"
              className="block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Password
            </label>
            <Link
              to="/forgot-password"
              className="text-xs font-medium transition-colors hover:underline"
              style={{ color: 'var(--text-muted)' }}
            >
              Forgot password?
            </Link>
          </div>
          <div className="relative">
            <Lock
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2"
              strokeWidth={1.5}
              style={{ color: 'var(--text-muted)' }}
              aria-hidden="true"
            />
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password"
              required
              className="mj-input h-11 w-full rounded-lg pl-9 pr-11 text-base sm:text-sm"
            />
            <button
              type="button"
              onClick={() => setShowPassword((prev) => !prev)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              className="absolute right-0.5 top-1/2 flex h-10 w-10 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md transition-colors hover:opacity-80"
              style={{ color: 'var(--text-muted)' }}
            >
              {showPassword ? (
                <EyeOff className="h-4 w-4" strokeWidth={1.5} />
              ) : (
                <Eye className="h-4 w-4" strokeWidth={1.5} />
              )}
            </button>
          </div>
        </div>

        <motion.button
          type="submit"
          whileTap={{ scale: 0.99 }}
          disabled={submitting || cooldown > 0}
          className="mj-btn-primary mt-2 flex h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-lg text-sm font-medium disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.5} />}
          <span>
            {submitting
              ? 'Signing in...'
              : cooldown > 0
                ? `Please wait ${cooldown}s`
                : 'Sign in'}
          </span>
          {!submitting && cooldown <= 0 && (
            <ArrowRight className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
          )}
        </motion.button>
      </form>

      <div
        className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t pt-5 text-xs"
        style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
      >
        <span>Don&apos;t have an account?</span>
        <Link
          to="/register"
          className="font-medium transition-colors hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          Create account
        </Link>
      </div>
    </div>
  )
}
