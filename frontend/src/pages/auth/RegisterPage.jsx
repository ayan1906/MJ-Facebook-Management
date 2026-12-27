import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { Eye, EyeOff, Loader2 } from 'lucide-react'
import AuthLayout from '../../components/AuthLayout'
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
    <AuthLayout
      title="Create your MJ account"
      subtitle="Set up your workspace for Facebook Page automation."
    >
      {!isConfigured && (
        <div
          className="mb-4 rounded-lg border px-3 py-2 text-xs"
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
          className="mb-4 rounded-lg px-3 py-2 text-xs font-medium"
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
          className="mb-4 rounded-lg border px-3 py-2 text-xs font-medium"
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
            Full Name
          </label>
          <input
            id="register-name"
            type="text"
            autoComplete="name"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder="Your name"
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label
            htmlFor="register-email"
            className="mb-1.5 block text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            Email
          </label>
          <input
            id="register-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
            required
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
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
            <input
              id="register-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 6 characters"
              minLength={6}
              required
              className="mj-input w-full rounded-lg py-2 pl-3 pr-9 text-sm"
            />
            <button
              type="button"
              onClick={() => setShowPassword((prev) => !prev)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              className="absolute right-2.5 top-2.5 cursor-pointer"
              style={{ color: 'var(--text-muted)' }}
            >
              {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
        </div>

        <motion.button
          type="submit"
          whileTap={{ scale: 0.98 }}
          disabled={submitting || cooldown > 0}
          className="mj-btn-primary flex w-full items-center justify-center gap-2 rounded-lg py-2 text-sm font-medium cursor-pointer disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          {submitting
            ? 'Creating account...'
            : cooldown > 0
              ? `Please wait ${cooldown}s...`
              : 'Create account'}
        </motion.button>
      </form>

      <p className="mt-5 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
        Already have an account?{' '}
        <Link
          to="/login"
          className="font-medium hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          Sign in
        </Link>
      </p>
    </AuthLayout>
  )
}
