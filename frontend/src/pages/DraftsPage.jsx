import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  AlertTriangle,
  Calendar,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Edit2,
  FileEdit,
  FileText,
  Image as ImageIcon,
  Link2,
  Plus,
  RefreshCw,
  Send,
  Trash2,
  User,
  X,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import ConfirmDialog from '../components/ConfirmDialog'
import DatePicker from '../components/DatePicker'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import LimitReachedModal from '../components/LimitReachedModal'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import TimePicker from '../components/TimePicker'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { extractLimitError } from '../services/billingApi'
import { pagesApi } from '../services/pagesApi'
import { scheduledPostsApi } from '../services/scheduledPostsApi'
import { teamApi } from '../services/teamApi'
import { EASE_SMOOTH } from '../utils/motion'

const PAGE_SIZE = 12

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
  return dt.toLocaleString('en-US', {
    timeZone: 'Asia/Dhaka',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

function todayLocalISO() {
  const dt = new Date()
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function defaultScheduleDate() {
  const dt = new Date()
  dt.setDate(dt.getDate() + 1)
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function toLocalDateAndTime(iso) {
  if (!iso) return { date: defaultScheduleDate(), time: '18:00' }
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime()) || dt.getTime() <= Date.now()) {
    return { date: defaultScheduleDate(), time: '18:00' }
  }
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  return { date: `${y}-${m}-${d}`, time: `${hh}:${mm}` }
}

function PostTypeBadge({ type }) {
  const normalized = String(type || 'text').toLowerCase()
  const Icon = normalized === 'image' ? ImageIcon : normalized === 'link' ? Link2 : FileText
  const label = normalized === 'image' ? 'Image' : normalized === 'link' ? 'Link' : 'Text'
  return (
    <span
      className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider"
      style={{
        borderColor: 'var(--border-subtle)',
        backgroundColor: 'var(--bg-subtle)',
        color: 'var(--text-secondary)',
      }}
    >
      <Icon className="h-2.5 w-2.5" aria-hidden="true" />
      {label}
    </span>
  )
}

function DraftThumbnail({ src, alt }) {
  const [failed, setFailed] = useState(false)
  if (failed || !src) {
    return (
      <div
        className="flex h-36 w-full items-center justify-center rounded-lg border text-[11px]"
        style={{
          borderColor: 'var(--border-subtle)',
          backgroundColor: 'var(--bg-subtle)',
          color: 'var(--text-muted)',
        }}
      >
        <ImageIcon className="mr-1.5 h-4 w-4" aria-hidden="true" />
        Image preview unavailable
      </div>
    )
  }
  return (
    <img
      src={src}
      alt={alt}
      loading="lazy"
      onError={() => setFailed(true)}
      className="h-36 w-full rounded-lg border object-cover"
      style={{ borderColor: 'var(--border-subtle)' }}
    />
  )
}

function DraftCardSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
      {Array.from({ length: 6 }).map((_, idx) => (
        <div key={idx} className="mj-surface animate-pulse space-y-3 rounded-xl p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="h-4 w-2/3 rounded" style={{ backgroundColor: 'var(--bg-subtle)' }} />
            <div className="h-5 w-14 rounded-full" style={{ backgroundColor: 'var(--bg-subtle)' }} />
          </div>
          <div className="h-24 w-full rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }} />
          <div className="h-3 w-full rounded" style={{ backgroundColor: 'var(--bg-subtle)' }} />
          <div className="h-3 w-1/2 rounded" style={{ backgroundColor: 'var(--bg-subtle)' }} />
        </div>
      ))}
    </div>
  )
}

function createClientIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `dup-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

export default function DraftsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [search, setSearch] = useState('')
  const [pageFilter, setPageFilter] = useState('all')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [sort, setSort] = useState('newest')
  const [currentPage, setCurrentPage] = useState(1)

  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [limitError, setLimitError] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [publishTarget, setPublishTarget] = useState(null)
  const [scheduleTarget, setScheduleTarget] = useState(null)
  const [scheduleDate, setScheduleDate] = useState(() => defaultScheduleDate())
  const [scheduleTime, setScheduleTime] = useState('18:00')
  const [schedulePageId, setSchedulePageId] = useState('')
  const [busyId, setBusyId] = useState('')

  const teamQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })
  const isViewer = (teamQuery.data?.role || 'OWNER') === 'VIEWER'

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })
  const pages = pagesQuery.data?.items || []
  const connectedPages = pages.filter((p) => p.is_connected && p.connection_status !== 'disconnected')

  const draftsQuery = useQuery({
    queryKey: [
      'customer',
      user?.id,
      'scheduled-posts',
      'drafts',
      currentPage,
      search.trim(),
      pageFilter,
      dateFrom,
      dateTo,
      sort,
    ],
    queryFn: ({ signal }) =>
      scheduledPostsApi.list(
        {
          status: 'draft',
          page: currentPage,
          page_size: PAGE_SIZE,
          sort,
          ...(search.trim() ? { search: search.trim() } : {}),
          ...(pageFilter !== 'all' ? { facebook_page_id: pageFilter } : {}),
          ...(dateFrom ? { date_from: dateFrom } : {}),
          ...(dateTo ? { date_to: dateTo } : {}),
        },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
  })

  function invalidatePostQueries() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  function clearFilters() {
    setSearch('')
    setPageFilter('all')
    setDateFrom('')
    setDateTo('')
    setSort('newest')
    setCurrentPage(1)
  }

  const duplicateMutation = useMutation({
    mutationFn: ({ id, idempotencyKey }) => scheduledPostsApi.duplicate(id, idempotencyKey),
    onMutate: ({ id }) => {
      setBusyId(id)
      setErrorMsg('')
      setNotice('')
    },
    onSuccess: (res) => {
      setNotice(`Draft duplicated as "${res?.title || 'Untitled Draft (Copy)'}".`)
      invalidatePostQueries()
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setErrorMsg(formatApiError(err, 'Unable to duplicate draft.'))
    },
    onSettled: () => setBusyId(''),
  })

  const publishMutation = useMutation({
    mutationFn: (id) => scheduledPostsApi.publishPost(id),
    onMutate: (id) => {
      setBusyId(id)
      setErrorMsg('')
      setNotice('')
    },
    onSuccess: (res) => {
      setPublishTarget(null)
      setNotice(
        res?.meta_post_id
          ? `Published to ${res.page_name || 'Facebook Page'} (Post ID: ${res.meta_post_id}).`
          : `Draft published to ${res?.page_name || 'Facebook Page'}.`,
      )
      invalidatePostQueries()
    },
    onError: (err) => {
      setPublishTarget(null)
      setErrorMsg(formatApiError(err, 'Unable to publish draft to Facebook.'))
      invalidatePostQueries()
    },
    onSettled: () => setBusyId(''),
  })

  const scheduleMutation = useMutation({
    mutationFn: ({ id, payload }) => scheduledPostsApi.update(id, payload),
    onMutate: ({ id }) => {
      setBusyId(id)
      setErrorMsg('')
      setNotice('')
    },
    onSuccess: (res) => {
      setScheduleTarget(null)
      setNotice(`Draft scheduled for ${res?.page_name || 'your Facebook Page'}.`)
      invalidatePostQueries()
    },
    onError: (err) => {
      setErrorMsg(formatApiError(err, 'Unable to schedule draft.'))
    },
    onSettled: () => setBusyId(''),
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => scheduledPostsApi.remove(id),
    onMutate: (id) => {
      setBusyId(id)
      setErrorMsg('')
      setNotice('')
    },
    onSuccess: () => {
      setDeleteTarget(null)
      setNotice('Draft deleted.')
      invalidatePostQueries()
    },
    onError: (err) => {
      setDeleteTarget(null)
      setErrorMsg(formatApiError(err, 'Unable to delete draft.'))
    },
    onSettled: () => setBusyId(''),
  })

  const anyBusy =
    duplicateMutation.isPending ||
    publishMutation.isPending ||
    scheduleMutation.isPending ||
    deleteMutation.isPending

  function openScheduleModal(draft) {
    const dt = toLocalDateAndTime(draft.scheduled_for)
    setScheduleDate(dt.date)
    setScheduleTime(dt.time)
    setSchedulePageId(draft.facebook_page_id || connectedPages[0]?.id || '')
    setScheduleTarget(draft)
  }

  function handleConfirmSchedule() {
    if (!scheduleTarget) return
    if (!schedulePageId) {
      setErrorMsg('Select a connected Facebook Page before scheduling.')
      return
    }
    const isoTarget = new Date(`${scheduleDate}T${scheduleTime}:00`).toISOString()
    scheduleMutation.mutate({
      id: scheduleTarget.id,
      payload: {
        status: 'scheduled',
        facebook_page_id: schedulePageId,
        scheduled_for: isoTarget,
      },
    })
  }

  const drafts = draftsQuery.data?.items || []
  const total = draftsQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const hasActiveFilters = Boolean(search.trim() || pageFilter !== 'all' || dateFrom || dateTo)

  return (
    <div className="space-y-5">
      <PageHeader
        title="Drafts"
        subtitle="Manage saved Facebook post drafts, edit them in the composer, duplicate, schedule, or publish now."
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => draftsQuery.refetch()}
              disabled={draftsQuery.isFetching}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${draftsQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
              <span>Refresh</span>
            </button>
            {!isViewer && (
              <Link
                to="/create-post"
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Create Post</span>
              </Link>
            )}
          </div>
        }
      />

      {isViewer && (
        <div
          role="status"
          className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>VIEWER role is read-only. You can browse drafts, but cannot edit, duplicate, schedule, publish, or delete them.</span>
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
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

      {/* Filter Toolbar */}
      <div className="mj-surface space-y-3 rounded-xl p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <span className="text-xs font-medium tabular-nums" style={{ color: 'var(--text-secondary)' }}>
            {total} draft{total === 1 ? '' : 's'}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={search}
              onChange={(val) => {
                setSearch(val)
                setCurrentPage(1)
              }}
              placeholder="Search title or caption..."
              className="w-full sm:w-56"
            />
            <FilterDropdown
              value={pageFilter}
              onChange={(val) => {
                setPageFilter(val)
                setCurrentPage(1)
              }}
              ariaLabel="Filter drafts by Facebook Page"
              options={[
                { value: 'all', label: 'All Facebook Pages' },
                ...pages.map((p) => ({ value: p.id, label: p.name })),
              ]}
            />
            <FilterDropdown
              value={sort}
              onChange={(val) => {
                setSort(val)
                setCurrentPage(1)
              }}
              ariaLabel="Sort drafts"
              options={[
                { value: 'newest', label: 'Newest updated' },
                { value: 'oldest', label: 'Oldest updated' },
              ]}
            />
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-2.5 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
          <div className="w-full sm:w-44">
            <label htmlFor="draft-date-from" className="mb-1 block text-[11px] font-medium" style={{ color: 'var(--text-muted)' }}>
              Updated from
            </label>
            <DatePicker
              id="draft-date-from"
              value={dateFrom}
              onChange={(val) => {
                setDateFrom(val)
                setCurrentPage(1)
              }}
            />
          </div>
          <div className="w-full sm:w-44">
            <label htmlFor="draft-date-to" className="mb-1 block text-[11px] font-medium" style={{ color: 'var(--text-muted)' }}>
              Updated to
            </label>
            <DatePicker
              id="draft-date-to"
              value={dateTo}
              onChange={(val) => {
                setDateTo(val)
                setCurrentPage(1)
              }}
            />
          </div>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={clearFilters}
              className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-3 py-2 text-xs cursor-pointer"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              Clear filters
            </button>
          )}
        </div>
      </div>

      {/* Main Content */}
      {draftsQuery.isLoading ? (
        <DraftCardSkeleton />
      ) : draftsQuery.isError ? (
        <div className="mj-surface flex flex-col items-center justify-center gap-3 rounded-xl p-10 text-center">
          <AlertTriangle className="h-7 w-7" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
          <div className="space-y-1">
            <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Unable to load drafts
            </p>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              {formatApiError(draftsQuery.error, 'A server error occurred while fetching your workspace drafts.')}
            </p>
          </div>
          <button
            type="button"
            onClick={() => draftsQuery.refetch()}
            className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : drafts.length === 0 ? (
        <EmptyState
          icon={FileEdit}
          title={hasActiveFilters ? 'No matching drafts' : 'No drafts saved yet'}
          description={
            hasActiveFilters
              ? 'Try clearing your search, page, or date filters.'
              : 'Create a Facebook post and click Save Draft to store it here.'
          }
          action={
            hasActiveFilters ? (
              <button
                type="button"
                onClick={clearFilters}
                className="mj-btn-secondary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
              >
                Clear Filters
              </button>
            ) : !isViewer ? (
              <Link to="/create-post" className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium">
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                Create Post
              </Link>
            ) : null
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {drafts.map((draft, idx) => {
            const isRowBusy = anyBusy && busyId === draft.id
            const displayTitle = (draft.title || '').trim() || 'Untitled Draft'
            const postType = draft.post_type || 'text'
            return (
              <motion.article
                key={draft.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.22, delay: Math.min(idx * 0.03, 0.18), ease: EASE_SMOOTH }}
                className="mj-surface flex flex-col justify-between gap-4 rounded-xl p-4"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <h3 className="truncate text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {displayTitle}
                      </h3>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <PostTypeBadge type={postType} />
                        <span className="truncate text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {draft.page_name || 'Unassigned Page'}
                        </span>
                      </div>
                    </div>
                    <StatusBadge status="pending" label="Draft" />
                  </div>

                  {postType === 'image' && draft.media_url && (
                    <DraftThumbnail src={draft.media_url} alt={displayTitle} />
                  )}

                  {postType === 'link' && draft.media_url && (
                    <a
                      href={draft.media_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-1.5 truncate rounded-lg border px-2.5 py-1.5 font-mono text-[11px] hover:underline"
                      style={{
                        borderColor: 'var(--border-subtle)',
                        backgroundColor: 'var(--bg-subtle)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      <Link2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <span className="truncate">{draft.media_url}</span>
                    </a>
                  )}

                  <p className="line-clamp-3 whitespace-pre-wrap text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                    {draft.content}
                  </p>

                  <div className="space-y-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    <p className="tabular-nums">Updated: {formatDateTime(draft.updated_at || draft.created_at)}</p>
                    <p className="flex items-center gap-1 truncate">
                      <User className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <span className="truncate">{draft.created_by_name || 'Workspace Member'}</span>
                    </p>
                  </div>
                </div>

                {!isViewer && (
                  <div className="flex flex-wrap gap-1.5 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
                    <Link
                      to={`/create-post?draft=${draft.id}`}
                      className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium"
                    >
                      <Edit2 className="h-3 w-3" aria-hidden="true" />
                      Edit
                    </Link>
                    <button
                      type="button"
                      disabled={anyBusy}
                      onClick={() => duplicateMutation.mutate({ id: draft.id, idempotencyKey: createClientIdempotencyKey() })}
                      className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Copy className="h-3 w-3" aria-hidden="true" />
                      {isRowBusy && duplicateMutation.isPending ? 'Copying...' : 'Duplicate'}
                    </button>
                    <button
                      type="button"
                      disabled={anyBusy}
                      onClick={() => setPublishTarget(draft)}
                      className="mj-btn-primary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Send className="h-3 w-3" aria-hidden="true" />
                      Publish Now
                    </button>
                    <button
                      type="button"
                      disabled={anyBusy}
                      onClick={() => openScheduleModal(draft)}
                      className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Calendar className="h-3 w-3" aria-hidden="true" />
                      Schedule
                    </button>
                    <button
                      type="button"
                      disabled={anyBusy}
                      onClick={() => setDeleteTarget(draft)}
                      aria-label="Delete draft"
                      className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      Delete
                    </button>
                  </div>
                )}
              </motion.article>
            )
          })}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="mj-surface flex items-center justify-between rounded-xl px-4 py-3 text-xs">
          <span className="tabular-nums" style={{ color: 'var(--text-secondary)' }}>
            Page {currentPage} of {totalPages}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={currentPage <= 1 || draftsQuery.isFetching}
              onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
              className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 cursor-pointer disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Prev
            </button>
            <button
              type="button"
              disabled={currentPage >= totalPages || draftsQuery.isFetching}
              onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
              className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 cursor-pointer disabled:opacity-40"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {/* Schedule Modal */}
      <Modal
        open={Boolean(scheduleTarget)}
        onClose={() => !scheduleMutation.isPending && setScheduleTarget(null)}
        title="Schedule Draft"
        footer={
          <>
            <button
              type="button"
              disabled={scheduleMutation.isPending}
              onClick={() => setScheduleTarget(null)}
              className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={scheduleMutation.isPending || connectedPages.length === 0}
              onClick={handleConfirmSchedule}
              className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              {scheduleMutation.isPending ? 'Scheduling...' : 'Confirm Schedule'}
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            Scheduling <strong>{scheduleTarget?.title || 'Untitled Draft'}</strong>
          </p>
          <div>
            <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              Facebook Page
            </label>
            <FilterDropdown
              value={schedulePageId}
              onChange={setSchedulePageId}
              className="w-full"
              ariaLabel="Select Facebook Page for schedule"
              options={connectedPages.map((p) => ({ value: p.id, label: p.name }))}
            />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="draft-sched-date" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Date
              </label>
              <DatePicker
                id="draft-sched-date"
                value={scheduleDate}
                onChange={setScheduleDate}
                minDate={todayLocalISO()}
                disabled={scheduleMutation.isPending}
              />
            </div>
            <div>
              <label htmlFor="draft-sched-time" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Time
              </label>
              <TimePicker
                id="draft-sched-time"
                value={scheduleTime}
                onChange={setScheduleTime}
                disabled={scheduleMutation.isPending}
              />
            </div>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(publishTarget)}
        onClose={() => !publishMutation.isPending && setPublishTarget(null)}
        title="Publish Draft Now?"
        description={`Publish "${publishTarget?.title || 'Untitled Draft'}" immediately to ${publishTarget?.page_name || 'the assigned Facebook Page'}?`}
        confirmLabel={publishMutation.isPending ? 'Publishing...' : 'Publish Now'}
        onConfirm={() => publishTarget && publishMutation.mutate(publishTarget.id)}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => !deleteMutation.isPending && setDeleteTarget(null)}
        title="Delete Draft?"
        description={`Permanently delete "${deleteTarget?.title || 'Untitled Draft'}" from your workspace?`}
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
      />

      <LimitReachedModal
        open={Boolean(limitError)}
        limitError={limitError}
        onClose={() => setLimitError(null)}
      />
    </div>
  )
}
