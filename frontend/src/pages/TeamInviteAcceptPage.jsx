import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { AlertTriangle, ArrowRight, CheckCircle2, Loader2, ShieldCheck, Users } from 'lucide-react'
import LimitReachedModal from '../components/LimitReachedModal'
import MjLogo from '../components/MjLogo'
import { useAuth } from '../hooks/useAuth'
import { extractLimitError } from '../services/billingApi'
import { teamApi } from '../services/teamApi'

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

export default function TeamInviteAcceptPage() {
  const { isAuthenticated, loading, user } = useAuth()
  const [searchParams] = useSearchParams()
  const tokenFromUrl = searchParams.get('token') || ''

  const [tokenInput, setTokenInput] = useState(tokenFromUrl)
  const [errorMsg, setErrorMsg] = useState('')
  const [acceptedResult, setAcceptedResult] = useState(null)
  const [limitError, setLimitError] = useState(null)

  const acceptMutation = useMutation({
    mutationFn: (token) => teamApi.acceptInvitation(token),
    onSuccess: (res) => {
      setErrorMsg('')
      setAcceptedResult(res || { status: 'accepted' })
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setErrorMsg(
        formatApiError(
          err,
          'Unable to accept this invitation. It may be expired, revoked, already used, or meant for a different email address.',
        ),
      )
    },
  })

  function handleSubmit(e) {
    e.preventDefault()
    const clean = tokenInput.trim()
    if (!clean) {
      setErrorMsg('Invitation token is required.')
      return
    }
    setErrorMsg('')
    acceptMutation.mutate(clean)
  }

  return (
    <div
      className="flex min-h-screen items-center justify-center p-4"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <div className="mj-surface w-full max-w-md space-y-5 rounded-2xl p-6">
        <div className="flex items-center gap-2.5">
          <MjLogo size="sm" />
          <div>
            <h1 className="text-base font-semibold tracking-tight">Accept Team Invitation</h1>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Join a workspace on MJ Management
            </p>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 py-4 text-xs" style={{ color: 'var(--text-secondary)' }}>
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            <span>Checking session...</span>
          </div>
        ) : !isAuthenticated ? (
          <div className="space-y-4 text-xs">
            <div className="mj-surface-subtle space-y-2 rounded-xl p-4">
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Sign in required to accept
              </p>
              <p className="leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                For security, invitations can only be accepted by an authenticated MJ Management
                account matching the invited email address. After signing in, reopen this invite
                link to confirm joining.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/login"
                className="mj-btn-primary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium"
              >
                <span>Sign In</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
              <Link
                to="/register"
                className="mj-btn-secondary inline-flex flex-1 items-center justify-center rounded-lg px-4 py-2 text-xs font-medium"
              >
                Create Account
              </Link>
            </div>
          </div>
        ) : acceptedResult ? (
          <div className="space-y-4 text-xs">
            <div
              role="status"
              aria-live="polite"
              className="mj-surface-subtle space-y-2 rounded-xl p-4"
            >
              <div className="flex items-center gap-2 font-semibold" style={{ color: 'var(--text-primary)' }}>
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Invitation Accepted</span>
              </div>
              <p style={{ color: 'var(--text-secondary)' }}>
                You have joined the workspace
                {acceptedResult?.member?.role ? (
                  <>
                    {' '}
                    as <strong>{acceptedResult.member.role}</strong>
                  </>
                ) : null}
                .
                {acceptedResult?.workspace_id ? (
                  <span className="mt-1 block font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Workspace ID: {acceptedResult.workspace_id}
                  </span>
                ) : null}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/team-members"
                className="mj-btn-primary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium"
              >
                <Users className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Go to Team</span>
              </Link>
              <Link
                to="/dashboard"
                className="mj-btn-secondary inline-flex flex-1 items-center justify-center rounded-lg px-4 py-2 text-xs font-medium"
              >
                Dashboard
              </Link>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4 text-xs">
            <div className="mj-surface-subtle flex items-start gap-2.5 rounded-xl p-3">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div className="space-y-0.5">
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  Signed in as {user?.email || 'your account'}
                </p>
                <p style={{ color: 'var(--text-muted)' }}>
                  Accepting grants the invited workspace role. It never transfers Meta Page
                  ownership or verifies third-party Facebook profile URLs.
                </p>
              </div>
            </div>

            {errorMsg && (
              <div
                id="invite-accept-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2.5"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{errorMsg}</span>
              </div>
            )}

            <div>
              <label
                htmlFor="invite-token-input"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Invitation Token
              </label>
              <input
                id="invite-token-input"
                type="text"
                required
                aria-describedby={errorMsg ? 'invite-accept-error' : undefined}
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="Paste invitation token"
                className="mj-input w-full rounded-lg px-3 py-2 font-mono text-xs"
              />
            </div>

            <div className="flex items-center gap-2">
              <Link
                to="/dashboard"
                className="mj-btn-secondary inline-flex items-center justify-center rounded-lg px-3.5 py-2 text-xs font-medium"
              >
                Cancel
              </Link>
              <button
                type="submit"
                disabled={acceptMutation.isPending || !tokenInput.trim()}
                className="mj-btn-primary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                {acceptMutation.isPending && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                )}
                <span>{acceptMutation.isPending ? 'Accepting...' : 'Accept Invitation'}</span>
              </button>
            </div>
          </form>
        )}
      </div>

      <LimitReachedModal
        open={Boolean(limitError)}
        onClose={() => setLimitError(null)}
        limitError={limitError}
      />
    </div>
  )
}
