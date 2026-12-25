import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  AlertTriangle,
  Check,
  Loader2,
  Plus,
  RefreshCw,
  Share2,
  ShieldCheck,
  Unplug,
} from 'lucide-react'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { pagesApi } from '../services/pagesApi'
import { TRANSITION_FAST, fadeUpItem, staggerContainer } from '../utils/motion'

const PERMISSION_GUIDE = [
  'pages_show_list — Discover Facebook Pages you manage',
  'pages_read_engagement — Read post engagement and Page metadata',
  'pages_read_user_content — Read customer comments on posts',
  'pages_manage_engagement — Reply to comments (upcoming automation)',
  'pages_messaging — Read and reply to Messenger threads (upcoming automation)',
  'pages_manage_metadata — Subscribe Page webhooks (upcoming automation)',
]

function getConnectionMeta(page, isChecking) {
  if (isChecking) {
    return {
      badgeStatus: 'pending',
      label: 'Checking',
      needsReauth: false,
      isTempUnavailable: false,
      description: 'Verifying connection with Meta...',
    }
  }
  const status = String(page.connection_status || '').toLowerCase()
  if (status === 'connected' && page.is_connected) {
    return {
      badgeStatus: 'connected',
      label: 'Connected',
      needsReauth: false,
      isTempUnavailable: false,
      description: '',
    }
  }
  if (status === 'permission_missing') {
    return {
      badgeStatus: 'permission_missing',
      label: 'Permission Missing',
      needsReauth: true,
      isTempUnavailable: false,
      description:
        page.last_error ||
        'Some required Facebook permissions were removed. Reconnect to restore full access.',
    }
  }
  if (status === 'temporarily_unavailable' || status === 'error') {
    return {
      badgeStatus: 'pending',
      label: 'Temporarily Unavailable',
      needsReauth: false,
      isTempUnavailable: true,
      description:
        page.last_error ||
        'Meta could not be reached right now. Your connection is preserved and will be retried.',
    }
  }
  if (status === 'disconnected') {
    return {
      badgeStatus: 'disconnected',
      label: 'Disconnected',
      needsReauth: true,
      isTempUnavailable: false,
      description: 'This Page is disconnected. Reconnect anytime to restore access.',
    }
  }
  return {
    badgeStatus: 'needs_reauthorization',
    label: 'Needs Reauthorization',
    needsReauth: true,
    isTempUnavailable: false,
    description:
      page.last_error ||
      'Facebook asked to verify your authorization again (for example after a password or permission change).',
  }
}

function formatShortDateTime(iso) {
  if (!iso) return ''
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function FacebookPagesPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()

  const oauthParam = searchParams.get('oauth')
  const oauthReason = searchParams.get('reason')

  const [selectedIds, setSelectedIds] = useState([])
  const [oauthStarting, setOauthStarting] = useState(false)
  const [syncingPageId, setSyncingPageId] = useState(null)
  const [subscribingPageId, setSubscribingPageId] = useState(null)
  const [actionError, setActionError] = useState(oauthParam === 'error' ? oauthReason || 'Facebook authorization failed.' : '')
  const [confirmDisconnect, setConfirmDisconnect] = useState(null)

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const availableQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages-available', oauthParam],
    queryFn: ({ signal }) => pagesApi.getAvailablePages({ signal }),
    staleTime: 0,
  })

  const connectMutation = useMutation({
    mutationFn: (pageIds) => pagesApi.connectSelected(pageIds),
    onSuccess: () => {
      setSelectedIds([])
      setActionError('')
      if (oauthParam) setSearchParams({}, { replace: true })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages-available'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to connect selected Pages.')
    },
  })

  const cancelMutation = useMutation({
    mutationFn: () => pagesApi.cancelAvailablePages(),
    onSuccess: () => {
      setSelectedIds([])
      if (oauthParam) setSearchParams({}, { replace: true })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages-available'] })
    },
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }) => pagesApi.toggleAutomation(id, enabled),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Unable to update automation state.')
    },
  })

  const syncMutation = useMutation({
    mutationFn: (id) => pagesApi.syncPage(id),
    onMutate: (id) => {
      setSyncingPageId(id)
    },
    onSuccess: () => {
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to synchronize Facebook Page.')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onSettled: () => {
      setSyncingPageId(null)
    },
  })

  const disconnectMutation = useMutation({
    mutationFn: (id) => pagesApi.disconnectPage(id),
    onSuccess: () => {
      setConfirmDisconnect(null)
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to disconnect Facebook Page.')
    },
  })

  const webhookMutation = useMutation({
    mutationFn: (id) => pagesApi.subscribeWebhook(id),
    onMutate: (id) => {
      setSubscribingPageId(id)
    },
    onSuccess: () => {
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onError: (err) => {
      setActionError(
        err?.response?.data?.detail || 'Failed to subscribe Page webhook events.',
      )
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onSettled: () => {
      setSubscribingPageId(null)
    },
  })

  async function handleConnectFacebook() {
    setActionError('')
    setOauthStarting(true)
    try {
      const res = await pagesApi.initiateMetaOAuth()
      if (res?.authorization_url) {
        window.location.href = res.authorization_url
        return
      }
      setActionError('Unable to start Facebook authorization.')
    } catch (err) {
      setActionError(
        err?.response?.data?.detail || 'Meta OAuth is not configured on the backend yet.',
      )
    } finally {
      setOauthStarting(false)
    }
  }

  const connectedPages = pagesQuery.data?.items || []
  const availableData = availableQuery.data
  const discoveredPages = availableData?.pages || []
  const selectablePages = discoveredPages.filter((p) => !p.already_connected)
  const missingPermissions = availableData?.missing_permissions || []

  function toggleSelect(fbPageId) {
    setSelectedIds((prev) =>
      prev.includes(fbPageId) ? prev.filter((id) => id !== fbPageId) : [...prev, fbPageId],
    )
  }

  function toggleSelectAll() {
    if (selectedIds.length === selectablePages.length) {
      setSelectedIds([])
    } else {
      setSelectedIds(selectablePages.map((p) => p.fb_page_id))
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Facebook Pages"
        subtitle="Connect your Facebook Pages via Meta Login and manage automation access."
        action={
          <button
            type="button"
            disabled={oauthStarting}
            onClick={handleConnectFacebook}
            className="mj-btn-primary inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
          >
            {oauthStarting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Plus className="h-3.5 w-3.5" />
            )}
            <span>{oauthStarting ? 'Redirecting...' : 'Connect Facebook'}</span>
          </button>
        }
      />

      {/* OAuth / API Error Banner */}
      {actionError && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{actionError}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              setActionError('')
              if (oauthParam === 'error') setSearchParams({}, { replace: true })
            }}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Available Pages Selection (after Meta OAuth callback) */}
      {availableData?.has_pending_selection && (
        <section className="mj-surface rounded-xl p-4 space-y-4">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Available Facebook Pages
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                Select the Pages you want to connect to your workspace.
              </p>
            </div>
            {selectablePages.length > 0 && (
              <button
                type="button"
                onClick={toggleSelectAll}
                className="mj-btn-secondary self-start rounded-lg px-2.5 py-1 text-xs cursor-pointer"
              >
                {selectedIds.length === selectablePages.length ? 'Deselect All' : 'Select All'}
              </button>
            )}
          </div>

          {missingPermissions.length > 0 && (
            <div className="mj-surface-subtle rounded-lg p-3 text-xs space-y-1">
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Some Meta permissions were not granted:
              </p>
              {missingPermissions.map((item) => (
                <p key={item.permission} style={{ color: 'var(--text-secondary)' }}>
                  • <strong>{item.permission}</strong>: required to {item.feature.toLowerCase()}
                </p>
              ))}
            </div>
          )}

          {discoveredPages.length === 0 ? (
            <EmptyState
              icon={Share2}
              title="No Facebook Pages found"
              description="Your Facebook account has no accessible Pages, or Page access was not granted during login."
            />
          ) : (
            <div className="space-y-2">
              {discoveredPages.map((p) => {
                const checked = selectedIds.includes(p.fb_page_id)
                return (
                  <label
                    key={p.fb_page_id}
                    className={`flex items-center justify-between gap-3 rounded-lg border p-3 text-sm ${
                      p.already_connected ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'
                    }`}
                    style={{
                      borderColor: checked ? 'var(--border-strong)' : 'var(--border-subtle)',
                      backgroundColor: checked ? 'var(--bg-subtle)' : 'transparent',
                    }}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <input
                        type="checkbox"
                        disabled={p.already_connected}
                        checked={p.already_connected || checked}
                        onChange={() => toggleSelect(p.fb_page_id)}
                      />
                      {p.picture_url ? (
                        <img
                          src={p.picture_url}
                          alt={p.name}
                          className="h-9 w-9 rounded-full object-cover"
                        />
                      ) : (
                        <div
                          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border text-xs font-semibold"
                          style={{
                            backgroundColor: 'var(--bg-subtle)',
                            borderColor: 'var(--border-subtle)',
                          }}
                        >
                          {p.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="min-w-0">
                        <p className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                          {p.name}
                        </p>
                        <p className="truncate text-xs" style={{ color: 'var(--text-muted)' }}>
                          ID: {p.fb_page_id} {p.category ? `· ${p.category}` : ''}
                        </p>
                      </div>
                    </div>
                    {p.already_connected && <StatusBadge status="connected" label="Already Connected" />}
                    {p.can_reconnect && <StatusBadge status="pending" label="Reconnect" />}
                  </label>
                )
              })}
            </div>
          )}

          <div className="flex items-center gap-2.5 pt-1">
            <button
              type="button"
              disabled={selectedIds.length === 0 || connectMutation.isPending}
              onClick={() => connectMutation.mutate(selectedIds)}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              {connectMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Check className="h-3.5 w-3.5" />
              )}
              <span>Connect Selected Pages ({selectedIds.length})</span>
            </button>
            <button
              type="button"
              disabled={cancelMutation.isPending}
              onClick={() => cancelMutation.mutate()}
              className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {/* Connect Facebook Permission Explanation */}
      <section className="mj-surface rounded-xl p-4">
        <div className="flex items-start gap-3">
          <span
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
            }}
          >
            <ShieldCheck className="h-4 w-4" />
          </span>
          <div className="space-y-1.5">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Meta Permissions &amp; Security
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              MJ requests only the minimum permissions required to discover Pages, read comments, and
              support upcoming comment &amp; Messenger automation. Access tokens are encrypted and
              stored exclusively on the backend.
            </p>
            <div className="grid grid-cols-1 gap-1 pt-1 sm:grid-cols-2">
              {PERMISSION_GUIDE.map((line) => (
                <p key={line} className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  • {line}
                </p>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Connected Pages Section */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
          Connected Pages ({connectedPages.length})
        </h2>

        {pagesQuery.isLoading && !pagesQuery.data ? (
          <TableSkeleton rows={3} columns={4} />
        ) : connectedPages.length === 0 ? (
          <EmptyState
            icon={Share2}
            title="No Facebook Pages connected"
            description="Click Connect Facebook above to authorize and select Pages for this workspace."
          />
        ) : (
          <motion.div
            variants={staggerContainer}
            initial="initial"
            animate="animate"
            className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3"
          >
            {connectedPages.map((page) => {
              const isChecking = syncingPageId === page.id
              const meta = getConnectionMeta(page, isChecking)
              const disableAutomation = meta.needsReauth || !page.is_connected
              const lastVerified = page.token_last_checked_at || page.last_synced_at
              return (
                <motion.div
                  key={page.id}
                  variants={fadeUpItem}
                  whileHover={{ y: -2, transition: TRANSITION_FAST }}
                  className="mj-surface flex flex-col justify-between gap-4 rounded-xl p-4"
                >
                  <div className="flex items-start gap-3">
                    {page.profile_picture_url ? (
                      <img
                        src={page.profile_picture_url}
                        alt={page.name}
                        className="h-10 w-10 shrink-0 rounded-full object-cover"
                      />
                    ) : (
                      <div
                        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border text-sm font-semibold"
                        style={{
                          backgroundColor: 'var(--bg-subtle)',
                          borderColor: 'var(--border-subtle)',
                          color: 'var(--text-primary)',
                        }}
                      >
                        {page.name.slice(0, 2).toUpperCase()}
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {page.name}
                      </p>
                      <p className="truncate text-xs" style={{ color: 'var(--text-muted)' }}>
                        ID: {page.fb_page_id} {page.category ? `· ${page.category}` : ''}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <StatusBadge status={meta.badgeStatus} label={meta.label} />
                        {lastVerified && (
                          <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            Verified {formatShortDateTime(lastVerified)}
                          </span>
                        )}
                      </div>
                      {!meta.needsReauth && !meta.isTempUnavailable && page.is_connected && (
                        <p className="mt-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {page.token_expires_at
                            ? `Token expires ${formatShortDateTime(page.token_expires_at)}`
                            : 'Persistent Page token (no fixed expiry)'}
                          {page.data_access_expires_at
                            ? ` · Data access until ${new Date(page.data_access_expires_at).toLocaleDateString()}`
                            : ''}
                        </p>
                      )}
                      {meta.description && (
                        <p className="mt-1.5 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                          {meta.description}
                        </p>
                      )}
                      {page.connection_status === 'permission_missing' &&
                        page.missing_permissions?.length > 0 && (
                          <ul className="mt-1 space-y-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {page.missing_permissions.map((mp) => (
                              <li key={mp.permission}>• {mp.permission}</li>
                            ))}
                          </ul>
                        )}
                    </div>
                  </div>

                  <div className="space-y-3 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                        Webhooks ({page.webhook_subscribed_fields?.length ? page.webhook_subscribed_fields.join(', ') : 'none'})
                      </span>
                      <div className="flex items-center gap-1.5">
                        <StatusBadge
                          status={page.webhook_subscribed ? 'connected' : 'pending'}
                          label={page.webhook_subscribed ? 'Subscribed' : 'Not Subscribed'}
                        />
                        {page.is_connected && !meta.needsReauth && (
                          <button
                            type="button"
                            disabled={subscribingPageId === page.id}
                            onClick={() => webhookMutation.mutate(page.id)}
                            className="mj-btn-secondary rounded-md px-2 py-0.5 text-[11px] font-medium cursor-pointer disabled:opacity-60"
                          >
                            {subscribingPageId === page.id
                              ? 'Syncing...'
                              : page.webhook_subscribed
                                ? 'Resync'
                                : 'Subscribe'}
                          </button>
                        )}
                      </div>
                    </div>
                    {page.webhook_last_error && (
                      <p className="text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                        {page.webhook_last_error}
                      </p>
                    )}

                    <div className="flex items-center justify-between">
                      <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                        Automation
                      </span>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={page.automation_enabled}
                        disabled={
                          disableAutomation ||
                          (!page.automation_enabled && !page.automation_ready) ||
                          toggleMutation.isPending
                        }
                        title={
                          !page.automation_enabled && page.automation_blockers?.length
                            ? page.automation_blockers.join(' ')
                            : ''
                        }
                        onClick={() =>
                          toggleMutation.mutate({ id: page.id, enabled: !page.automation_enabled })
                        }
                        className={`relative inline-flex h-5 w-9 shrink-0 rounded-full border transition-colors ${
                          disableAutomation || (!page.automation_enabled && !page.automation_ready)
                            ? 'opacity-40 cursor-not-allowed'
                            : 'cursor-pointer'
                        }`}
                        style={{
                          backgroundColor: page.automation_enabled
                            ? 'var(--bg-inverse)'
                            : 'var(--bg-subtle)',
                          borderColor: 'var(--border-strong)',
                        }}
                      >
                        <span
                          className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
                            page.automation_enabled ? 'translate-x-4' : 'translate-x-0.5'
                          }`}
                          style={{
                            marginTop: '1px',
                            backgroundColor: page.automation_enabled
                              ? 'var(--text-inverse)'
                              : 'var(--text-secondary)',
                          }}
                        />
                      </button>
                    </div>

                    <div className="flex items-center gap-2">
                      {meta.needsReauth ? (
                        <button
                          type="button"
                          onClick={handleConnectFacebook}
                          className="mj-btn-primary flex-1 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer"
                        >
                          Reconnect
                        </button>
                      ) : (
                        <button
                          type="button"
                          disabled={isChecking}
                          onClick={() => syncMutation.mutate(page.id)}
                          className="mj-btn-secondary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
                        >
                          <RefreshCw className={`h-3 w-3 ${isChecking ? 'animate-spin' : ''}`} />
                          <span>{meta.isTempUnavailable ? 'Retry Sync' : 'Refresh'}</span>
                        </button>
                      )}
                      {page.is_connected && (
                        <button
                          type="button"
                          onClick={() => setConfirmDisconnect(page)}
                          className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer"
                        >
                          <Unplug className="h-3 w-3" />
                          <span>Disconnect</span>
                        </button>
                      )}
                    </div>
                  </div>
                </motion.div>
              )
            })}
          </motion.div>
        )}
      </section>

      {/* Disconnect Confirmation Modal */}
      {confirmDisconnect && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="mj-surface w-full max-w-md rounded-2xl p-5 space-y-4">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Disconnect Facebook Page
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Disconnecting <strong>{confirmDisconnect.name}</strong> will pause automation and
              remove its stored Page access token. You can reconnect anytime.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmDisconnect(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={disconnectMutation.isPending}
                onClick={() => disconnectMutation.mutate(confirmDisconnect.id)}
                className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                Disconnect
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
