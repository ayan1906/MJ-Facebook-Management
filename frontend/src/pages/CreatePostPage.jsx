import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Calendar, Check, FileEdit, Image, Info, Link2, Send } from 'lucide-react'
import { Link } from 'react-router-dom'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import LimitReachedModal from '../components/LimitReachedModal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { extractLimitError } from '../services/billingApi'
import { pagesApi } from '../services/pagesApi'
import { scheduledPostsApi } from '../services/scheduledPostsApi'
import { teamApi } from '../services/teamApi'

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

function defaultScheduleDate() {
  return new Date(Date.now() + 86400000).toISOString().slice(0, 10)
}

function pageHasPostPermission(page) {
  if (!page?.granted_permissions) return true
  const raw = Array.isArray(page.granted_permissions)
    ? page.granted_permissions
    : String(page.granted_permissions)
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
  if (raw.length === 0) return true
  return raw.includes('pages_manage_posts')
}

export default function CreatePostPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [pageId, setPageId] = useState('')
  const [title, setTitle] = useState('')
  const [caption, setCaption] = useState('')
  const [linkUrl, setLinkUrl] = useState('')
  const [imageUrl, setImageUrl] = useState('')
  const [scheduleDate, setScheduleDate] = useState(() => defaultScheduleDate())
  const [scheduleTime, setScheduleTime] = useState('18:00')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [limitError, setLimitError] = useState(null)

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const teamQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const connectedPages = (pagesQuery.data?.items || []).filter(
    (p) => p.is_connected && p.connection_status !== 'disconnected',
  )
  const effectivePageId = pageId || connectedPages[0]?.id || ''
  const selectedPage = connectedPages.find((p) => p.id === effectivePageId) || null
  const missingPostPermission = Boolean(selectedPage && !pageHasPostPermission(selectedPage))

  const callerRole = teamQuery.data?.role || 'OWNER'
  const isViewer = callerRole === 'VIEWER'

  function invalidatePostQueries() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  function resetComposer() {
    setTitle('')
    setCaption('')
    setLinkUrl('')
    setImageUrl('')
  }

  const publishMutation = useMutation({
    mutationFn: (payload) => scheduledPostsApi.publishNow(payload),
    onSuccess: (res) => {
      setError('')
      resetComposer()
      invalidatePostQueries()
      setNotice(
        res?.meta_post_id
          ? `Post published directly to ${res.page_name || 'Facebook Page'} (Post ID: ${res.meta_post_id}).`
          : `Post published directly to ${res?.page_name || 'Facebook Page'}.`,
      )
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setNotice('')
      setError(formatApiError(err, 'Unable to publish post to Facebook right now.'))
    },
  })

  const saveMutation = useMutation({
    mutationFn: (payload) => scheduledPostsApi.create(payload),
    onSuccess: (res, vars) => {
      setError('')
      resetComposer()
      invalidatePostQueries()
      setNotice(
        vars.status === 'draft'
          ? `Draft saved for ${res?.page_name || 'your Facebook Page'}.`
          : `Post scheduled for ${scheduleDate} at ${scheduleTime}.`,
      )
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setNotice('')
      setError(formatApiError(err, 'Unable to save post right now.'))
    },
  })

  const busy = publishMutation.isPending || saveMutation.isPending

  function handleAction(kind) {
    if (isViewer) {
      setError('Your workspace role is VIEWER (read-only). Ask an Owner/Admin for MODERATOR access to manage posts.')
      return
    }
    if (!selectedPage) {
      setError('Connect a Facebook Page first before creating or publishing posts.')
      setNotice('')
      return
    }
    if (!caption.trim() && !imageUrl.trim() && !linkUrl.trim()) {
      setError('Add a caption, image URL, or link URL before submitting.')
      setNotice('')
      return
    }
    setError('')
    setNotice('')

    if (kind === 'publish') {
      publishMutation.mutate({
        facebook_page_id: selectedPage.id,
        title: title.trim() || null,
        content: caption.trim(),
        media_url: imageUrl.trim() || null,
        link_url: linkUrl.trim() || null,
      })
      return
    }

    const isoTarget = new Date(`${scheduleDate}T${scheduleTime}:00`).toISOString()
    saveMutation.mutate({
      facebook_page_id: selectedPage.id,
      title: title.trim() || null,
      content: caption.trim() || linkUrl.trim() || '(Photo post)',
      media_url: imageUrl.trim() || linkUrl.trim() || null,
      scheduled_for: isoTarget,
      status: kind === 'draft' ? 'draft' : 'scheduled',
    })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Create Post"
        subtitle="Publish immediately to your connected Facebook Page or save as a draft/scheduled post."
        action={
          <StatusBadge
            status={isViewer ? 'neutral' : 'connected'}
            label={`Role: ${callerRole}`}
          />
        }
      />

      <div className="mj-surface-subtle flex items-start gap-2 rounded-xl px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
        <Info className="mt-0.5 h-4 w-4 shrink-0" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
        <span>
          Invited <strong>MODERATOR</strong> members can create, schedule, and publish real Facebook Page
          posts <strong>through MJ Management</strong> using the Owner&apos;s encrypted Page token.
          Inviting someone here does <strong>not</strong> assign a native Facebook Page role on{' '}
          <span className="font-mono">facebook.com</span>.
        </span>
      </div>

      {isViewer && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>VIEWER role is read-only and cannot publish or modify Facebook Page posts.</span>
        </div>
      )}

      {missingPostPermission && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              <strong>{selectedPage.name}</strong> is missing the{' '}
              <span className="font-mono">pages_manage_posts</span> permission. Ask the workspace Owner
              to reconnect the Page to enable real Facebook publishing.
            </span>
          </div>
          <Link to="/facebook-pages" className="rounded border border-current px-2.5 py-1 text-[11px]">
            Open Facebook Pages
          </Link>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            color: 'var(--text-primary)',
            borderColor: 'var(--border-strong)',
          }}
        >
          <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{notice}</span>
        </div>
      )}

      {pagesQuery.isLoading ? (
        <div className="mj-surface rounded-xl p-6 text-xs" style={{ color: 'var(--text-muted)' }}>
          Loading connected Facebook Pages...
        </div>
      ) : connectedPages.length === 0 ? (
        <EmptyState
          title="No connected Facebook Pages"
          description="Ask the workspace Owner to connect a Facebook Page with posting permissions first."
          action={
            <Link to="/facebook-pages" className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium">
              Go to Facebook Pages
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Composer */}
          <section className="mj-surface space-y-4 rounded-xl p-5 lg:col-span-7">
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Target Facebook Page
              </label>
              <FilterDropdown
                value={effectivePageId}
                onChange={setPageId}
                className="w-full"
                ariaLabel="Target page"
                options={connectedPages.map((p) => ({ value: p.id, label: p.name }))}
              />
            </div>

            <div>
              <label htmlFor="post-title" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Internal Title (optional)
              </label>
              <input
                id="post-title"
                type="text"
                maxLength={160}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Weekend Flash Offer"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label htmlFor="post-caption" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Post Caption
              </label>
              <textarea
                id="post-caption"
                rows={5}
                maxLength={5000}
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                placeholder="Write your Facebook Page post caption..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
              />
              <p className="mt-1 text-right text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                {caption.length} / 5000
              </p>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="post-image-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Image className="h-3.5 w-3.5" aria-hidden="true" />
                  Public Image URL (optional)
                </label>
                <input
                  id="post-image-url"
                  type="url"
                  value={imageUrl}
                  onChange={(e) => setImageUrl(e.target.value)}
                  placeholder="https://example.com/photo.jpg"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label htmlFor="post-link-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Link URL (optional)
                </label>
                <input
                  id="post-link-url"
                  type="url"
                  value={linkUrl}
                  onChange={(e) => setLinkUrl(e.target.value)}
                  placeholder="https://yourstore.com/product"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="post-sched-date" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Date
                </label>
                <input
                  id="post-sched-date"
                  type="date"
                  value={scheduleDate}
                  onChange={(e) => setScheduleDate(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label htmlFor="post-sched-time" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Time
                </label>
                <input
                  id="post-sched-time"
                  type="time"
                  value={scheduleTime}
                  onChange={(e) => setScheduleTime(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-2">
              <button
                type="button"
                disabled={busy || isViewer || missingPostPermission}
                onClick={() => handleAction('publish')}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{publishMutation.isPending ? 'Publishing...' : 'Publish Now'}</span>
              </button>
              <button
                type="button"
                disabled={busy || isViewer}
                onClick={() => handleAction('schedule')}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{saveMutation.isPending ? 'Saving...' : 'Schedule Post'}</span>
              </button>
              <button
                type="button"
                disabled={busy || isViewer}
                onClick={() => handleAction('draft')}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <FileEdit className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Save Draft</span>
              </button>
            </div>
          </section>

          {/* Live Preview */}
          <section className="mj-surface space-y-3 rounded-xl p-5 lg:col-span-5">
            <p className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
              Post Preview
            </p>
            <div className="mj-surface-subtle space-y-3 rounded-xl p-4">
              <div className="flex items-center gap-2.5">
                <div
                  className="flex h-9 w-9 items-center justify-center rounded-full text-xs font-semibold"
                  style={{
                    backgroundColor: 'var(--bg-inverse)',
                    color: 'var(--text-inverse)',
                  }}
                >
                  {(selectedPage?.name || 'P').slice(0, 1).toUpperCase()}
                </div>
                <div>
                  <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {selectedPage?.name || 'Facebook Page'}
                  </p>
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Just now · Public
                  </p>
                </div>
              </div>
              <p className="whitespace-pre-wrap text-xs leading-relaxed" style={{ color: 'var(--text-primary)' }}>
                {caption.trim() || 'Your post caption will appear here.'}
              </p>
              {imageUrl.trim() && (
                <img
                  src={imageUrl.trim()}
                  alt="Post preview"
                  className="max-h-60 w-full rounded-lg border object-cover"
                  style={{ borderColor: 'var(--border-subtle)' }}
                />
              )}
              {linkUrl.trim() && (
                <p className="truncate rounded-lg border px-2.5 py-1.5 font-mono text-[11px]" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  {linkUrl.trim()}
                </p>
              )}
            </div>
            <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              Note: Scheduled posts are saved in your workspace queue; automatic timed cron publishing
              is deferred until a background publisher worker is enabled. Use <strong>Publish Now</strong>{' '}
              for immediate live Facebook posting.
            </p>
          </section>
        </div>
      )}

      <LimitReachedModal
        open={Boolean(limitError)}
        limitError={limitError}
        onClose={() => setLimitError(null)}
      />
    </div>
  )
}
