import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  Edit2,
  ExternalLink,
  Film,
  Image,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import Tabs from '../components/Tabs'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { pagesApi } from '../services/pagesApi'
import { formatPostStatusLabel, scheduledPostsApi } from '../services/scheduledPostsApi'

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const IMAGE_EXT_RE = /\.(jpg|jpeg|png|gif|webp|bmp)(\?|#|$)/i
const VIDEO_EXT_RE = /\.(mp4|mov|webm|avi|mpeg)(\?|#|$)/i
const FB_CDN_RE = /fbcdn\.net|scontent/i

function pad(n) {
  return String(n).padStart(2, '0')
}

function toIsoDate(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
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

function formatTimeOnly(iso) {
  if (!iso) return ''
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

function isPreviewImage(url) {
  if (!url) return false
  return (
    IMAGE_EXT_RE.test(url) ||
    FB_CDN_RE.test(url) ||
    /[?&](format|fm|ext)=(jpg|jpeg|png|gif|webp|bmp)\b/i.test(url)
  )
}

function isPreviewVideo(url) {
  if (!url) return false
  return VIDEO_EXT_RE.test(url)
}

function statusBadgeType(status) {
  if (status === 'published') return 'connected'
  if (status === 'scheduled' || status === 'draft' || status === 'publishing') return 'pending'
  if (status === 'failed' || status === 'needs_review') return 'failed'
  return 'neutral'
}

function postChipStyle(status) {
  if (status === 'published') {
    return {
      backgroundColor: 'var(--bg-inverse)',
      color: 'var(--text-inverse)',
      borderColor: 'var(--bg-inverse)',
    }
  }
  if (status === 'scheduled' || status === 'publishing') {
    return {
      backgroundColor: 'var(--bg-offwhite)',
      color: 'var(--text-on-offwhite)',
      borderColor: 'var(--border-strong)',
    }
  }
  return {
    backgroundColor: 'var(--bg-subtle)',
    color: 'var(--text-secondary)',
    borderColor: 'var(--border-subtle)',
  }
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return fallback
}

export default function ContentCalendarPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [today] = useState(() => new Date())
  const [view, setView] = useState('month')
  const [cursorDate, setCursorDate] = useState(() => new Date())
  const [selectedPage, setSelectedPage] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [selectedPost, setSelectedPost] = useState(null)
  const [editingPost, setEditingPost] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: 30_000,
  })

  const postsQuery = useQuery({
    queryKey: ['customer', user?.id, 'scheduled-posts', 'calendar', selectedPage, statusFilter],
    queryFn: ({ signal }) =>
      scheduledPostsApi.list(
        {
          page_size: 100,
          ...(selectedPage !== 'all' ? { facebook_page_id: selectedPage } : {}),
          ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
        },
        { signal },
      ),
    staleTime: 5_000,
    refetchInterval: 10_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  const editMutation = useMutation({
    mutationFn: ({ id, payload }) => scheduledPostsApi.update(id, payload),
    onSuccess: (res) => {
      setErrorMsg('')
      setEditingPost(null)
      setSelectedPost((prev) =>
        prev?.id === res.id
          ? {
              ...prev,
              ...res,
              displayTitle: res.title || String(res.content || '').slice(0, 48) || 'Facebook post',
            }
          : prev,
      )
      setNotice(
        res?.updated_on_facebook
          ? 'Post updated on both MJ Management and Facebook Page.'
          : 'Post updated in MJ Management.',
      )
      invalidateAll()
    },
    onError: (err) => {
      setErrorMsg(formatApiError(err, 'Unable to update post right now.'))
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => scheduledPostsApi.remove(id),
    onSuccess: (res) => {
      setErrorMsg('')
      setDeleteTarget(null)
      setSelectedPost(null)
      if (res?.deleted_on_facebook) {
        setNotice('Post deleted from both MJ Management and Facebook Page.')
      } else if (res?.facebook_warning) {
        setNotice(`Removed from MJ Management. ${res.facebook_warning}`)
      } else {
        setNotice('Post deleted.')
      }
      invalidateAll()
    },
    onError: (err) => {
      setDeleteTarget(null)
      setErrorMsg(formatApiError(err, 'Unable to delete post right now.'))
    },
  })

  const posts = useMemo(() => {
    const raw = postsQuery.data?.items || []
    return raw.map((post) => {
      const eventIso = post.published_at || post.scheduled_for || post.created_at
      const eventDate = eventIso ? new Date(eventIso) : null
      const dateKey =
        eventDate && !Number.isNaN(eventDate.getTime()) ? toIsoDate(eventDate) : ''
      return {
        ...post,
        eventIso,
        date: dateKey,
        displayTitle: post.title || String(post.content || '').slice(0, 42) || 'Facebook post',
        fbUrl: post.meta_post_id ? `https://www.facebook.com/${post.meta_post_id}` : null,
      }
    })
  }, [postsQuery.data])

  const postsByDate = useMemo(() => {
    const map = new Map()
    for (const post of posts) {
      if (!post.date) continue
      const list = map.get(post.date) || []
      list.push(post)
      map.set(post.date, list)
    }
    return map
  }, [posts])

  const year = cursorDate.getFullYear()
  const month = cursorDate.getMonth()
  const monthLabel = cursorDate.toLocaleString(undefined, { month: 'long', year: 'numeric' })
  const todayIso = toIsoDate(today)

  const monthCells = useMemo(() => {
    const firstDay = new Date(year, month, 1).getDay()
    const daysInMonth = new Date(year, month + 1, 0).getDate()
    const cells = []
    for (let i = 0; i < firstDay; i += 1) cells.push(null)
    for (let d = 1; d <= daysInMonth; d += 1) {
      cells.push(new Date(year, month, d))
    }
    return cells
  }, [year, month])

  const weekDays = useMemo(() => {
    const start = new Date(cursorDate)
    start.setDate(cursorDate.getDate() - cursorDate.getDay())
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(start)
      d.setDate(start.getDate() + i)
      return d
    })
  }, [cursorDate])

  function shiftPeriod(delta) {
    setCursorDate((prev) => {
      const next = new Date(prev)
      if (view === 'month') next.setMonth(prev.getMonth() + delta)
      else if (view === 'week') next.setDate(prev.getDate() + delta * 7)
      else next.setDate(prev.getDate() + delta)
      return next
    })
  }

  function handleEditSubmit(e) {
    e.preventDefault()
    if (!editingPost) return
    if (!editingPost.content.trim()) {
      setErrorMsg('Post caption cannot be empty.')
      return
    }
    editMutation.mutate({
      id: editingPost.id,
      payload: {
        title: editingPost.title.trim() || null,
        content: editingPost.content.trim(),
      },
    })
  }

  const connectedPages = pagesQuery.data?.items || []

  return (
    <div className="space-y-5">
      <PageHeader
        title="Content Calendar"
        subtitle="Real-time schedule of uploaded, scheduled, draft, and failed Facebook Page posts."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={postsQuery.isFetching}
              onClick={() => postsQuery.refetch()}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${postsQuery.isFetching ? 'animate-spin' : ''}`}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </button>
            <Link
              to="/create-post"
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Create Post</span>
            </Link>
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
          <button
            type="button"
            onClick={() => setNotice('')}
            className="text-[11px] underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => shiftPeriod(-1)}
            aria-label="Previous period"
            className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg cursor-pointer"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <span className="min-w-[140px] text-center text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            {view === 'day'
              ? cursorDate.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
              : monthLabel}
          </span>
          <button
            type="button"
            onClick={() => shiftPeriod(1)}
            aria-label="Next period"
            className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg cursor-pointer"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => setCursorDate(new Date())}
            className="mj-btn-secondary rounded-lg px-2.5 py-1.5 text-xs cursor-pointer"
          >
            Today
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <FilterDropdown
            value={selectedPage}
            onChange={setSelectedPage}
            ariaLabel="Filter calendar by page"
            options={[
              { value: 'all', label: 'All Connected Pages' },
              ...connectedPages.map((p) => ({ value: p.id, label: p.name })),
            ]}
          />
          <FilterDropdown
            value={statusFilter}
            onChange={setStatusFilter}
            ariaLabel="Filter calendar by status"
            options={[
              { value: 'all', label: 'All Statuses' },
              { value: 'published', label: 'Uploaded' },
              { value: 'scheduled', label: 'Scheduled' },
              { value: 'draft', label: 'Draft' },
              { value: 'failed', label: 'Failed' },
            ]}
          />
        </div>
      </div>

      <Tabs
        activeTab={view}
        onChange={setView}
        tabs={[
          { id: 'month', label: 'Monthly' },
          { id: 'week', label: 'Weekly' },
          { id: 'day', label: 'Daily' },
        ]}
      />

      {postsQuery.isLoading && !postsQuery.data ? (
        <TableSkeleton rows={5} columns={4} />
      ) : view === 'month' ? (
        <div className="mj-surface overflow-x-auto rounded-xl">
          <div className="min-w-[680px]">
            <div
              className="grid grid-cols-7 border-b text-center text-[11px] font-semibold uppercase tracking-wider"
              style={{
                borderColor: 'var(--border-subtle)',
                backgroundColor: 'var(--bg-subtle)',
                color: 'var(--text-muted)',
              }}
            >
              {WEEKDAYS.map((d) => (
                <div key={d} className="px-2 py-2.5">
                  {d}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7">
              {monthCells.map((day, idx) => {
                if (!day) {
                  return (
                    <div
                      key={`blank-${idx}`}
                      className="min-h-[108px] border-b border-r p-2"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
                    />
                  )
                }
                const iso = toIsoDate(day)
                const dayPosts = postsByDate.get(iso) || []
                const isToday = iso === todayIso
                return (
                  <div
                    key={iso}
                    className="min-h-[108px] space-y-1.5 border-b border-r p-2"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <div className="flex items-center justify-between">
                      <span
                        className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-md px-1 text-[11px] font-medium tabular-nums"
                        style={
                          isToday
                            ? {
                                backgroundColor: 'var(--bg-inverse)',
                                color: 'var(--text-inverse)',
                              }
                            : { color: 'var(--text-muted)' }
                        }
                      >
                        {day.getDate()}
                      </span>
                    </div>
                    {dayPosts.map((post) => (
                      <button
                        key={post.id}
                        type="button"
                        onClick={() => setSelectedPost(post)}
                        className="w-full cursor-pointer rounded-md border px-2 py-1 text-left text-[11px] transition-opacity hover:opacity-85"
                        style={postChipStyle(post.status)}
                      >
                        <p className="truncate font-medium">{post.displayTitle}</p>
                        <p className="truncate text-[10px] opacity-80">
                          {formatTimeOnly(post.eventIso)} · {formatPostStatusLabel(post.status)}
                        </p>
                      </button>
                    ))}
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      ) : view === 'week' ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-7">
          {weekDays.map((day) => {
            const iso = toIsoDate(day)
            const dayPosts = postsByDate.get(iso) || []
            return (
              <div key={iso} className="mj-surface space-y-2 rounded-xl p-3">
                <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {day.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' })}
                </p>
                {dayPosts.length === 0 ? (
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    No posts
                  </p>
                ) : (
                  dayPosts.map((post) => (
                    <button
                      key={post.id}
                      type="button"
                      onClick={() => setSelectedPost(post)}
                      className="w-full cursor-pointer rounded-md border p-2 text-left text-[11px] transition-opacity hover:opacity-85"
                      style={postChipStyle(post.status)}
                    >
                      <p className="line-clamp-2 font-medium">{post.displayTitle}</p>
                      <p className="mt-1 text-[10px] opacity-80">
                        {formatTimeOnly(post.eventIso)} · {formatPostStatusLabel(post.status)}
                      </p>
                    </button>
                  ))
                )}
              </div>
            )
          })}
        </div>
      ) : (
        <div className="mj-surface space-y-3 rounded-xl p-4">
          <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
            {cursorDate.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}
          </p>
          {(postsByDate.get(toIsoDate(cursorDate)) || []).length === 0 ? (
            <p className="py-6 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
              No posts scheduled or uploaded on this day.
            </p>
          ) : (
            (postsByDate.get(toIsoDate(cursorDate)) || []).map((post) => (
              <button
                key={post.id}
                type="button"
                onClick={() => setSelectedPost(post)}
                className="mj-surface-subtle flex w-full cursor-pointer items-center justify-between gap-3 rounded-xl p-3 text-left transition-opacity hover:opacity-90"
              >
                <div className="min-w-0">
                  <p className="truncate text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {post.displayTitle}
                  </p>
                  <p className="mt-0.5 line-clamp-1 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                    {post.content}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                    {formatTimeOnly(post.eventIso)}
                  </span>
                  <StatusBadge status={statusBadgeType(post.status)} label={formatPostStatusLabel(post.status)} />
                </div>
              </button>
            ))
          )}
        </div>
      )}

      {/* Short Post Preview Modal */}
      <Modal
        open={Boolean(selectedPost)}
        onClose={() => setSelectedPost(null)}
        title={selectedPost?.displayTitle || 'Post Preview'}
        subtitle={
          selectedPost
            ? `${selectedPost.page_name || 'Facebook Page'} · ${formatDateTime(selectedPost.eventIso)}`
            : ''
        }
      >
        {selectedPost && (
          <div className="space-y-4">
            {isPreviewImage(selectedPost.media_url) && (
              <div
                className="overflow-hidden rounded-xl border"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
              >
                <img
                  src={selectedPost.media_url}
                  alt={selectedPost.displayTitle}
                  className="max-h-60 w-full object-contain"
                />
              </div>
            )}
            {isPreviewVideo(selectedPost.media_url) && (
              <div
                className="overflow-hidden rounded-xl border bg-black"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <video src={selectedPost.media_url} controls className="max-h-60 w-full" />
              </div>
            )}
            {!isPreviewImage(selectedPost.media_url) &&
              !isPreviewVideo(selectedPost.media_url) &&
              selectedPost.media_url &&
              !/facebook\.com\//i.test(selectedPost.media_url) && (
                <div
                  className="flex items-center gap-2 rounded-lg border px-3 py-2 text-[11px]"
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                >
                  <Image className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="truncate font-mono">{selectedPost.media_url}</span>
                </div>
              )}

            <p className="whitespace-pre-wrap text-xs leading-relaxed" style={{ color: 'var(--text-primary)' }}>
              {selectedPost.content}
            </p>

            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={statusBadgeType(selectedPost.status)} label={formatPostStatusLabel(selectedPost.status)} />
              {selectedPost.meta_post_id && (
                <span className="font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  ID: {selectedPost.meta_post_id}
                </span>
              )}
              {selectedPost.media_url && VIDEO_EXT_RE.test(selectedPost.media_url) && (
                <span className="inline-flex items-center gap-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  <Film className="h-3 w-3" aria-hidden="true" /> Video
                </span>
              )}
            </div>

            {selectedPost.error_message && (
              <p
                className="rounded-lg px-3 py-2 text-[11px]"
                style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
              >
                {selectedPost.error_message}
              </p>
            )}

            <div
              className="flex flex-wrap items-center justify-end gap-2 border-t pt-3"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              {selectedPost.fbUrl && (
                <a
                  href={selectedPost.fbUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium"
                >
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  Open on Facebook
                </a>
              )}
              <button
                type="button"
                onClick={() =>
                  setEditingPost({
                    id: selectedPost.id,
                    title: selectedPost.title || '',
                    content: selectedPost.content || '',
                    hasMetaId: Boolean(selectedPost.meta_post_id),
                  })
                }
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                <Edit2 className="h-3.5 w-3.5" aria-hidden="true" />
                Edit
              </button>
              <button
                type="button"
                onClick={() => setDeleteTarget(selectedPost)}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Delete
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Edit Post Modal (syncs with Facebook when meta_post_id exists) */}
      <Modal
        open={Boolean(editingPost)}
        onClose={() => setEditingPost(null)}
        title="Edit Post"
        subtitle={
          editingPost?.hasMetaId
            ? 'Changes to the caption will sync to your Facebook Page as well.'
            : 'Update your saved post title and caption.'
        }
      >
        {editingPost && (
          <form onSubmit={handleEditSubmit} className="space-y-3 text-xs">
            <div>
              <label htmlFor="cal-edit-title" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Title (optional)
              </label>
              <input
                id="cal-edit-title"
                type="text"
                maxLength={160}
                value={editingPost.title}
                onChange={(e) => setEditingPost((p) => ({ ...p, title: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label htmlFor="cal-edit-content" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Caption / Content
              </label>
              <textarea
                id="cal-edit-content"
                rows={4}
                required
                maxLength={5000}
                value={editingPost.content}
                onChange={(e) => setEditingPost((p) => ({ ...p, content: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditingPost(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={editMutation.isPending}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {editMutation.isPending ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Post?"
        description={
          deleteTarget?.meta_post_id
            ? `This will delete "${deleteTarget.displayTitle}" from both MJ Management and your Facebook Page.`
            : `Delete "${deleteTarget?.displayTitle || 'this post'}" from your calendar?`
        }
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete Post'}
        onConfirm={() => deleteTarget?.id && deleteMutation.mutate(deleteTarget.id)}
      />
    </div>
  )
}
