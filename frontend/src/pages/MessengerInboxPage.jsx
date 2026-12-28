import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  AlertTriangle,
  Bot,
  Clock,
  Inbox,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
} from 'lucide-react'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { messengerApi } from '../services/messengerApi'
import { pagesApi } from '../services/pagesApi'
import {
  canRetryMessengerMessage,
  formatAiMeta,
  formatDeliveryStatusLabel,
  formatReplyModeLabel,
  parseAiError,
} from '../utils/aiErrors'
import { TRANSITION_FAST } from '../utils/motion'

function formatTime(iso) {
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

function formatMessengerReplyMode(msg) {
  return formatReplyModeLabel(msg.reply_mode, msg.matched_rule_name)
}

export default function MessengerInboxPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [selectedId, setSelectedId] = useState(null)
  const [selectedPage, setSelectedPage] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [searchInput, setSearchInput] = useState('')
  const [messageInput, setMessageInput] = useState('')
  const [actionError, setActionError] = useState('')
  const [syncNotice, setSyncNotice] = useState('')
  const messagesContainerRef = useRef(null)
  const lastScrolledKeyRef = useRef('')

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const listParams = {
    page: 1,
    page_size: 40,
    ...(selectedPage !== 'all' ? { page_id: selectedPage } : {}),
    ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
    ...(searchInput.trim() ? { search: searchInput.trim() } : {}),
  }

  const listQuery = useQuery({
    queryKey: ['customer', user?.id, 'messenger-conversations', listParams],
    queryFn: ({ signal }) => messengerApi.listConversations(listParams, { signal }),
    staleTime: 5_000,
    refetchInterval: 5_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })

  const conversations = listQuery.data?.items || []
  const activeId =
    conversations.some((c) => c.id === selectedId) ? selectedId : conversations[0]?.id || null

  const detailQuery = useQuery({
    queryKey: ['customer', user?.id, 'messenger-conversation', activeId],
    queryFn: ({ signal }) => messengerApi.getConversation(activeId, { signal }),
    enabled: Boolean(activeId),
    staleTime: 5_000,
    refetchInterval: 5_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
  })

  const syncMutation = useMutation({
    mutationFn: () => messengerApi.syncMessages(selectedPage),
    onSuccess: (res) => {
      setActionError('')
      const newCount = Number(res?.new_messages || 0)
      const repliedCount = Number(res?.replied || 0)
      setSyncNotice(
        newCount > 0
          ? `Synced ${newCount} new message${newCount === 1 ? '' : 's'} (${repliedCount} auto-replied).`
          : 'No new Messenger messages found on Facebook.',
      )
      setTimeout(() => setSyncNotice(''), 4000)
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversations'] })
      if (activeId) {
        queryClient.invalidateQueries({
          queryKey: ['customer', user?.id, 'messenger-conversation', activeId],
        })
      }
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'alerts'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to sync Messenger messages.')
    },
  })

  const replyMutation = useMutation({
    mutationFn: ({ convId, message }) => messengerApi.replyToConversation(convId, message),
    onSuccess: () => {
      setMessageInput('')
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversation', activeId] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversations'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'alerts'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to send Messenger reply.')
    },
  })

  const retryMutation = useMutation({
    mutationFn: (msgId) => messengerApi.retryMessage(msgId),
    onSuccess: () => {
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversation', activeId] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversations'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'alerts'] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Retry failed.')
    },
  })

  const toggleAutoMutation = useMutation({
    mutationFn: ({ convId, enabled }) => messengerApi.toggleConversationAutoReply(convId, enabled),
    onSuccess: () => {
      setActionError('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversation', activeId] })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-conversations'] })
    },
    onError: (err) => {
      setActionError(err?.response?.data?.detail || 'Failed to update auto-reply toggle.')
    },
  })

  const pages = pagesQuery.data?.items || []
  const activeConversation = detailQuery.data?.conversation || null
  const messages = detailQuery.data?.messages || []
  const withinWindow = Boolean(activeConversation?.within_messaging_window)
  const lastMessageId = messages.length > 0 ? messages[messages.length - 1]?.id : null

  useEffect(() => {
    const el = messagesContainerRef.current
    if (!el || !activeConversation?.id || messages.length === 0) return
    const key = `${activeConversation.id}:${messages.length}:${lastMessageId || ''}`
    if (lastScrolledKeyRef.current === key) return
    lastScrolledKeyRef.current = key
    el.scrollTop = el.scrollHeight
  }, [activeConversation?.id, messages.length, lastMessageId])

  function handleSendMessage(e) {
    e.preventDefault()
    const trimmed = messageInput.trim()
    if (!trimmed || !activeConversation || !withinWindow) return
    replyMutation.mutate({ convId: activeConversation.id, message: trimmed })
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Messenger Inbox"
        subtitle="Real Facebook Messenger conversations, auto-replies, and manual responses."
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={syncMutation.isPending}
              onClick={() => syncMutation.mutate()}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncMutation.isPending ? 'animate-spin' : ''}`} />
              <span>{syncMutation.isPending ? 'Syncing...' : 'Sync Now'}</span>
            </button>
            <button
              type="button"
              disabled={listQuery.isFetching || detailQuery.isFetching}
              onClick={() => {
                listQuery.refetch()
                if (activeId) detailQuery.refetch()
              }}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${
                  listQuery.isFetching || detailQuery.isFetching ? 'animate-spin' : ''
                }`}
              />
              <span>Refresh</span>
            </button>
          </div>
        }
      />

      {syncNotice && (
        <div
          className="rounded-xl px-4 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            color: 'var(--text-primary)',
            border: '1px solid var(--border-subtle)',
          }}
        >
          {syncNotice}
        </div>
      )}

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
            onClick={() => setActionError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Filters */}
      <div className="mj-surface flex flex-wrap items-center gap-2.5 rounded-xl p-3">
        <div className="relative min-w-[200px] flex-1">
          <Search
            className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2"
            style={{ color: 'var(--text-muted)' }}
          />
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search conversations..."
            className="mj-input w-full rounded-lg py-1.5 pl-8 pr-3 text-sm"
          />
        </div>

        <select
          value={selectedPage}
          onChange={(e) => setSelectedPage(e.target.value)}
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
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by conversation status"
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Statuses</option>
          <option value="waiting">Waiting</option>
          <option value="replied">Replied</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      {listQuery.isLoading && !listQuery.data ? (
        <TableSkeleton rows={5} columns={3} />
      ) : listQuery.isError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load Messenger conversations.
          </p>
          <button
            type="button"
            onClick={() => listQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : conversations.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title="No Messenger conversations yet"
          description="Incoming Facebook Messenger conversations will appear here automatically once Meta delivers messages webhook events."
        />
      ) : (
        <div className="mj-surface grid min-h-[560px] grid-cols-1 overflow-hidden rounded-xl lg:h-[620px] lg:grid-cols-12">
          {/* Conversation list */}
          <aside
            className="flex min-h-0 flex-col border-b lg:col-span-4 lg:border-b-0 lg:border-r"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <div
              className="shrink-0 border-b px-4 py-3"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <p
                className="text-[11px] font-semibold uppercase tracking-wider"
                style={{ color: 'var(--text-muted)' }}
              >
                Conversations ({listQuery.data?.total ?? conversations.length})
              </p>
            </div>
            <ul
              className="max-h-[320px] flex-1 divide-y overflow-y-auto lg:max-h-none"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              {conversations.map((conv) => {
                const isSelected = activeId === conv.id
                return (
                  <li key={conv.id} style={{ borderColor: 'var(--border-subtle)' }}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedId(conv.id)
                        setActionError('')
                      }}
                      className="w-full px-4 py-3 text-left transition-colors cursor-pointer"
                      style={{
                        backgroundColor: isSelected ? 'var(--bg-surface-hover)' : 'transparent',
                      }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className="truncate text-sm font-medium"
                            style={{ color: 'var(--text-primary)' }}
                          >
                            {conv.customer_name}
                          </span>
                          {conv.unread_count > 0 && (
                            <span
                              className="inline-flex h-4 min-w-[16px] items-center justify-center rounded-full px-1 text-[10px] font-bold"
                              style={{
                                backgroundColor: 'var(--bg-inverse)',
                                color: 'var(--text-inverse)',
                              }}
                            >
                              {conv.unread_count}
                            </span>
                          )}
                        </div>
                        <span
                          className="shrink-0 text-[11px]"
                          style={{ color: 'var(--text-muted)' }}
                        >
                          {formatTime(conv.last_message_at)}
                        </span>
                      </div>
                      <p
                        className="mt-1 line-clamp-1 text-xs"
                        style={{ color: 'var(--text-secondary)' }}
                      >
                        {conv.last_message_preview || 'No messages yet'}
                      </p>
                      <div className="mt-2 flex items-center justify-between gap-2">
                        <span
                          className="truncate text-[11px]"
                          style={{ color: 'var(--text-muted)' }}
                        >
                          {conv.page_name || 'Facebook Page'}
                        </span>
                        <StatusBadge status={conv.status} />
                      </div>
                    </button>
                  </li>
                )
              })}
            </ul>
          </aside>

          {/* Selected conversation thread */}
          <section className="flex min-h-0 flex-col lg:col-span-8">
            {activeConversation ? (
              <>
                <div
                  className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3"
                  style={{ borderColor: 'var(--border-subtle)' }}
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2
                        className="truncate text-sm font-semibold"
                        style={{ color: 'var(--text-primary)' }}
                      >
                        {activeConversation.customer_name}
                      </h2>
                      <span
                        className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[10px] font-medium"
                        style={{
                          backgroundColor: 'var(--bg-subtle)',
                          color: withinWindow ? 'var(--text-primary)' : 'var(--text-muted)',
                        }}
                      >
                        <Clock className="h-3 w-3" />
                        {withinWindow ? '24h window open' : '24h window expired'}
                      </span>
                    </div>
                    <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                      {activeConversation.page_name}
                    </p>
                  </div>

                  <motion.button
                    type="button"
                    whileTap={{ scale: 0.97 }}
                    disabled={toggleAutoMutation.isPending}
                    onClick={() =>
                      toggleAutoMutation.mutate({
                        convId: activeConversation.id,
                        enabled: !activeConversation.ai_auto_reply_enabled,
                      })
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors disabled:opacity-60"
                    style={
                      activeConversation.ai_auto_reply_enabled
                        ? {
                            backgroundColor: 'var(--bg-inverse)',
                            color: 'var(--text-inverse)',
                            borderColor: 'var(--bg-inverse)',
                          }
                        : {
                            backgroundColor: 'var(--bg-subtle)',
                            color: 'var(--text-secondary)',
                            borderColor: 'var(--border-subtle)',
                          }
                    }
                  >
                    <Bot className="h-3.5 w-3.5" />
                    Auto-Reply: {activeConversation.ai_auto_reply_enabled ? 'On' : 'Off'}
                  </motion.button>
                </div>

                <div
                  ref={messagesContainerRef}
                  className="max-h-[460px] min-h-0 flex-1 space-y-3 overflow-y-auto p-4 lg:max-h-none"
                  style={{ backgroundColor: 'var(--bg-app)' }}
                >
                  {detailQuery.isLoading && messages.length === 0 ? (
                    <TableSkeleton rows={3} columns={2} />
                  ) : messages.length === 0 ? (
                    <p className="py-8 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                      No messages recorded in this thread yet.
                    </p>
                  ) : (
                    messages.map((msg) => {
                      const isCustomer = msg.sender_type === 'customer'
                      const isFailed = msg.delivery_status === 'failed'
                      const hasBody = Boolean(String(msg.body || '').trim())
                      const parsedErr = isFailed ? parseAiError(msg.error_message) : null
                      const aiMeta = !isCustomer ? formatAiMeta(msg.ai_provider, msg.ai_model) : ''
                      const canRetry = canRetryMessengerMessage(msg, withinWindow)
                      const statusLabel = !isCustomer
                        ? formatDeliveryStatusLabel(msg.delivery_status)
                        : ''
                      return (
                        <motion.div
                          key={msg.id}
                          initial={{ opacity: 0, y: 6 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={TRANSITION_FAST}
                          className={`flex flex-col ${isCustomer ? 'items-start' : 'items-end'}`}
                        >
                          {isFailed && !hasBody ? (
                            <div
                              className="max-w-[85%] space-y-1.5 rounded-xl border px-3.5 py-2.5 text-xs"
                              style={{
                                backgroundColor: 'var(--bg-offwhite)',
                                color: 'var(--text-on-offwhite)',
                                borderColor: 'var(--border-strong)',
                              }}
                            >
                              <div className="flex flex-wrap items-center gap-1.5 font-semibold">
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                                <span>{parsedErr?.title || 'Reply failed'}</span>
                                {parsedErr?.category && (
                                  <span className="rounded border border-current px-1.5 py-0.5 text-[10px] font-medium uppercase">
                                    {parsedErr.category}
                                  </span>
                                )}
                              </div>
                              <p className="opacity-90 leading-relaxed">
                                {parsedErr?.description || 'No reply was generated or sent.'}
                              </p>
                              {parsedErr?.detail && parsedErr.detail !== parsedErr.description && (
                                <p className="text-[11px] opacity-75 break-words">
                                  Details: {parsedErr.detail}
                                </p>
                              )}
                              {parsedErr?.actionTo && parsedErr?.actionLabel && (
                                <Link
                                  to={parsedErr.actionTo}
                                  className="inline-block pt-0.5 text-[11px] font-semibold underline"
                                >
                                  {parsedErr.actionLabel}
                                </Link>
                              )}
                            </div>
                          ) : (
                            <div
                              className="max-w-[80%] space-y-1 rounded-xl px-3.5 py-2.5 text-sm"
                              style={
                                isCustomer
                                  ? {
                                      backgroundColor: 'var(--bg-surface)',
                                      color: 'var(--text-primary)',
                                      border: '1px solid var(--border-subtle)',
                                    }
                                  : isFailed
                                    ? {
                                        backgroundColor: 'var(--bg-offwhite)',
                                        color: 'var(--text-on-offwhite)',
                                        border: '1px solid var(--border-strong)',
                                      }
                                    : {
                                        backgroundColor: 'var(--bg-inverse)',
                                        color: 'var(--text-inverse)',
                                      }
                              }
                            >
                              {hasBody ? (
                                <p className="whitespace-pre-wrap break-words">{msg.body}</p>
                              ) : !msg.postback_payload && !(msg.attachments?.length > 0) ? (
                                <p className="text-xs italic opacity-70">(No message text)</p>
                              ) : null}
                              {msg.postback_payload && (
                                <p className="text-[11px] opacity-75">
                                  Payload: {msg.postback_payload}
                                </p>
                              )}
                              {msg.attachments?.length > 0 && (
                                <p className="text-[11px] opacity-75">
                                  Attachments: {msg.attachments.map((a) => a.type).join(', ')}
                                </p>
                              )}
                              {isFailed && parsedErr && (
                                <div className="space-y-1 border-t border-current/20 pt-1.5 text-[11px]">
                                  <div className="flex flex-wrap items-center gap-1.5 font-semibold">
                                    <span>{parsedErr.title}</span>
                                    {parsedErr.category && (
                                      <span className="rounded border border-current px-1 py-0 text-[9px] uppercase">
                                        {parsedErr.category}
                                      </span>
                                    )}
                                  </div>
                                  <p className="opacity-90">{parsedErr.description}</p>
                                  {parsedErr.actionTo && parsedErr.actionLabel && (
                                    <Link
                                      to={parsedErr.actionTo}
                                      className="inline-block font-semibold underline"
                                    >
                                      {parsedErr.actionLabel}
                                    </Link>
                                  )}
                                </div>
                              )}
                            </div>
                          )}
                          <div
                            className="mt-1 flex flex-wrap items-center gap-2 text-[11px]"
                            style={{ color: 'var(--text-muted)' }}
                          >
                            <span>
                              {isCustomer
                                ? activeConversation.customer_name
                                : formatMessengerReplyMode(msg)}
                              {aiMeta ? ` · ${aiMeta}` : ''}
                              {' · '}
                              {formatTime(msg.timestamp)}
                            </span>
                            {!isCustomer && statusLabel && (
                              <StatusBadge
                                status={msg.delivery_status}
                                label={statusLabel}
                              />
                            )}
                            {canRetry && (
                              <button
                                type="button"
                                disabled={retryMutation.isPending}
                                onClick={() => retryMutation.mutate(msg.id)}
                                className="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-medium cursor-pointer disabled:opacity-50"
                                style={{
                                  borderColor: 'var(--border-strong)',
                                  color: 'var(--text-primary)',
                                }}
                              >
                                <RotateCcw className="h-2.5 w-2.5" />
                                Retry
                              </button>
                            )}
                          </div>
                        </motion.div>
                      )
                    })
                  )}
                </div>

                <form
                  onSubmit={handleSendMessage}
                  className="space-y-1.5 border-t p-3"
                  style={{
                    backgroundColor: 'var(--bg-surface)',
                    borderColor: 'var(--border-subtle)',
                  }}
                >
                  {!withinWindow && (
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Meta&apos;s 24-hour standard messaging window has expired for this customer.
                      Replies can be sent once the customer sends a new message.
                    </p>
                  )}
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={messageInput}
                      disabled={!withinWindow || replyMutation.isPending}
                      onChange={(e) => setMessageInput(e.target.value)}
                      placeholder={
                        withinWindow
                          ? 'Type a Messenger reply...'
                          : 'Waiting for customer to reopen the 24h window...'
                      }
                      className="mj-input flex-1 rounded-lg px-3 py-2 text-sm disabled:opacity-50"
                    />
                    <motion.button
                      type="submit"
                      whileTap={{ scale: 0.97 }}
                      disabled={!withinWindow || !messageInput.trim() || replyMutation.isPending}
                      className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Send className="h-4 w-4" />
                      <span>{replyMutation.isPending ? 'Sending...' : 'Send'}</span>
                    </motion.button>
                  </div>
                </form>
              </>
            ) : (
              <div
                className="flex flex-1 items-center justify-center p-8 text-sm"
                style={{ color: 'var(--text-muted)' }}
              >
                Select a conversation to view messages.
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
