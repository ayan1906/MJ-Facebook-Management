import { useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { FileText, RefreshCw } from 'lucide-react'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { automationApi } from '../services/automationApi'
import { pagesApi } from '../services/pagesApi'
import {
  formatAiMeta,
  formatReplyModeLabel,
  parseAiError,
} from '../utils/aiErrors'
import { fadeUpItem, staggerContainer } from '../utils/motion'

const PAGE_SIZE = 20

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

export default function ReplyLogsPage({
  fixedPlatform = null,
  pageTitle = 'Reply History',
  pageSubtitle = 'Audit trail of real automated and manual Comment and Messenger replies.',
}) {
  const { user } = useAuth()
  const [selectedPage, setSelectedPage] = useState('all')
  const [platformFilter, setPlatformFilter] = useState(fixedPlatform || 'all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [pageNum, setPageNum] = useState(1)

  const effectivePlatform = fixedPlatform || platformFilter

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const queryParams = {
    page: pageNum,
    page_size: PAGE_SIZE,
    ...(selectedPage !== 'all' ? { page_id: selectedPage } : {}),
    ...(effectivePlatform !== 'all' ? { platform: effectivePlatform } : {}),
    ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
  }

  const logsQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-logs', queryParams],
    queryFn: ({ signal }) => automationApi.listLogs(queryParams, { signal }),
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })

  const pages = pagesQuery.data?.items || []
  const logs = logsQuery.data?.items || []
  const total = logsQuery.data?.total || 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div>
      <PageHeader
        title={pageTitle}
        subtitle={pageSubtitle}
        action={
          <button
            type="button"
            disabled={logsQuery.isFetching}
            onClick={() => logsQuery.refetch()}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${logsQuery.isFetching ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        }
      />

      <div className="mj-surface mb-4 flex flex-wrap gap-3 rounded-xl p-3">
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

        {!fixedPlatform && (
          <select
            value={platformFilter}
            onChange={(e) => {
              setPlatformFilter(e.target.value)
              setPageNum(1)
            }}
            aria-label="Filter by channel"
            className="mj-input rounded-lg px-3 py-1.5 text-sm"
          >
            <option value="all">All Channels</option>
            <option value="comment">Comments</option>
            <option value="messenger">Messenger</option>
          </select>
        )}

        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value)
            setPageNum(1)
          }}
          aria-label="Filter by log status"
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Statuses</option>
          <option value="replied">Replied</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      {logsQuery.isLoading && !logsQuery.data ? (
        <TableSkeleton rows={4} columns={5} />
      ) : logsQuery.isError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load reply logs.
          </p>
          <button
            type="button"
            onClick={() => logsQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : logs.length === 0 ? (
        <EmptyState
          icon={FileText}
          title={
            fixedPlatform === 'messenger'
              ? 'No DM logs yet'
              : fixedPlatform === 'comment'
                ? 'No comment logs yet'
                : 'No reply logs yet'
          }
          description={
            fixedPlatform === 'messenger'
              ? 'DM logs will appear here once Messenger replies are sent.'
              : fixedPlatform === 'comment'
                ? 'Comment reply logs will appear here once comments are replied to.'
                : 'Reply logs will appear here once comments or messages are processed.'
          }
        />
      ) : (
        <div className="space-y-3">
          <div className="mj-surface overflow-x-auto rounded-xl">
            <table
              className="min-w-full divide-y text-left text-sm"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <thead
                className="text-[11px] font-semibold uppercase tracking-wider"
                style={{
                  backgroundColor: 'var(--bg-subtle)',
                  color: 'var(--text-muted)',
                }}
              >
                <tr>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Page</th>
                  {!fixedPlatform && <th className="px-4 py-3">Channel</th>}
                  <th className="px-4 py-3">
                    {fixedPlatform === 'comment' ? 'Comment' : 'Incoming Message'}
                  </th>
                  <th className="px-4 py-3">Reply Sent</th>
                  <th className="px-4 py-3">Rule</th>
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">Status</th>
                </tr>
              </thead>
              <motion.tbody
                variants={staggerContainer}
                initial="initial"
                animate="animate"
                className="divide-y"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                {logs.map((log) => {
                  const aiMeta = formatAiMeta(log.ai_provider, log.ai_model)
                  const parsedErr = log.error_message ? parseAiError(log.error_message) : null
                  return (
                  <motion.tr
                    key={log.id}
                    variants={fadeUpItem}
                    className="align-top transition-colors"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <td
                      className="whitespace-nowrap px-4 py-3 text-xs font-medium"
                      style={{ color: 'var(--text-primary)' }}
                    >
                      {log.customer_name || '—'}
                    </td>
                    <td
                      className="whitespace-nowrap px-4 py-3 text-xs"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {log.page_name || '—'}
                    </td>
                    {!fixedPlatform && (
                      <td
                        className="whitespace-nowrap px-4 py-3 text-xs capitalize"
                        style={{ color: 'var(--text-secondary)' }}
                      >
                        {log.platform || '—'}
                      </td>
                    )}
                    <td
                      className="max-w-xs px-4 py-3 text-xs"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {log.original_text}
                    </td>
                    <td
                      className="max-w-xs px-4 py-3 text-xs"
                      style={{ color: 'var(--text-primary)' }}
                    >
                      <div>{log.generated_reply || '—'}</div>
                      {(log.reply_mode || aiMeta) && (
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {log.reply_mode && (
                            <StatusBadge
                              status={log.reply_mode}
                              label={formatReplyModeLabel(log.reply_mode)}
                            />
                          )}
                          {aiMeta && <span>{aiMeta}</span>}
                        </div>
                      )}
                      {parsedErr && (
                        <div className="mt-1.5 space-y-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          <div className="flex flex-wrap items-center gap-1 font-medium" style={{ color: 'var(--text-secondary)' }}>
                            <span>{parsedErr.title}</span>
                            {parsedErr.category && (
                              <span
                                className="rounded border px-1 py-0 text-[9px] uppercase"
                                style={{ borderColor: 'var(--border-strong)' }}
                              >
                                {parsedErr.category}
                              </span>
                            )}
                          </div>
                          <p>{parsedErr.description}</p>
                          {parsedErr.actionTo && parsedErr.actionLabel && (
                            <Link
                              to={parsedErr.actionTo}
                              className="inline-block font-medium underline"
                              style={{ color: 'var(--text-primary)' }}
                            >
                              {parsedErr.actionLabel}
                            </Link>
                          )}
                        </div>
                      )}
                    </td>
                    <td
                      className="whitespace-nowrap px-4 py-3 text-xs"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {log.rule_used || '—'}
                    </td>
                    <td
                      className="whitespace-nowrap px-4 py-3 text-xs"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      {formatDateTime(log.created_at)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <StatusBadge status={log.status} />
                    </td>
                  </motion.tr>
                  )
                })}
              </motion.tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div className="flex items-center justify-between text-xs" style={{ color: 'var(--text-muted)' }}>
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
        </div>
      )}
    </div>
  )
}
