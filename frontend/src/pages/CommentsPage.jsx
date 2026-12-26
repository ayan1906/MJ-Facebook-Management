import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { AlertTriangle, MessageSquare, RefreshCw, Search, Send } from 'lucide-react'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { automationApi } from '../services/automationApi'
import { pagesApi } from '../services/pagesApi'
import {
  canRetryComment,
  formatAiMeta,
  formatReplyModeLabel,
  parseAiError,
} from '../utils/aiErrors'
import { TRANSITION_FAST, fadeUpItem, staggerContainer } from '../utils/motion'

const PAGE_SIZE = 20

function formatCommentReplyMode(mode) {
  if (mode === 'private_reply') return 'Inbox Private Reply'
  return formatReplyModeLabel(mode)
}

function formatDateTime(iso) {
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

export default function CommentsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()

  const [selectedPage, setSelectedPage] = useState('all')
  const [statusFilter, setStatusFilter] = useState(searchParams.get('status') || 'all')
  const [searchQuery, setSearchQuery] = useState('')
  const [pageNum, setPageNum] = useState(1)
  const [replyingId, setReplyingId] = useState(null)
  const [replyDraft, setReplyDraft] = useState('')
  const [actionError, setActionError] = useState('')
  const [syncNotice, setSyncNotice] = useState('')

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const queryParams = {
    page: pageNum,
    page_size: PAGE_SIZE,
    ...(selectedPage !== 'all' ? { page_id: selectedPage } : {}),
    ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
    ...(searchQuery.trim() ? { search: searchQuery.trim() } : {}),
  }

  const commentsQuery = useQuery({
    queryKey: ['customer', user?.id, 'comments', queryParams],
    queryFn: ({ signal }) => automationApi.listComments(queryParams, { signal }),
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })

  const replyMutation = useMutation({
    mutationFn: ({ commentId, message }) => automationApi.replyToComment(commentId, message),
    onSuccess: () => {
      setActionError('')
      setReplyingId(null)
      setReplyDraft('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'comments'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-logs'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to send reply to Facebook.')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'comments'] })
    },
  })

  const retryMutation = useMutation({
    mutationFn: (commentId) => automationApi.retryComment(commentId),
    onSuccess: () => {
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'comments'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-logs'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Unable to retry this comment.')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'comments'] })
    },
  })

  const syncMutation = useMutation({
    mutationFn: (pageId) => automationApi.syncComments(pageId),
    onSuccess: (res) => {
      setActionError('')
      const firstErr = res?.pages?.find((p) => p.error)?.error
      if (firstErr && res.fetched === 0) {
        setActionError(firstErr)
        setSyncNotice('')
      } else {
        setSyncNotice(
          `Synced ${res?.fetched || 0} comment(s): ${res?.new_comments || 0} new, ${res?.replied || 0} replied, ${res?.skipped || 0} skipped, ${res?.failed || 0} failed.`,
        )
      }
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'comments'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-logs'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setSyncNotice('')
      setActionError(err?.response?.data?.detail || 'Failed to sync Facebook comments.')
    },
  })

  const pages = pagesQuery.data?.items || []
  const items = commentsQuery.data?.items || []
  const total = commentsQuery.data?.total || 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div>
      <PageHeader
        title="Comment Manager"
        subtitle="Monitor real Facebook post comments and automated or manual replies."
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={syncMutation.isPending}
              onClick={() => syncMutation.mutate(selectedPage)}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncMutation.isPending ? 'animate-spin' : ''}`} />
              <span>{syncMutation.isPending ? 'Syncing...' : 'Sync Now'}</span>
            </button>
            <button
              type="button"
              disabled={commentsQuery.isFetching}
              onClick={() => commentsQuery.refetch()}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${commentsQuery.isFetching ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
          </div>
        }
      />

      {syncNotice && (
        <div
          className="mj-surface-subtle mb-4 flex items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-xs"
          style={{ color: 'var(--text-secondary)' }}
        >
          <span>{syncNotice}</span>
          <button
            type="button"
            onClick={() => setSyncNotice('')}
            className="text-[11px] font-medium underline cursor-pointer"
            style={{ color: 'var(--text-primary)' }}
          >
            Dismiss
          </button>
        </div>
      )}

      {actionError && (
        <div
          className="mb-4 flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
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
            onClick={() => setActionError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Filters bar */}
      <div className="mj-surface mb-4 flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4"
            style={{ color: 'var(--text-muted)' }}
          />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value)
              setPageNum(1)
            }}
            placeholder="Search customer, comment, or post ID..."
            className="mj-input w-full rounded-lg py-1.5 pl-9 pr-3 text-sm"
          />
        </div>

        <select
          value={selectedPage}
          onChange={(e) => {
            setSelectedPage(e.target.value)
            setPageNum(1)
          }}
          aria-label="Filter by Facebook page"
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Facebook Pages</option>
          {pages.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>

        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value)
            setPageNum(1)
          }}
          aria-label="Filter by reply status"
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Statuses</option>
          <option value="pending">Pending</option>
          <option value="processing">Processing</option>
          <option value="replied">Replied</option>
          <option value="failed">Failed</option>
          <option value="skipped">Skipped</option>
        </select>
      </div>

      {/* Content */}
      {commentsQuery.isLoading && !commentsQuery.data ? (
        <TableSkeleton rows={4} columns={4} />
      ) : commentsQuery.isError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load comments right now.
          </p>
          <button
            type="button"
            onClick={() => commentsQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          icon={MessageSquare}
          title="No comments yet"
          description="Real comments from subscribed Facebook Pages will appear here automatically."
        />
      ) : (
        <motion.div
          variants={staggerContainer}
          initial="initial"
          animate="animate"
          className="space-y-3"
        >
          {items.map((comment) => {
            const parsedErr = comment.error_message ? parseAiError(comment.error_message) : null
            const aiMeta = formatAiMeta(comment.ai_provider, comment.ai_model)
            const allowRetry = canRetryComment(comment)
            return (
            <motion.div
              key={comment.id}
              variants={fadeUpItem}
              className="mj-surface rounded-xl p-4"
            >
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className="text-sm font-semibold"
                      style={{ color: 'var(--text-primary)' }}
                    >
                      {comment.customer_name}
                    </span>
                    <StatusBadge status={comment.reply_status} />
                    {comment.matched_rule_name && (
                      <StatusBadge status="neutral" label={comment.matched_rule_name} />
                    )}
                    {comment.private_reply_status === 'sent' && (
                      <StatusBadge status="connected" label="Inbox Sent" />
                    )}
                    {comment.private_reply_status === 'failed' && (
                      <StatusBadge status="failed" label="Inbox Failed" />
                    )}
                    {comment.is_deleted && <StatusBadge status="failed" label="Deleted on FB" />}
                  </div>
                  <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>
                    {comment.page_name || 'Facebook Page'}
                    {comment.fb_post_id ? ` · Post ID: ${comment.fb_post_id}` : ''}
                    {aiMeta ? ` · ${aiMeta}` : ''}
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    {formatDateTime(comment.received_at)}
                  </span>
                  {allowRetry && (
                    <button
                      type="button"
                      disabled={retryMutation.isPending}
                      onClick={() => retryMutation.mutate(comment.id)}
                      className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs font-medium cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                  {!comment.is_deleted && comment.reply_status !== 'replied' && (
                    <button
                      type="button"
                      onClick={() => {
                        setReplyingId(comment.id)
                        setReplyDraft('')
                      }}
                      className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs font-medium cursor-pointer"
                    >
                      Reply
                    </button>
                  )}
                </div>
              </div>

              <p className="mt-3 text-sm" style={{ color: 'var(--text-primary)' }}>
                {comment.comment_text || '(No text content)'}
              </p>

              {comment.reply_text && (
                <div className="mj-surface-subtle mt-3 rounded-lg px-3.5 py-2.5">
                  <p
                    className="text-[11px] font-semibold uppercase tracking-wider"
                    style={{ color: 'var(--text-muted)' }}
                  >
                    {formatCommentReplyMode(comment.reply_mode)}
                    {aiMeta ? ` · ${aiMeta}` : ''}
                  </p>
                  <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {comment.reply_text}
                  </p>
                </div>
              )}

              {parsedErr && (
                <div
                  className="mt-2.5 space-y-1 rounded-lg border px-3 py-2 text-xs"
                  style={{
                    backgroundColor: 'var(--bg-offwhite)',
                    color: 'var(--text-on-offwhite)',
                    borderColor: 'var(--border-strong)',
                  }}
                >
                  <div className="flex flex-wrap items-center gap-1.5 font-semibold">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>{parsedErr.title}</span>
                    {parsedErr.category && (
                      <span className="rounded border border-current px-1.5 py-0.5 text-[10px] font-medium uppercase">
                        {parsedErr.category}
                      </span>
                    )}
                  </div>
                  <p className="opacity-90">{parsedErr.description}</p>
                  {parsedErr.detail && parsedErr.detail !== parsedErr.description && (
                    <p className="text-[11px] opacity-75 break-words">
                      Details: {parsedErr.detail}
                    </p>
                  )}
                  {parsedErr.actionTo && parsedErr.actionLabel && (
                    <Link
                      to={parsedErr.actionTo}
                      className="inline-block text-[11px] font-semibold underline"
                    >
                      {parsedErr.actionLabel}
                    </Link>
                  )}
                </div>
              )}

              <AnimatePresence>
                {replyingId === comment.id && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={TRANSITION_FAST}
                    className="overflow-hidden"
                  >
                    <div className="mt-3 flex flex-col gap-2 pt-1 sm:flex-row">
                      <input
                        type="text"
                        value={replyDraft}
                        onChange={(e) => setReplyDraft(e.target.value)}
                        placeholder="Write a reply to post on Facebook..."
                        className="mj-input flex-1 rounded-lg px-3 py-1.5 text-sm"
                      />
                      <div className="flex gap-2">
                        <motion.button
                          type="button"
                          whileTap={{ scale: 0.97 }}
                          disabled={!replyDraft.trim() || replyMutation.isPending}
                          onClick={() =>
                            replyMutation.mutate({
                              commentId: comment.id,
                              message: replyDraft.trim(),
                            })
                          }
                          className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                        >
                          <Send className="h-3.5 w-3.5" />
                          <span>{replyMutation.isPending ? 'Sending...' : 'Send'}</span>
                        </motion.button>
                        <button
                          type="button"
                          onClick={() => setReplyingId(null)}
                          className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
            )
          })}

          {totalPages > 1 && (
            <div className="flex items-center justify-between pt-2 text-xs" style={{ color: 'var(--text-muted)' }}>
              <span>
                Page {pageNum} of {totalPages} ({total} total)
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={pageNum <= 1}
                  onClick={() => setPageNum((p) => Math.max(1, p - 1))}
                  className="mj-btn-secondary rounded-lg px-3 py-1 cursor-pointer disabled:opacity-40"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={pageNum >= totalPages}
                  onClick={() => setPageNum((p) => Math.min(totalPages, p + 1))}
                  className="mj-btn-secondary rounded-lg px-3 py-1 cursor-pointer disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </motion.div>
      )}
    </div>
  )
}
