import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowLeft, ArrowRight, Loader2, Mail } from 'lucide-react'
import { useAuth } from '../../hooks/useAuth'
import { formatAuthError } from '../../lib/authRedirect'

export default function ForgotPasswordPage() {
  const { forgotPassword } = useAuth()
  const inFlightRef = useRef(false)

  const [email, setEmail] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)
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
    setSent(false)

    const trimmedEmail = email.trim()
    if (!trimmedEmail) {
      setError('Please enter your email address.')
      return
    }

    inFlightRef.current = true
    setSubmitting(true)
    try {
      await forgotPassword(trimmedEmail)
      setSent(true)
      setCooldown(60)
    } catch (err) {
      const formatted = formatAuthError(err, 'Unable to send reset email.')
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
          Recovery
        </p>
        <h1
          className="text-xl font-medium tracking-tight sm:text-2xl"
          style={{ color: 'var(--text-primary)' }}
        >
          Reset your password
        </h1>
        <p
          className="mt-1.5 text-[13px] leading-relaxed"
          style={{ color: 'var(--text-secondary)' }}
        >
          We will email a password reset link to your registered address
        </p>
      </div>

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

      {sent && (
        <div
          role="status"
          className="mb-4 rounded-lg border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          If an account exists for {email.trim()}, a password reset link has been sent.
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="forgot-email"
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
              id="forgot-email"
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

        <motion.button
          type="submit"
          whileTap={{ scale: 0.99 }}
          disabled={submitting || cooldown > 0}
          className="mj-btn-primary mt-2 flex h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-lg text-sm font-medium disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.5} />}
          <span>
            {submitting
              ? 'Sending link...'
              : cooldown > 0
                ? `Please wait ${cooldown}s`
                : 'Send reset link'}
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
        <Link
          to="/login"
          className="inline-flex items-center gap-1.5 font-medium transition-colors hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
          Back to sign in
        </Link>
        <Link
          to="/register"
          className="transition-colors hover:underline"
          style={{ color: 'var(--text-secondary)' }}
        >
          Create account
        </Link>
      </div>
    </div>
  )
}
