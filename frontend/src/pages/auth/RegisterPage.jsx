import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowRight, Eye, EyeOff, Loader2, Lock, Mail, User } from 'lucide-react'
import { useAuth } from '../../hooks/useAuth'
import { formatAuthError } from '../../lib/authRedirect'

export default function RegisterPage() {
  const { register, isConfigured } = useAuth()
  const navigate = useNavigate()
  const inFlightRef = useRef(false)

  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [successMessage, setSuccessMessage] = useState('')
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
    setSuccessMessage('')

    const trimmedEmail = email.trim()
    if (!trimmedEmail || password.length < 6) {
      setError('Enter a valid email and a password of at least 6 characters.')
      return
    }

    inFlightRef.current = true
    setSubmitting(true)
    try {
      const data = await register({
        email: trimmedEmail,
        password,
        fullName: fullName.trim(),
      })
      if (data?.session) {
        navigate('/', { replace: true })
      } else {
        setSuccessMessage(
          'Account created. Please check your email (including spam) and click the confirmation link before signing in.',
        )
        setCooldown(60)
      }
    } catch (err) {
      const formatted = formatAuthError(
        err,
        'Unable to create account. Please try again.',
      )
      setError(formatted.message)
      if (formatted.isRateLimit && formatted.retryAfterSeconds > 0) {
        setCooldown(formatted.retryAfterSeconds)
      }
    } finally {
      inFlightRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <div>
      <div className="mb-7">
        <p
          className="mb-2 text-[11px] font-medium"
          style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
        >
          New workspace
        </p>
        <h1
          className="text-xl font-medium tracking-tight sm:text-2xl"
          style={{ color: 'var(--text-primary)' }}
        >
          Create your account
        </h1>
        <p
          className="mt-1.5 text-[13px] leading-relaxed"
          style={{ color: 'var(--text-secondary)' }}
        >
          Set up your workspace for Facebook Page management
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
          className="mb-4 rounded-lg px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          {error}
        </div>
      )}

      {successMessage && (
        <div
          role="status"
          className="mb-4 rounded-lg border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          {successMessage}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="register-name"
            className="mb-1.5 block text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            Full name
          </label>
          <div className="relative">
            <User
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2"
              strokeWidth={1.5}
              style={{ color: 'var(--text-muted)' }}
              aria-hidden="true"
            />
            <input
              id="register-name"
              type="text"
              autoComplete="name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Your name"
              className="mj-input h-11 w-full rounded-lg pl-9 pr-3 text-base sm:text-sm"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="register-email"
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
              id="register-email"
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
          <label
            htmlFor="register-password"
            className="mb-1.5 block text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            Password
          </label>
          <div className="relative">
            <Lock
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2"
              strokeWidth={1.5}
              style={{ color: 'var(--text-muted)' }}
              aria-hidden="true"
            />
            <input
              id="register-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 6 characters"
              minLength={6}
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
          <p className="mt-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
            Use at least 6 characters for your account password
          </p>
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
              ? 'Creating account...'
              : cooldown > 0
                ? `Please wait ${cooldown}s`
                : 'Create account'}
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
        <span>Already have an account?</span>
        <Link
          to="/login"
          className="font-medium transition-colors hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          Sign in
        </Link>
      </div>
    </div>
  )
}
