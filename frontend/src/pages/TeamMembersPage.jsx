import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Check,
  Copy,
  Edit2,
  ExternalLink,
  Mail,
  RefreshCw,
  Shield,
  Trash2,
  UserPlus,
  Users,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import LimitReachedModal from '../components/LimitReachedModal'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatCard from '../components/StatCard'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import UsageMeter from '../components/UsageMeter'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { extractLimitError } from '../services/billingApi'
import { teamApi } from '../services/teamApi'

const ROLE_OPTIONS = ['OWNER', 'ADMIN', 'MODERATOR', 'VIEWER']

const PERMISSION_LABELS = {
  can_manage_billing: 'Manage billing',
  can_manage_team: 'Manage team',
  can_manage_pages: 'Manage Pages',
  can_manage_ai: 'Manage AI settings',
  can_manage_automation: 'Manage automation',
  can_reply_comments: 'Reply comments',
  can_reply_messenger: 'Reply Messenger',
  can_view_analytics: 'View analytics',
}

const DEFAULT_PERMISSIONS_BY_ROLE = {
  OWNER: {
    can_manage_billing: true,
    can_manage_team: true,
    can_manage_pages: true,
    can_manage_ai: true,
    can_manage_automation: true,
    can_reply_comments: true,
    can_reply_messenger: true,
    can_view_analytics: true,
  },
  ADMIN: {
    can_manage_billing: false,
    can_manage_team: true,
    can_manage_pages: true,
    can_manage_ai: true,
    can_manage_automation: true,
    can_reply_comments: true,
    can_reply_messenger: true,
    can_view_analytics: true,
  },
  MODERATOR: {
    can_manage_billing: false,
    can_manage_team: false,
    can_manage_pages: false,
    can_manage_ai: false,
    can_manage_automation: false,
    can_reply_comments: true,
    can_reply_messenger: true,
    can_view_analytics: false,
  },
  VIEWER: {
    can_manage_billing: false,
    can_manage_team: false,
    can_manage_pages: false,
    can_manage_ai: false,
    can_manage_automation: false,
    can_reply_comments: false,
    can_reply_messenger: false,
    can_view_analytics: true,
  },
}

const ROLE_DESCRIPTIONS = {
  OWNER: 'Full access including billing, team ownership, Pages, AI, and automation.',
  ADMIN: 'Workspace operations, Pages, AI, automation, and team invites (no ownership transfer).',
  MODERATOR: 'Reply to comments and Messenger threads without billing or team access.',
  VIEWER: 'Read-only access to dashboards, analytics, and history.',
}

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

function countEnabledPermissions(perms) {
  if (!perms || typeof perms !== 'object') return 0
  return Object.keys(PERMISSION_LABELS).filter((k) => Boolean(perms[k])).length
}

function invitationBadgeType(status) {
  if (status === 'accepted') return 'connected'
  if (status === 'pending') return 'pending'
  if (status === 'revoked' || status === 'expired') return 'failed'
  return 'neutral'
}

function safeHttpUrl(url) {
  if (!url || typeof url !== 'string') return null
  const trimmed = url.trim()
  if (/^https?:\/\//i.test(trimmed)) return trimmed
  return null
}

function buildShareableInviteUrl(res) {
  if (res?.invite_url) {
    if (/^https?:\/\//i.test(res.invite_url)) return res.invite_url
    const prefix = res.invite_url.startsWith('/') ? '' : '/'
    return `${window.location.origin}${prefix}${res.invite_url}`
  }
  if (res?.invite_token_once) {
    return `${window.location.origin}/team/accept-invite?token=${encodeURIComponent(
      res.invite_token_once,
    )}`
  }
  return ''
}

export default function TeamMembersPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [limitError, setLimitError] = useState(null)

  const [inviteOpen, setInviteOpen] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState('MODERATOR')
  const [inviteFbUrl, setInviteFbUrl] = useState('')
  const [invitePerms, setInvitePerms] = useState({ ...DEFAULT_PERMISSIONS_BY_ROLE.MODERATOR })
  const [inviteError, setInviteError] = useState('')
  const [createdInviteUrl, setCreatedInviteUrl] = useState('')
  const [copiedUrl, setCopiedUrl] = useState(false)

  const [editTarget, setEditTarget] = useState(null)
  const [editRole, setEditRole] = useState('MODERATOR')
  const [editPerms, setEditPerms] = useState({ ...DEFAULT_PERMISSIONS_BY_ROLE.MODERATOR })
  const [editError, setEditError] = useState('')

  const [removeTarget, setRemoveTarget] = useState(null)
  const [revokeTarget, setRevokeTarget] = useState(null)

  const overviewQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const membersQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-members'],
    queryFn: ({ signal }) => teamApi.listMembers({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const invitationsQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-invitations'],
    queryFn: ({ signal }) => teamApi.listInvitations({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'team-overview'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'team-members'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'team-invitations'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  const createInviteMutation = useMutation({
    mutationFn: (payload) => teamApi.createInvitation(payload),
    onSuccess: (res) => {
      setInviteError('')
      setErrorMsg('')
      const url = buildShareableInviteUrl(res)
      setCreatedInviteUrl(url)
      setCopiedUrl(false)
      setNotice('Invitation created. Copy the shareable invite link below — it is shown only once.')
      invalidateAll()
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setInviteOpen(false)
        setLimitError(parsed)
        return
      }
      // Preserve form inputs on error
      setInviteError(formatApiError(err, 'Unable to create invitation. Check the details and retry.'))
    },
  })

  const updateMemberMutation = useMutation({
    mutationFn: ({ memberId, payload }) => teamApi.updateMember(memberId, payload),
    onSuccess: () => {
      setEditError('')
      setEditTarget(null)
      setNotice('Team member role and permissions updated.')
      invalidateAll()
    },
    onError: (err) => {
      setEditError(formatApiError(err, 'Unable to update member role or permissions.'))
    },
  })

  const removeMemberMutation = useMutation({
    mutationFn: (memberId) => teamApi.removeMember(memberId),
    onSuccess: () => {
      setErrorMsg('')
      setNotice('Team member removed from workspace.')
      invalidateAll()
    },
    onError: (err) => {
      setErrorMsg(formatApiError(err, 'Unable to remove team member.'))
    },
  })

  const revokeInviteMutation = useMutation({
    mutationFn: (invitationId) => teamApi.revokeInvitation(invitationId),
    onSuccess: () => {
      setErrorMsg('')
      setNotice('Pending invitation revoked.')
      invalidateAll()
    },
    onError: (err) => {
      setErrorMsg(formatApiError(err, 'Unable to revoke invitation.'))
    },
  })

  const overview = overviewQuery.data
  const callerRole = overview?.role || 'VIEWER'
  const canManageTeam = Boolean(
    overview?.permissions?.can_manage_team || callerRole === 'OWNER' || callerRole === 'ADMIN',
  )
  const capacity = overview?.capacity || {
    used: 0,
    limit: 1,
    remaining: 1,
    unlimited: false,
    plan_name: 'Free',
  }
  const counts = overview?.counts || { active_members: 0, pending_invitations: 0 }
  const members = membersQuery.data?.items || []
  const invitations = invitationsQuery.data?.items || []
  const pendingInvitations = invitations.filter((inv) => inv.status === 'pending')

  const assignableRoles = callerRole === 'OWNER' ? ROLE_OPTIONS : ROLE_OPTIONS.filter((r) => r !== 'OWNER')

  const isLoading =
    (overviewQuery.isLoading && !overviewQuery.data) ||
    (membersQuery.isLoading && !membersQuery.data)

  function openInviteModal() {
    if (!capacity.unlimited && Number(capacity.remaining ?? 0) <= 0) {
      setLimitError({
        error: 'TEAM_MEMBER_LIMIT_REACHED',
        metric: 'team_members',
        used: Number(capacity.used ?? 0),
        limit: Number(capacity.limit ?? 0),
        remaining: 0,
        plan: capacity.plan_name || 'Free',
        reset_at: null,
        upgrade_required: true,
        detail: `Your ${capacity.plan_name || 'Free'} plan allows up to ${capacity.limit} team member(s). Upgrade to invite more collaborators.`,
      })
      return
    }
    setInviteError('')
    setCreatedInviteUrl('')
    setCopiedUrl(false)
    setInviteOpen(true)
  }

  async function handleCopyUrl() {
    if (!createdInviteUrl) return
    try {
      await navigator.clipboard.writeText(createdInviteUrl)
      setCopiedUrl(true)
      window.setTimeout(() => setCopiedUrl(false), 2500)
    } catch {
      setInviteError('Clipboard copy failed. Please select and copy the link manually.')
    }
  }

  function handleInviteSubmit(e) {
    e.preventDefault()
    const email = inviteEmail.trim()
    if (!email) {
      setInviteError('Recipient email is required.')
      return
    }
    setInviteError('')
    createInviteMutation.mutate({
      email,
      role: inviteRole,
      permissions: invitePerms,
      facebook_profile_url: inviteFbUrl.trim() || null,
    })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Team Members"
        subtitle="Manage workspace collaborators, role-based permissions, and pending invitations."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                overviewQuery.refetch()
                membersQuery.refetch()
                invitationsQuery.refetch()
              }}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Refresh
            </button>
            {canManageTeam && (
              <button
                type="button"
                onClick={openInviteModal}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
              >
                <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Invite Member</span>
              </button>
            )}
          </div>
        }
      />

      {errorMsg && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {errorMsg}
          </span>
          <button
            type="button"
            onClick={() => setErrorMsg('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <span className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {isLoading ? (
        <TableSkeleton rows={5} columns={5} />
      ) : (
        <>
          {/* KPI Strip */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard
              label="Active Members"
              value={counts.active_members ?? members.length}
              helper={`Plan: ${capacity.plan_name || 'Free'}`}
              icon={Users}
            />
            <StatCard
              label="Pending Invitations"
              value={counts.pending_invitations ?? pendingInvitations.length}
              helper="Awaiting acceptance"
              icon={Mail}
            />
            <StatCard
              label="Available Seats"
              value={capacity.unlimited ? 'Unlimited' : Number(capacity.remaining ?? 0)}
              helper={
                capacity.unlimited
                  ? 'No seat cap on current plan'
                  : `${capacity.used ?? 0} of ${capacity.limit ?? 0} used`
              }
              icon={UserPlus}
            />
            <StatCard
              label="Your Role"
              value={callerRole}
              helper={canManageTeam ? 'Can invite & edit team' : 'Read-only team access'}
              icon={Shield}
            />
          </div>

          {/* Seat Capacity Meter */}
          <section className="mj-surface rounded-xl p-4 sm:p-5">
            <UsageMeter
              label={`Team Member Seats (${capacity.plan_name || 'Free'} plan)`}
              period="resource"
              used={capacity.used ?? members.length}
              limit={capacity.limit ?? 1}
              unlimited={Boolean(capacity.unlimited)}
              notIncluded={!capacity.unlimited && Number(capacity.limit) === 0}
              showReset={false}
            />
          </section>

          {/* Active Members Table */}
          <section className="space-y-2.5">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Workspace Members
            </h2>
            <DataTable
              rows={members}
              rowKey={(r) => r.id || r.user_id || r.email}
              emptyIcon={Users}
              emptyTitle="No team members yet"
              emptyDescription="Invite moderators, admins, or viewers to collaborate safely."
              columns={[
                {
                  key: 'member',
                  label: 'Member',
                  render: (r) => {
                    const safeUrl = safeHttpUrl(r.facebook_profile_url)
                    return (
                      <div className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {r.full_name || r.email}
                          </p>
                          {r.is_owner && <StatusBadge status="connected" label="Owner" />}
                        </div>
                        <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {r.email}
                        </p>
                        {r.facebook_profile_url && (
                          <div className="flex items-center gap-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {safeUrl ? (
                              <a
                                href={safeUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 underline hover:opacity-80"
                              >
                                <span>FB reference</span>
                                <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                              </a>
                            ) : (
                              <span>FB ref provided</span>
                            )}
                            <span>(unverified)</span>
                          </div>
                        )}
                      </div>
                    )
                  },
                },
                {
                  key: 'role',
                  label: 'Role',
                  render: (r) => (
                    <StatusBadge
                      status={r.role === 'OWNER' || r.role === 'ADMIN' ? 'connected' : 'neutral'}
                      label={r.role}
                    />
                  ),
                },
                {
                  key: 'permissions',
                  label: 'Permissions',
                  render: (r) => (
                    <span className="tabular-nums text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {countEnabledPermissions(r.permissions)} / {Object.keys(PERMISSION_LABELS).length} enabled
                    </span>
                  ),
                },
                {
                  key: 'status',
                  label: 'Status',
                  render: (r) => (
                    <StatusBadge
                      status={r.status === 'active' ? 'connected' : 'pending'}
                      label={r.status || 'active'}
                    />
                  ),
                },
                {
                  key: 'joined_at',
                  label: 'Joined',
                  className: 'whitespace-nowrap',
                  render: (r) => (
                    <span style={{ color: 'var(--text-muted)' }}>{formatDate(r.joined_at)}</span>
                  ),
                },
                {
                  key: 'actions',
                  label: canManageTeam ? 'Actions' : '',
                  render: (r) => {
                    if (!canManageTeam) return null
                    const isSelf = r.user_id && user?.id && String(r.user_id) === String(user.id)
                    const disableRemove = r.is_owner && (isSelf || callerRole !== 'OWNER')
                    return (
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setEditError('')
                            setEditTarget(r)
                            setEditRole(r.role || 'MODERATOR')
                            setEditPerms({
                              ...DEFAULT_PERMISSIONS_BY_ROLE[r.role || 'MODERATOR'],
                              ...(r.permissions || {}),
                            })
                          }}
                          disabled={r.is_owner && callerRole !== 'OWNER'}
                          aria-label={`Edit ${r.full_name || r.email}`}
                          className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer disabled:opacity-40"
                        >
                          <Edit2 className="h-3 w-3" aria-hidden="true" />
                          <span>Edit</span>
                        </button>
                        {!disableRemove && (
                          <button
                            type="button"
                            onClick={() => setRemoveTarget(r)}
                            aria-label={`Remove ${r.full_name || r.email}`}
                            className="mj-btn-secondary rounded-md p-1.5 cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    )
                  },
                },
              ]}
            />
          </section>

          {/* Pending & Recent Invitations */}
          <section className="space-y-2.5">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Invitations
            </h2>
            <DataTable
              rows={invitations}
              rowKey={(inv) => inv.id}
              emptyIcon={Mail}
              emptyTitle="No invitations"
              emptyDescription="Sent workspace invitations will appear here until accepted or revoked."
              columns={[
                {
                  key: 'email',
                  label: 'Recipient',
                  render: (inv) => {
                    const safeUrl = safeHttpUrl(inv.facebook_profile_url)
                    return (
                      <div className="space-y-0.5">
                        <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                          {inv.email}
                        </p>
                        {inv.facebook_profile_url && (
                          <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {safeUrl ? (
                              <a href={safeUrl} target="_blank" rel="noreferrer" className="underline">
                                FB profile ref
                              </a>
                            ) : (
                              'FB profile ref'
                            )}{' '}
                            (unverified reference)
                          </p>
                        )}
                      </div>
                    )
                  },
                },
                {
                  key: 'role',
                  label: 'Invited Role',
                  render: (inv) => <StatusBadge status="neutral" label={inv.role} />,
                },
                {
                  key: 'status',
                  label: 'Status',
                  render: (inv) => (
                    <StatusBadge status={invitationBadgeType(inv.status)} label={inv.status} />
                  ),
                },
                {
                  key: 'created_at',
                  label: 'Sent',
                  className: 'whitespace-nowrap',
                  render: (inv) => (
                    <span style={{ color: 'var(--text-muted)' }}>{formatDate(inv.created_at)}</span>
                  ),
                },
                {
                  key: 'expires_at',
                  label: 'Expires',
                  className: 'whitespace-nowrap',
                  render: (inv) => (
                    <span style={{ color: 'var(--text-muted)' }}>{formatDate(inv.expires_at)}</span>
                  ),
                },
                {
                  key: 'actions',
                  label: canManageTeam ? 'Actions' : '',
                  render: (inv) =>
                    canManageTeam && inv.status === 'pending' ? (
                      <button
                        type="button"
                        onClick={() => setRevokeTarget(inv)}
                        className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                        Revoke
                      </button>
                    ) : null,
                },
              ]}
            />
          </section>

          {/* Compact Role Permission Matrix */}
          <section className="mj-surface rounded-xl p-4 sm:p-5 space-y-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Role Permission Matrix
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {ROLE_OPTIONS.map((role) => (
                <div key={role} className="mj-surface-subtle rounded-lg p-3 space-y-1">
                  <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {role}
                  </p>
                  <p className="text-[11px] leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                    {ROLE_DESCRIPTIONS[role]}
                  </p>
                </div>
              ))}
            </div>
          </section>
        </>
      )}

      {/* Invite Member Modal */}
      <Modal
        open={inviteOpen}
        onClose={() => {
          setInviteOpen(false)
          setInviteError('')
        }}
        title={createdInviteUrl ? 'Invitation Link Created' : 'Invite Team Member'}
        subtitle={
          createdInviteUrl
            ? 'Copy and share this one-time link directly with your collaborator.'
            : 'Recipients must sign in and explicitly accept the invitation.'
        }
        maxWidthClass="max-w-lg"
      >
        {createdInviteUrl ? (
          <div className="space-y-4 text-xs">
            <div
              role="alert"
              className="rounded-lg border p-3 leading-relaxed"
              style={{
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }}
            >
              <strong>Shown only once:</strong> For security, raw invite tokens are never stored in
              the database and cannot be retrieved again after closing this dialog.
            </div>
            <div className="space-y-1.5">
              <label
                htmlFor="team-share-url"
                className="block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Shareable Invite URL
              </label>
              <div className="flex gap-2">
                <input
                  id="team-share-url"
                  type="text"
                  readOnly
                  value={createdInviteUrl}
                  className="mj-input flex-1 rounded-lg px-3 py-2 font-mono text-[11px]"
                />
                <button
                  type="button"
                  onClick={handleCopyUrl}
                  className="mj-btn-primary inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-2 font-medium cursor-pointer"
                >
                  {copiedUrl ? (
                    <>
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => {
                  setCreatedInviteUrl('')
                  setInviteEmail('')
                  setInviteFbUrl('')
                  setInviteRole('MODERATOR')
                  setInviteOpen(false)
                }}
                className="mj-btn-secondary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer"
              >
                Done
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleInviteSubmit} className="space-y-3.5 text-xs">
            {inviteError && (
              <div
                id="team-invite-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{inviteError}</span>
              </div>
            )}

            <div>
              <label
                htmlFor="invite-email"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Collaborator Email (required)
              </label>
              <input
                id="invite-email"
                type="email"
                required
                aria-describedby={inviteError ? 'team-invite-error' : undefined}
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="moderator@company.com"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label
                htmlFor="invite-role"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Role
              </label>
              <select
                id="invite-role"
                value={inviteRole}
                onChange={(e) => {
                  const next = e.target.value
                  setInviteRole(next)
                  setInvitePerms({ ...DEFAULT_PERMISSIONS_BY_ROLE[next] })
                }}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                {assignableRoles.map((role) => (
                  <option key={role} value={role}>
                    {role}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                {ROLE_DESCRIPTIONS[inviteRole]}
              </p>
            </div>

            <div>
              <label
                htmlFor="invite-fb-url"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Facebook Profile URL (optional)
              </label>
              <input
                id="invite-fb-url"
                type="url"
                value={inviteFbUrl}
                onChange={(e) => setInviteFbUrl(e.target.value)}
                placeholder="https://facebook.com/username"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
              <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                Unverified reference note only. Never grants identity verification or Meta Page
                access.
              </p>
            </div>

            <fieldset className="mj-surface-subtle space-y-2 rounded-lg p-3">
              <legend className="px-1 text-[11px] font-semibold" style={{ color: 'var(--text-primary)' }}>
                Permissions Override
              </legend>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {Object.entries(PERMISSION_LABELS).map(([key, label]) => (
                  <label key={key} className="flex items-center gap-2 text-[11px] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(invitePerms[key])}
                      onChange={(e) =>
                        setInvitePerms((prev) => ({ ...prev, [key]: e.target.checked }))
                      }
                      className="rounded border"
                    />
                    <span style={{ color: 'var(--text-secondary)' }}>{label}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setInviteOpen(false)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={createInviteMutation.isPending}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{createInviteMutation.isPending ? 'Creating...' : 'Create Invite Link'}</span>
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* Edit Member Role & Permissions Modal */}
      <Modal
        open={Boolean(editTarget)}
        onClose={() => {
          setEditError('')
          setEditTarget(null)
        }}
        title={editTarget ? `Edit Role — ${editTarget.full_name || editTarget.email}` : 'Edit Member'}
        maxWidthClass="max-w-lg"
      >
        {editTarget && (
          <form
            className="space-y-3.5 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              updateMemberMutation.mutate({
                memberId: editTarget.id,
                payload: { role: editRole, permissions: editPerms },
              })
            }}
          >
            {editError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{editError}</span>
              </div>
            )}

            <div>
              <label
                htmlFor="edit-member-role"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Role
              </label>
              <select
                id="edit-member-role"
                value={editRole}
                onChange={(e) => {
                  const next = e.target.value
                  setEditRole(next)
                  setEditPerms({ ...DEFAULT_PERMISSIONS_BY_ROLE[next] })
                }}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                {assignableRoles.map((role) => (
                  <option key={role} value={role}>
                    {role}
                  </option>
                ))}
              </select>
            </div>

            <fieldset className="mj-surface-subtle space-y-2 rounded-lg p-3">
              <legend className="px-1 text-[11px] font-semibold" style={{ color: 'var(--text-primary)' }}>
                Permissions
              </legend>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {Object.entries(PERMISSION_LABELS).map(([key, label]) => (
                  <label key={key} className="flex items-center gap-2 text-[11px] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(editPerms[key])}
                      onChange={(e) =>
                        setEditPerms((prev) => ({ ...prev, [key]: e.target.checked }))
                      }
                      className="rounded border"
                    />
                    <span style={{ color: 'var(--text-secondary)' }}>{label}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditTarget(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={updateMemberMutation.isPending}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {updateMemberMutation.isPending ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(removeTarget)}
        onClose={() => setRemoveTarget(null)}
        title="Remove Team Member?"
        description={`Remove "${removeTarget?.full_name || removeTarget?.email}" from this workspace? They will immediately lose access.`}
        confirmLabel="Remove Member"
        onConfirm={() => {
          if (removeTarget?.id) removeMemberMutation.mutate(removeTarget.id)
        }}
      />

      <ConfirmDialog
        open={Boolean(revokeTarget)}
        onClose={() => setRevokeTarget(null)}
        title="Revoke Pending Invitation?"
        description={`Revoke the invitation sent to "${revokeTarget?.email}"? The link will stop working immediately.`}
        confirmLabel="Revoke Invite"
        onConfirm={() => {
          if (revokeTarget?.id) revokeInviteMutation.mutate(revokeTarget.id)
        }}
      />

      <LimitReachedModal
        open={Boolean(limitError)}
        onClose={() => setLimitError(null)}
        limitError={limitError}
      />
    </div>
  )
}
