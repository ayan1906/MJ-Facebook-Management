import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ExternalLink,
  FileText,
  Film,
  Grid,
  Image,
  Link2,
  List,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { pagesApi } from '../services/pagesApi'
import { scheduledPostsApi } from '../services/scheduledPostsApi'

const IMAGE_EXT_RE = /\.(jpg|jpeg|png|gif|webp|bmp)(\?|#|$)/i
const VIDEO_EXT_RE = /\.(mp4|mov|webm|avi|mpeg)(\?|#|$)/i
const FB_CDN_RE = /fbcdn\.net|scontent/i

function classifyPostMedia(post) {
  const url = String(post?.media_url || '').trim()
  const content = String(post?.content || '')
  if (!url) return 'post'
  if (VIDEO_EXT_RE.test(url) || content.startsWith('(Video post:')) return 'video'
  if (
    IMAGE_EXT_RE.test(url) ||
    FB_CDN_RE.test(url) ||
    /[?&](format|fm|ext)=(jpg|jpeg|png|gif|webp|bmp)\b/i.test(url)
  ) {
    return 'image'
  }
  if (content.startsWith('(Image post:')) return 'image'
  if (/facebook\.com\//i.test(url)) return 'post'
  return 'link'
}

function isDirectMediaPreviewable(url, type) {
  if (!url) return false
  if (type === 'image') {
    return IMAGE_EXT_RE.test(url) || FB_CDN_RE.test(url) || /[?&](format|fm|ext)=(jpg|jpeg|png|gif|webp|bmp)\b/i.test(url)
  }
  if (type === 'video') {
    return VIDEO_EXT_RE.test(url)
  }
  return false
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

function statusBadgeType(status) {
  if (status === 'published') return 'connected'
  if (status === 'scheduled' || status === 'draft' || status === 'publishing') return 'pending'
  if (status === 'failed' || status === 'needs_review') return 'failed'
  return 'neutral'
}

function getFacebookPostUrl(post) {
  if (post?.meta_post_id) {
    return `https://www.facebook.com/${post.meta_post_id}`
  }
  if (post?.media_url && /facebook\.com\//i.test(post.media_url)) {
    return post.media_url
  }
  return null
}

function TypeIcon({ type, className = 'h-5 w-5' }) {
  if (type === 'video') return <Film className={className} aria-hidden="true" />
  if (type === 'image') return <Image className={className} aria-hidden="true" />
  if (type === 'link') return <Link2 className={className} aria-hidden="true" />
  return <FileText className={className} aria-hidden="true" />
}

export default function MediaLibraryPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [viewMode, setViewMode] = useState('grid')
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [pageFilter, setPageFilter] = useState('all')
  const [previewItem, setPreviewItem] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [actionError, setActionError] = useState('')

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: 30_000,
  })

  const postsQuery = useQuery({
    queryKey: ['customer', user?.id, 'scheduled-posts', 'media-library', pageFilter, statusFilter],
    queryFn: ({ signal }) =>
      scheduledPostsApi.list(
        {
          page_size: 100,
          ...(pageFilter !== 'all' ? { facebook_page_id: pageFilter } : {}),
          ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
        },
        { signal },
      ),
    staleTime: 5_000,
    refetchInterval: 10_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => scheduledPostsApi.remove(id),
    onSuccess: () => {
      setActionError('')
      setDeleteTarget(null)
      if (previewItem?.id === deleteTarget?.id) setPreviewItem(null)
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Unable to delete item.')
    },
  })

  const items = useMemo(() => {
    const raw = postsQuery.data?.items || []
    return raw.map((post) => {
      const type = classifyPostMedia(post)
      return {
        ...post,
        type,
        displayTitle:
          post.title ||
          String(post.content || '').slice(0, 60) ||
          (type === 'video' ? 'Video post' : type === 'image' ? 'Image post' : 'Facebook post'),
        timestamp: post.published_at || post.created_at || post.scheduled_for,
        fbUrl: getFacebookPostUrl(post),
      }
    })
  }, [postsQuery.data])

  const filtered = useMemo(
    () =>
      items.filter((item) => {
        if (typeFilter !== 'all' && item.type !== typeFilter) return false
        const q = search.trim().toLowerCase()
        if (!q) return true
        return (
          item.displayTitle.toLowerCase().includes(q) ||
          String(item.content || '').toLowerCase().includes(q) ||
          String(item.page_name || '').toLowerCase().includes(q)
        )
      }),
    [items, search, typeFilter],
  )

  const connectedPages = pagesQuery.data?.items || []

  return (
    <div className="space-y-5">
      <PageHeader
        title="Media Library"
        subtitle="Real-time library of every post, image, video, and link published or scheduled from MJ."
        action={
          <div className="flex items-center gap-2">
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

      {actionError && (
        <div
          role="alert"
          className="rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          {actionError}
        </div>
      )}

      <div className="mj-surface flex flex-wrap items-center gap-2.5 rounded-xl p-3">
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="Search posts, captions, or pages..."
          className="min-w-[200px] flex-1"
        />
        <FilterDropdown
          value={pageFilter}
          onChange={setPageFilter}
          ariaLabel="Filter by Facebook Page"
          options={[
            { value: 'all', label: 'All Pages' },
            ...connectedPages.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
        <FilterDropdown
          value={typeFilter}
          onChange={setTypeFilter}
          ariaLabel="Filter by media type"
          options={[
            { value: 'all', label: 'All Types' },
            { value: 'image', label: 'Images' },
            { value: 'video', label: 'Videos' },
            { value: 'link', label: 'Links' },
            { value: 'post', label: 'Text Posts' },
          ]}
        />
        <FilterDropdown
          value={statusFilter}
          onChange={setStatusFilter}
          ariaLabel="Filter by status"
          options={[
            { value: 'all', label: 'All Statuses' },
            { value: 'published', label: 'Published' },
            { value: 'scheduled', label: 'Scheduled' },
            { value: 'draft', label: 'Draft' },
            { value: 'failed', label: 'Failed' },
          ]}
        />
        <div className="flex rounded-lg border p-0.5" style={{ borderColor: 'var(--border-subtle)' }}>
          <button
            type="button"
            onClick={() => setViewMode('grid')}
            aria-label="Grid view"
            className="rounded p-1.5 cursor-pointer"
            style={
              viewMode === 'grid'
                ? { backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)' }
                : { color: 'var(--text-secondary)' }
            }
          >
            <Grid className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setViewMode('list')}
            aria-label="List view"
            className="rounded p-1.5 cursor-pointer"
            style={
              viewMode === 'list'
                ? { backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)' }
                : { color: 'var(--text-secondary)' }
            }
          >
            <List className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {postsQuery.isLoading && !postsQuery.data ? (
        <TableSkeleton rows={6} columns={4} />
      ) : postsQuery.isError ? (
        <div className="mj-surface space-y-3 rounded-xl p-6 text-center">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load Media Library right now.
          </p>
          <button
            type="button"
            onClick={() => postsQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Image}
          title={items.length === 0 ? 'No media saved yet' : 'No matching items'}
          description={
            items.length === 0
              ? 'Posts, images, videos, and links you publish or schedule from Create Post will appear here automatically.'
              : 'Try adjusting your search or filter selections.'
          }
          action={
            items.length === 0 ? (
              <Link
                to="/create-post"
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium"
              >
                Create First Post
              </Link>
            ) : null
          }
        />
      ) : viewMode === 'grid' ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((item) => {
            const canPreview = isDirectMediaPreviewable(item.media_url, item.type)
            return (
              <div key={item.id} className="mj-surface flex flex-col overflow-hidden rounded-xl">
                <button
                  type="button"
                  onClick={() => setPreviewItem(item)}
                  className="flex h-44 w-full items-center justify-center overflow-hidden border-b cursor-pointer"
                  style={{
                    backgroundColor: 'var(--bg-subtle)',
                    borderColor: 'var(--border-subtle)',
                  }}
                >
                  {canPreview && item.type === 'image' ? (
                    <img
                      src={item.media_url}
                      alt={item.displayTitle}
                      className="h-full w-full object-cover"
                      loading="lazy"
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-2 px-4 text-center" style={{ color: 'var(--text-muted)' }}>
                      <TypeIcon type={item.type} className="h-7 w-7" />
                      <span className="line-clamp-2 text-[11px]">{item.content}</span>
                    </div>
                  )}
                </button>
                <div className="flex flex-1 flex-col justify-between gap-2.5 p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {item.displayTitle}
                      </p>
                      <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {item.page_name || 'Facebook Page'} · {formatDateTime(item.timestamp)}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(item)}
                      aria-label={`Delete ${item.displayTitle}`}
                      className="shrink-0 rounded p-1 cursor-pointer hover:opacity-75"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge status={statusBadgeType(item.status)} label={item.status} />
                    <span
                      className="text-[11px] capitalize"
                      style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
                    >
                      {item.type}
                    </span>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        <DataTable
          rows={filtered}
          onRowClick={setPreviewItem}
          columns={[
            { key: 'displayTitle', label: 'Post / Media', className: 'font-medium' },
            { key: 'page_name', label: 'Page', render: (row) => row.page_name || '—' },
            { key: 'type', label: 'Type', className: 'capitalize' },
            {
              key: 'status',
              label: 'Status',
              render: (row) => <StatusBadge status={statusBadgeType(row.status)} label={row.status} />,
            },
            {
              key: 'timestamp',
              label: 'Date',
              render: (row) => formatDateTime(row.timestamp),
            },
            {
              key: 'actions',
              label: '',
              render: (row) => (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setDeleteTarget(row)
                  }}
                  aria-label={`Delete ${row.displayTitle}`}
                  className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              ),
            },
          ]}
        />
      )}

      <Modal
        open={Boolean(previewItem)}
        onClose={() => setPreviewItem(null)}
        title={previewItem?.displayTitle || 'Media Preview'}
        subtitle={
          previewItem
            ? `${previewItem.page_name || 'Facebook Page'} · ${formatDateTime(previewItem.timestamp)}`
            : ''
        }
      >
        {previewItem && (
          <div className="space-y-4">
            <div
              className="flex min-h-[160px] max-h-72 items-center justify-center overflow-hidden rounded-xl border"
              style={{
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
              }}
            >
              {isDirectMediaPreviewable(previewItem.media_url, previewItem.type) &&
              previewItem.type === 'image' ? (
                <img
                  src={previewItem.media_url}
                  alt={previewItem.displayTitle}
                  className="max-h-72 w-full object-contain"
                />
              ) : isDirectMediaPreviewable(previewItem.media_url, previewItem.type) &&
                previewItem.type === 'video' ? (
                <video src={previewItem.media_url} controls className="max-h-72 w-full" />
              ) : (
                <div className="flex flex-col items-center gap-2 p-6 text-center" style={{ color: 'var(--text-muted)' }}>
                  <TypeIcon type={previewItem.type} className="h-8 w-8" />
                  <span className="text-xs capitalize">{previewItem.type}</span>
                </div>
              )}
            </div>

            <div className="space-y-2 text-xs">
              <p className="whitespace-pre-wrap leading-relaxed" style={{ color: 'var(--text-primary)' }}>
                {previewItem.content}
              </p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <StatusBadge status={statusBadgeType(previewItem.status)} label={previewItem.status} />
                {previewItem.meta_post_id && (
                  <span className="font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    ID: {previewItem.meta_post_id}
                  </span>
                )}
              </div>
              {previewItem.error_message && (
                <p className="rounded-lg px-3 py-2 text-[11px]" style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}>
                  {previewItem.error_message}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
              {previewItem.fbUrl && (
                <a
                  href={previewItem.fbUrl}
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
                onClick={() => setDeleteTarget(previewItem)}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Delete Record
              </button>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete post record?"
        description="This removes the item from your Media Library and Scheduled Posts list. Already published posts remain on Facebook."
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
      />
    </div>
  )
}
