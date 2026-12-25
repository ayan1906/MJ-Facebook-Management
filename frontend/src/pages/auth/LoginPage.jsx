import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { Eye, EyeOff, Loader2 } from 'lucide-react'
import AuthLayout from '../../components/AuthLayout'
import { useAuth } from '../../hooks/useAuth'

export default function LoginPage() {
  const { login, isConfigured } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const from = location.state?.from?.pathname || '/'

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')

    const trimmedEmail = email.trim()
    if (!trimmedEmail || !password) {
      setError('Please enter your email and password.')
      return
    }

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
      setError(err?.message || 'Unable to sign in. Please check your credentials.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title="Sign in to MJ"
      subtitle="Enter your email and password to access your workspace."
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
          className="mb-4 rounded-lg px-3 py-2 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="login-email"
            className="mb-1.5 block text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            Email
          </label>
          <input
            id="login-email"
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
              className="text-[11px] font-medium hover:underline"
              style={{ color: 'var(--text-muted)' }}
            >
              Forgot password?
            </Link>
          </div>
          <div className="relative">
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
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
          disabled={submitting}
          className="mj-btn-primary flex w-full items-center justify-center gap-2 rounded-lg py-2 text-sm font-medium cursor-pointer disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          {submitting ? 'Signing in...' : 'Sign in'}
        </motion.button>
      </form>

      <p className="mt-5 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
        Don&apos;t have an account?{' '}
        <Link
          to="/register"
          className="font-medium hover:underline"
          style={{ color: 'var(--text-primary)' }}
        >
          Create account
        </Link>
      </p>
    </AuthLayout>
  )
}
