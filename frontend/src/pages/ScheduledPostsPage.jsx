import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CalendarClock, Check, Edit2, Plus, RefreshCw, Trash2 } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import FilterDropdown from '../components/FilterDropdown'
import LimitReachedModal from '../components/LimitReachedModal'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import UsageMeter from '../components/UsageMeter'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { billingApi, extractLimitError } from '../services/billingApi'
import { pagesApi } from '../services/pagesApi'
import { scheduledPostsApi } from '../services/scheduledPostsApi'

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

function formatDateTime(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function toLocalDateTimeInput(iso) {
  if (!iso) {
    const dt = new Date(Date.now() + 60 * 60 * 1000)
    const offset = dt.getTimezoneOffset() * 60000
    return new Date(dt.getTime() - offset).toISOString().slice(0, 16)
  }
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  const offset = dt.getTimezoneOffset() * 60000
  return new Date(dt.getTime() - offset).toISOString().slice(0, 16)
}

function postBadgeType(status) {
  if (status === 'published' || status === 'posted') return 'connected'
  if (status === 'scheduled' || status === 'pending' || status === 'draft') return 'pending'
  if (status === 'failed' || status === 'cancelled') return 'failed'
  return 'neutral'
}

export default function ScheduledPostsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [search, setSearch] = useState('')
  const [pageFilter, setPageFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [limitError, setLimitError] = useState(null)

  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({
    facebook_page_id: '',
    title: '',
    content: '',
    media_url: '',
    scheduled_for: toLocalDateTimeInput(),
  })
  const [createError, setCreateError] = useState('')

  const [editing, setEditing] = useState(null)
  const [editError, setEditError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState(null)

  const postsQuery = useQuery({
    queryKey: ['customer', user?.id, 'scheduled-posts', pageFilter, statusFilter],
    queryFn: ({ signal }) =>
      scheduledPostsApi.list(
        {
          ...(pageFilter !== 'all' ? { facebook_page_id: pageFilter } : {}),
          ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
        },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
  })

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const usageQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-usage'],
    queryFn: ({ signal }) => billingApi.getUsage({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  const createMutation = useMutation({
    mutationFn: (payload) => scheduledPostsApi.create(payload),
    onSuccess: () => {
      setCreateError('')
      setCreateOpen(false)
      setCreateForm({
        facebook_page_id: '',
        title: '',
        content: '',
        media_url: '',
        scheduled_for: toLocalDateTimeInput(),
      })
      setNotice('Scheduled post created.')
      invalidateAll()
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setCreateOpen(false)
        setLimitError(parsed)
        return
      }
      // Preserve form inputs on error
      setCreateError(formatApiError(err, 'Unable to schedule post. Please review your fields.'))
    },
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => scheduledPostsApi.update(id, payload),
    onSuccess: () => {
      setEditError('')
      setEditing(null)
      setNotice('Scheduled post updated.')
      invalidateAll()
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setEditError(formatApiError(err, 'Unable to update scheduled post.'))
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => scheduledPostsApi.remove(id),
    onSuccess: () => {
      setErrorMsg('')
      setNotice('Scheduled post removed.')
      invalidateAll()
    },
    onError: (err) => {
      setErrorMsg(formatApiError(err, 'Unable to delete scheduled post.'))
    },
  })

  const posts = useMemo(() => {
    const raw = postsQuery.data
    if (Array.isArray(raw)) return raw
    return raw?.items || []
  }, [postsQuery.data])

  const pages = useMemo(() => {
    const raw = pagesQuery.data
    if (Array.isArray(raw)) return raw
    return raw?.items || raw?.pages || []
  }, [pagesQuery.data])

  const pageNameById = useMemo(() => {
    const map = {}
    pages.forEach((p) => {
      map[String(p.id)] = p.page_name || p.name || p.id
    })
    return map
  }, [pages])

  const postQuota = useMemo(() => {
    const metrics = usageQuery.data?.metrics || []
    return (
      metrics.find(
        (m) => m.metric === 'scheduled_posts' || m.metric === 'scheduled_posts_per_month',
      ) || null
    )
  }, [usageQuery.data])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return posts
    return posts.filter((p) => {
      const title = String(p.title || '').toLowerCase()
      const content = String(p.content || p.caption || '').toLowerCase()
      const pageName = String(
        p.page_name || pageNameById[String(p.facebook_page_id)] || '',
      ).toLowerCase()
      return title.includes(q) || content.includes(q) || pageName.includes(q)
    })
  }, [posts, search, pageNameById])

  function openCreateModal() {
    setCreateError('')
    if (!createForm.facebook_page_id && pages.length > 0) {
      setCreateForm((f) => ({ ...f, facebook_page_id: String(pages[0].id) }))
    }
    setCreateOpen(true)
  }

  function handleCreateSubmit(e) {
    e.preventDefault()
    if (!createForm.content.trim()) {
      setCreateError('Post caption / content is required.')
      return
    }
    const isoDate = createForm.scheduled_for
      ? new Date(createForm.scheduled_for).toISOString()
      : null
    if (!isoDate) {
      setCreateError('Please select a valid scheduled date and time.')
      return
    }
    setCreateError('')
    createMutation.mutate({
      facebook_page_id: createForm.facebook_page_id || null,
      title: createForm.title.trim() || null,
      content: createForm.content.trim(),
      media_url: createForm.media_url.trim() || null,
      scheduled_for: isoDate,
      status: 'scheduled',
    })
  }

  function handleEditSubmit(e) {
    e.preventDefault()
    if (!editing) return
    if (!editing.content.trim()) {
      setEditError('Post caption / content is required.')
      return
    }
    const isoDate = editing.scheduled_for ? new Date(editing.scheduled_for).toISOString() : null
    if (!isoDate) {
      setEditError('Please choose a valid scheduled date and time.')
      return
    }
    setEditError('')
    updateMutation.mutate({
      id: editing.id,
      payload: {
        facebook_page_id: editing.facebook_page_id || null,
        title: editing.title?.trim() || null,
        content: editing.content.trim(),
        media_url: editing.media_url?.trim() || null,
        scheduled_for: isoDate,
      },
    })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Scheduled Posts"
        subtitle="Create, edit, and manage posts queued for your Facebook Pages."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                postsQuery.refetch()
                usageQuery.refetch()
              }}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Refresh
            </button>
            <button
              type="button"
              onClick={openCreateModal}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Schedule Post</span>
            </button>
          </div>
        }
      />

      {postQuota && (
        <section className="mj-surface rounded-xl p-4">
          <UsageMeter
            label={postQuota.label || 'Scheduled Posts / Month'}
            period={postQuota.period || 'monthly'}
            used={postQuota.used}
            limit={postQuota.limit}
            unlimited={postQuota.unlimited}
            notIncluded={postQuota.not_included}
            resetAt={postQuota.reset_at}
          />
        </section>
      )}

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

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="Search scheduled posts..."
          className="min-w-[200px] flex-1"
        />
        <FilterDropdown
          value={pageFilter}
          onChange={setPageFilter}
          ariaLabel="Filter by page"
          options={[
            { value: 'all', label: 'All Connected Pages' },
            ...pages.map((p) => ({ value: String(p.id), label: p.page_name || p.name || p.id })),
          ]}
        />
        <FilterDropdown
          value={statusFilter}
          onChange={setStatusFilter}
          ariaLabel="Filter by status"
          options={[
            { value: 'all', label: 'All Statuses' },
            { value: 'scheduled', label: 'Scheduled' },
            { value: 'draft', label: 'Draft' },
            { value: 'published', label: 'Published' },
            { value: 'failed', label: 'Failed' },
          ]}
        />
      </div>

      {postsQuery.isLoading && !postsQuery.data ? (
        <TableSkeleton rows={4} columns={5} />
      ) : (
        <DataTable
          rows={filtered}
          rowKey={(row) => row.id}
          emptyIcon={CalendarClock}
          emptyTitle="No scheduled posts"
          emptyDescription="Schedule a post to manage your upcoming Page publishing queue here."
          columns={[
            {
              key: 'content',
              label: 'Post Preview',
              render: (row) => (
                <div className="max-w-md space-y-0.5">
                  <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {row.title || 'Untitled post'}
                  </p>
                  <p className="line-clamp-2 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {row.content || row.caption || '—'}
                  </p>
                </div>
              ),
            },
            {
              key: 'page',
              label: 'Target Page',
              className: 'whitespace-nowrap',
              render: (row) => (
                <span style={{ color: 'var(--text-secondary)' }}>
                  {row.page_name || pageNameById[String(row.facebook_page_id)] || 'Unassigned'}
                </span>
              ),
            },
            {
              key: 'scheduled_for',
              label: 'Scheduled For',
              className: 'whitespace-nowrap tabular-nums',
              render: (row) => (
                <span style={{ color: 'var(--text-secondary)' }}>
                  {formatDateTime(row.scheduled_for)}
                </span>
              ),
            },
            {
              key: 'status',
              label: 'Status',
              render: (row) => (
                <StatusBadge status={postBadgeType(row.status)} label={row.status || 'scheduled'} />
              ),
            },
            {
              key: 'actions',
              label: 'Actions',
              render: (row) => (
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setEditError('')
                      setEditing({
                        id: row.id,
                        facebook_page_id: row.facebook_page_id ? String(row.facebook_page_id) : '',
                        title: row.title || '',
                        content: row.content || row.caption || '',
                        media_url: row.media_url || '',
                        scheduled_for: toLocalDateTimeInput(row.scheduled_for),
                      })
                    }}
                    className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                  >
                    <Edit2 className="h-3 w-3" aria-hidden="true" />
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(row)}
                    className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                  >
                    <Trash2 className="h-3 w-3" aria-hidden="true" />
                    Delete
                  </button>
                </div>
              ),
            },
          ]}
        />
      )}

      {/* Create Scheduled Post Modal */}
      <Modal
        open={createOpen}
        onClose={() => {
          setCreateError('')
          setCreateOpen(false)
        }}
        title="Schedule New Post"
        subtitle="Counts toward your monthly scheduled post quota."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleCreateSubmit} className="space-y-3 text-xs">
          {createError && (
            <div
              id="create-post-error"
              role="alert"
              className="flex items-start gap-2 rounded-lg border px-3 py-2"
              style={{
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }}
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{createError}</span>
            </div>
          )}

          <div>
            <label
              htmlFor="sp-create-page"
              className="mb-1 block font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Target Facebook Page
            </label>
            <select
              id="sp-create-page"
              value={createForm.facebook_page_id}
              onChange={(e) => setCreateForm((f) => ({ ...f, facebook_page_id: e.target.value }))}
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            >
              <option value="">Select a connected Page (optional)</option>
              {pages.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.page_name || p.name || p.id}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="sp-create-title"
              className="mb-1 block font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Title (optional)
            </label>
            <input
              id="sp-create-title"
              type="text"
              value={createForm.title}
              onChange={(e) => setCreateForm((f) => ({ ...f, title: e.target.value }))}
              placeholder="Internal label for this post"
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div>
            <label
              htmlFor="sp-create-content"
              className="mb-1 block font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Caption / Content (required)
            </label>
            <textarea
              id="sp-create-content"
              rows={4}
              required
              aria-describedby={createError ? 'create-post-error' : undefined}
              value={createForm.content}
              onChange={(e) => setCreateForm((f) => ({ ...f, content: e.target.value }))}
              placeholder="Write your Facebook post caption (English or বাংলা)..."
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="sp-create-when"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Scheduled Date &amp; Time
              </label>
              <input
                id="sp-create-when"
                type="datetime-local"
                required
                value={createForm.scheduled_for}
                onChange={(e) => setCreateForm((f) => ({ ...f, scheduled_for: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label
                htmlFor="sp-create-media"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Media URL (optional)
              </label>
              <input
                id="sp-create-media"
                type="url"
                value={createForm.media_url}
                onChange={(e) => setCreateForm((f) => ({ ...f, media_url: e.target.value }))}
                placeholder="https://..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
            >
              {createMutation.isPending ? 'Scheduling...' : 'Schedule Post'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Edit Scheduled Post Modal (allowed even at monthly limit) */}
      <Modal
        open={Boolean(editing)}
        onClose={() => {
          setEditError('')
          setEditing(null)
        }}
        title="Edit Scheduled Post"
        maxWidthClass="max-w-lg"
      >
        {editing && (
          <form onSubmit={handleEditSubmit} className="space-y-3 text-xs">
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
                htmlFor="sp-edit-title"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Title
              </label>
              <input
                id="sp-edit-title"
                type="text"
                value={editing.title}
                onChange={(e) => setEditing((p) => ({ ...p, title: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label
                htmlFor="sp-edit-content"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Caption / Content
              </label>
              <textarea
                id="sp-edit-content"
                rows={4}
                required
                value={editing.content}
                onChange={(e) => setEditing((p) => ({ ...p, content: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="sp-edit-when"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Scheduled Date &amp; Time
                </label>
                <input
                  id="sp-edit-when"
                  type="datetime-local"
                  required
                  value={editing.scheduled_for}
                  onChange={(e) => setEditing((p) => ({ ...p, scheduled_for: e.target.value }))}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label
                  htmlFor="sp-edit-media"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Media URL
                </label>
                <input
                  id="sp-edit-media"
                  type="url"
                  value={editing.media_url}
                  onChange={(e) => setEditing((p) => ({ ...p, media_url: e.target.value }))}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={updateMutation.isPending}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {updateMutation.isPending ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Scheduled Post?"
        description={`Delete "${deleteTarget?.title || 'this scheduled post'}" from your queue?`}
        confirmLabel="Delete Post"
        onConfirm={() => {
          if (deleteTarget?.id) deleteMutation.mutate(deleteTarget.id)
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
