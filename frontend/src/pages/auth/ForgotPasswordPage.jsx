import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { Loader2 } from 'lucide-react'
import AuthLayout from '../../components/AuthLayout'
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
    <AuthLayout
      title="Reset your password"
      subtitle="We will send a password reset link to your email."
    >
      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg px-3 py-2 text-xs font-medium"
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
          className="mb-4 rounded-lg border px-3 py-2 text-xs font-medium"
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
            Email
          </label>
          <input
            id="forgot-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
            required
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
        </div>

        <motion.button
          type="submit"
          whileTap={{ scale: 0.98 }}
          disabled={submitting || cooldown > 0}
          className="mj-btn-primary flex w-full items-center justify-center gap-2 rounded-lg py-2 text-sm font-medium cursor-pointer disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          {submitting
            ? 'Sending link...'
            : cooldown > 0
              ? `Please wait ${cooldown}s...`
              : 'Send reset link'}
        </motion.button>
      </form>

      <p className="mt-5 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
        Remembered your password?{' '}
        <Link
          to="/login"
          className="font-medium hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          Back to sign in
        </Link>
      </p>
    </AuthLayout>
  )
}
