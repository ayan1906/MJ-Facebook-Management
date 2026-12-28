import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ExternalLink,
  FileText,
  Grid,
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
import { formatPostStatusLabel, scheduledPostsApi } from '../services/scheduledPostsApi'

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

function formatFbLinkLabel(url) {
  if (!url) return ''
  return url.replace(/^https?:\/\/(www\.)?/i, '')
}

export default function MediaLibraryPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [viewMode, setViewMode] = useState('grid')
  const [search, setSearch] = useState('')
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
      const caption = String(post.content || '').trim()
      return {
        ...post,
        caption,
        displayTitle: post.title || caption.slice(0, 60) || 'Facebook post',
        timestamp: post.published_at || post.scheduled_for || post.created_at,
        fbUrl: getFacebookPostUrl(post),
      }
    })
  }, [postsQuery.data])

  const filtered = useMemo(
    () =>
      items.filter((item) => {
        const q = search.trim().toLowerCase()
        if (!q) return true
        return (
          item.displayTitle.toLowerCase().includes(q) ||
          item.caption.toLowerCase().includes(q) ||
          String(item.page_name || '').toLowerCase().includes(q) ||
          String(item.fbUrl || '').toLowerCase().includes(q)
        )
      }),
    [items, search],
  )

  const connectedPages = pagesQuery.data?.items || []

  return (
    <div className="space-y-5">
      <PageHeader
        title="Media Library"
        subtitle="Real-time record of every post caption, status, and direct Facebook link from MJ."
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
          placeholder="Search captions, pages, or Facebook links..."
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
          value={statusFilter}
          onChange={setStatusFilter}
          ariaLabel="Filter by status"
          options={[
            { value: 'all', label: 'All Statuses' },
            { value: 'published', label: 'Uploaded' },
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
          icon={FileText}
          title={items.length === 0 ? 'No posts saved yet' : 'No matching items'}
          description={
            items.length === 0
              ? 'Posts you upload or schedule from Create Post will appear here automatically with their captions and Facebook links.'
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
          {filtered.map((item) => (
            <div key={item.id} className="mj-surface flex flex-col justify-between gap-3 rounded-xl p-4">
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <StatusBadge
                      status={statusBadgeType(item.status)}
                      label={formatPostStatusLabel(item.status)}
                    />
                    <p className="mt-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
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

                <button
                  type="button"
                  onClick={() => setPreviewItem(item)}
                  className="block w-full cursor-pointer text-left"
                >
                  {item.title && (
                    <p className="mb-1 truncate text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {item.title}
                    </p>
                  )}
                  <p
                    className="line-clamp-4 whitespace-pre-wrap text-xs leading-relaxed"
                    style={{ color: item.title ? 'var(--text-secondary)' : 'var(--text-primary)' }}
                  >
                    {item.caption || 'No caption'}
                  </p>
                </button>
              </div>

              <div
                className="flex items-center justify-between gap-2 border-t pt-2.5"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                {item.fbUrl ? (
                  <a
                    href={item.fbUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex min-w-0 items-center gap-1.5 text-[11px] font-medium underline-offset-2 hover:underline"
                    style={{ color: 'var(--text-primary)' }}
                  >
                    <Link2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span className="truncate">{formatFbLinkLabel(item.fbUrl)}</span>
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                  </a>
                ) : (
                  <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    {item.status === 'scheduled' ? 'Link available once uploaded' : 'No Facebook link'}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <DataTable
          rows={filtered}
          onRowClick={setPreviewItem}
          columns={[
            {
              key: 'caption',
              label: 'Caption',
              render: (row) => (
                <div className="max-w-md space-y-0.5">
                  {row.title && (
                    <p className="truncate text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {row.title}
                    </p>
                  )}
                  <p className="line-clamp-2 text-xs" style={{ color: row.title ? 'var(--text-secondary)' : 'var(--text-primary)' }}>
                    {row.caption || '—'}
                  </p>
                </div>
              ),
            },
            {
              key: 'fbUrl',
              label: 'Facebook Link',
              render: (row) =>
                row.fbUrl ? (
                  <a
                    href={row.fbUrl}
                    target="_blank"
                    rel="noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    className="inline-flex max-w-[240px] items-center gap-1 text-[11px] font-medium underline-offset-2 hover:underline"
                    style={{ color: 'var(--text-primary)' }}
                  >
                    <span className="truncate">{formatFbLinkLabel(row.fbUrl)}</span>
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                  </a>
                ) : (
                  <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    —
                  </span>
                ),
            },
            { key: 'page_name', label: 'Page', render: (row) => row.page_name || '—' },
            {
              key: 'status',
              label: 'Status',
              render: (row) => (
                <StatusBadge
                  status={statusBadgeType(row.status)}
                  label={formatPostStatusLabel(row.status)}
                />
              ),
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
        title={previewItem?.displayTitle || 'Post Details'}
        subtitle={
          previewItem
            ? `${previewItem.page_name || 'Facebook Page'} · ${formatDateTime(previewItem.timestamp)}`
            : ''
        }
      >
        {previewItem && (
          <div className="space-y-4">
            <div className="space-y-2.5 text-xs">
              <p className="whitespace-pre-wrap leading-relaxed" style={{ color: 'var(--text-primary)' }}>
                {previewItem.caption || 'No caption'}
              </p>

              {previewItem.fbUrl && (
                <a
                  href={previewItem.fbUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center gap-2 rounded-lg border px-3 py-2 text-[11px] font-medium hover:opacity-85"
                  style={{
                    borderColor: 'var(--border-subtle)',
                    backgroundColor: 'var(--bg-subtle)',
                    color: 'var(--text-primary)',
                  }}
                >
                  <Link2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate font-mono">{previewItem.fbUrl}</span>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                </a>
              )}

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <StatusBadge
                  status={statusBadgeType(previewItem.status)}
                  label={formatPostStatusLabel(previewItem.status)}
                />
                {previewItem.meta_post_id && (
                  <span className="font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    ID: {previewItem.meta_post_id}
                  </span>
                )}
              </div>

              {previewItem.error_message && (
                <p
                  className="rounded-lg px-3 py-2 text-[11px]"
                  style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
                >
                  {previewItem.error_message}
                </p>
              )}
            </div>

            <div
              className="flex flex-wrap items-center justify-end gap-2 border-t pt-3"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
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
                Delete
              </button>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete post?"
        description={
          deleteTarget?.meta_post_id
            ? 'This will remove the post from both MJ Management and your Facebook Page.'
            : 'This removes the item from your Media Library and Scheduled Posts list.'
        }
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
      />
    </div>
  )
}
