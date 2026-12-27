export const CANONICAL_PUBLIC_APP_URL = 'https://mjfacebookmanagemet.vercel.app'

function normalizeOrigin(url) {
  return String(url || '')
    .trim()
    .replace(/\/+$/, '')
}

/**
 * Resolve the PUBLIC production frontend origin for email confirmation and
 * password reset redirects. Never sends customers to a Vercel-protected
 * preview/team deployment URL (*-projects.vercel.app).
 */
export function getPublicAppUrl() {
  const configured = normalizeOrigin(import.meta.env.VITE_PUBLIC_APP_URL)
  if (configured) {
    return configured
  }

  if (typeof window === 'undefined') {
    return CANONICAL_PUBLIC_APP_URL
  }

  const { hostname, origin } = window.location
  const host = (hostname || '').toLowerCase()

  if (host === 'localhost' || host === '127.0.0.1') {
    return normalizeOrigin(origin)
  }

  // Force canonical public domain when triggered from any Vercel preview/team URL.
  if (host.endsWith('.vercel.app') && host !== 'mjfacebookmanagemet.vercel.app') {
    return CANONICAL_PUBLIC_APP_URL
  }

  return normalizeOrigin(origin) || CANONICAL_PUBLIC_APP_URL
}

export function getEmailConfirmationRedirectUrl() {
  return `${getPublicAppUrl()}/auth/callback`
}

export function getPasswordResetRedirectUrl() {
  return `${getPublicAppUrl()}/reset-password`
}

/**
 * Convert Supabase Auth errors into safe, clear, customer-friendly messages
 * without exposing raw internal error payloads.
 */
export function formatAuthError(err, fallback = 'Authentication failed. Please try again.') {
  const status = Number(err?.status ?? err?.response?.status ?? 0)
  const code = String(err?.code || '').toLowerCase()
  const msg = String(err?.message || '').toLowerCase()

  const isEmailRateLimit =
    code.includes('over_email_send_rate_limit') ||
    msg.includes('email rate limit') ||
    msg.includes('rate limit exceeded')

  const isRateLimit =
    status === 429 ||
    isEmailRateLimit ||
    code.includes('rate_limit') ||
    msg.includes('too many requests') ||
    msg.includes('429')

  if (isEmailRateLimit) {
    return {
      message:
        'Email sending limit reached temporarily. Please wait a few minutes before requesting another confirmation or reset email.',
      isRateLimit: true,
      isEmailNotConfirmed: false,
      retryAfterSeconds: 60,
    }
  }

  if (isRateLimit) {
    return {
      message:
        'Too many attempts in a short time. Please wait 60 seconds and try again.',
      isRateLimit: true,
      isEmailNotConfirmed: false,
      retryAfterSeconds: 60,
    }
  }

  if (
    code.includes('email_not_confirmed') ||
    msg.includes('email not confirmed')
  ) {
    return {
      message:
        'Your email address has not been confirmed yet. Check your inbox or resend the confirmation email below.',
      isRateLimit: false,
      isEmailNotConfirmed: true,
      retryAfterSeconds: 0,
    }
  }

  if (
    code.includes('invalid_credentials') ||
    msg.includes('invalid login credentials')
  ) {
    return {
      message: 'Incorrect email or password. Please check your credentials and try again.',
      isRateLimit: false,
      isEmailNotConfirmed: false,
      retryAfterSeconds: 0,
    }
  }

  if (
    code.includes('otp_expired') ||
    msg.includes('expired') ||
    msg.includes('invalid or has expired')
  ) {
    return {
      message:
        'This confirmation or reset link has expired or is invalid. Please request a new one.',
      isRateLimit: false,
      isEmailNotConfirmed: false,
      retryAfterSeconds: 0,
    }
  }

  if (code.includes('user_already_exists') || msg.includes('already registered')) {
    return {
      message: 'An account with this email already exists. Try signing in instead.',
      isRateLimit: false,
      isEmailNotConfirmed: false,
      retryAfterSeconds: 0,
    }
  }

  return {
    message: err?.message || fallback,
    isRateLimit: false,
    isEmailNotConfirmed: false,
    retryAfterSeconds: 0,
  }
}
