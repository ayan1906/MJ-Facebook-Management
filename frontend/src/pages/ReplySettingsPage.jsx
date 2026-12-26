import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { AlertTriangle, Check, Edit2, Plus, Trash2 } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { automationApi } from '../services/automationApi'
import { messengerApi } from '../services/messengerApi'
import { pagesApi } from '../services/pagesApi'
import { toastVariants } from '../utils/motion'

const EMPTY_COMMENT_RULE = {
  name: '',
  keyword: '',
  reply_text: '',
  priority: 100,
  facebook_page_id: '',
  is_enabled: true,
}

const EMPTY_MESSENGER_RULE = {
  name: '',
  keyword: '',
  reply_text: '',
  match_type: 'contains',
  priority: 100,
  facebook_page_id: '',
  is_enabled: true,
}

function ToggleSwitch({ checked, disabled, onClick, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-label={label}
      aria-checked={checked}
      disabled={disabled}
      onClick={onClick}
      className={`relative inline-flex h-5 w-9 shrink-0 rounded-full border transition-colors ${
        disabled ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer'
      }`}
      style={{
        backgroundColor: checked ? 'var(--bg-inverse)' : 'var(--bg-subtle)',
        borderColor: 'var(--border-strong)',
      }}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
          checked ? 'translate-x-4' : 'translate-x-0.5'
        }`}
        style={{
          marginTop: '1px',
          backgroundColor: checked ? 'var(--text-inverse)' : 'var(--text-secondary)',
        }}
      />
    </button>
  )
}

export default function ReplySettingsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [activeTab, setActiveTab] = useState('comments')
  const [errorMsg, setErrorMsg] = useState('')
  const [savedNotice, setSavedNotice] = useState('')

  // Comment state (kept completely independent)
  const [draftCommentSettings, setDraftCommentSettings] = useState({})
  const [editingCommentRuleId, setEditingCommentRuleId] = useState(null)
  const [commentRuleForm, setCommentRuleForm] = useState(EMPTY_COMMENT_RULE)

  // Messenger state
  const [draftMessengerSettings, setDraftMessengerSettings] = useState({})
  const [editingMessengerRuleId, setEditingMessengerRuleId] = useState(null)
  const [messengerRuleForm, setMessengerRuleForm] = useState(EMPTY_MESSENGER_RULE)

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  // Comment queries
  const commentSettingsQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-settings'],
    queryFn: ({ signal }) => automationApi.getReplySettings({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })
  const commentRulesQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-rules'],
    queryFn: ({ signal }) => automationApi.listRules({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  // Messenger queries
  const messengerSettingsQuery = useQuery({
    queryKey: ['customer', user?.id, 'messenger-settings'],
    queryFn: ({ signal }) => messengerApi.getSettings({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })
  const messengerRulesQuery = useQuery({
    queryKey: ['customer', user?.id, 'messenger-rules'],
    queryFn: ({ signal }) => messengerApi.listRules({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  function flashSaved(msg) {
    setSavedNotice(msg)
    setTimeout(() => setSavedNotice(''), 2500)
  }

  // Comment mutations
  const saveCommentSettingsMutation = useMutation({
    mutationFn: (payload) => automationApi.updateReplySettings(payload),
    onSuccess: () => {
      setDraftCommentSettings({})
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-settings'] })
      flashSaved('Saved')
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to save comment settings.'),
  })
  const toggleCommentPageMutation = useMutation({
    mutationFn: ({ id, enabled }) => pagesApi.toggleAutomation(id, enabled),
    onSuccess: () => {
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onError: (err) =>
      setErrorMsg(
        err?.response?.data?.detail ||
          'Cannot enable comment automation until Page connection, permissions, and feed webhook are active.',
      ),
  })
  const createCommentRuleMutation = useMutation({
    mutationFn: (payload) => automationApi.createRule(payload),
    onSuccess: () => {
      setCommentRuleForm(EMPTY_COMMENT_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to create rule.'),
  })
  const updateCommentRuleMutation = useMutation({
    mutationFn: ({ id, payload }) => automationApi.updateRule(id, payload),
    onSuccess: () => {
      setEditingCommentRuleId(null)
      setCommentRuleForm(EMPTY_COMMENT_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to update rule.'),
  })
  const deleteCommentRuleMutation = useMutation({
    mutationFn: (id) => automationApi.deleteRule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to delete rule.'),
  })

  // Messenger mutations
  const saveMessengerSettingsMutation = useMutation({
    mutationFn: (payload) => messengerApi.updateSettings(payload),
    onSuccess: () => {
      setDraftMessengerSettings({})
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-settings'] })
      flashSaved('Saved')
    },
    onError: (err) =>
      setErrorMsg(err?.response?.data?.detail || 'Failed to save Messenger settings.'),
  })
  const toggleMessengerPageMutation = useMutation({
    mutationFn: ({ id, enabled }) => pagesApi.toggleMessengerAutomation(id, enabled),
    onSuccess: () => {
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onError: (err) =>
      setErrorMsg(
        err?.response?.data?.detail ||
          'Cannot enable Messenger automation until Page connection, pages_messaging permission, and messages webhook are active.',
      ),
  })
  const createMessengerRuleMutation = useMutation({
    mutationFn: (payload) => messengerApi.createRule(payload),
    onSuccess: () => {
      setMessengerRuleForm(EMPTY_MESSENGER_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to create Messenger rule.'),
  })
  const updateMessengerRuleMutation = useMutation({
    mutationFn: ({ id, payload }) => messengerApi.updateRule(id, payload),
    onSuccess: () => {
      setEditingMessengerRuleId(null)
      setMessengerRuleForm(EMPTY_MESSENGER_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to update Messenger rule.'),
  })
  const deleteMessengerRuleMutation = useMutation({
    mutationFn: (id) => messengerApi.deleteRule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-rules'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to delete Messenger rule.'),
  })

  const pages = pagesQuery.data?.items || []
  const commentRules = commentRulesQuery.data?.items || []
  const messengerRules = messengerRulesQuery.data?.items || []

  const commentServer = commentSettingsQuery.data || {}
  const commentAutoReply =
    draftCommentSettings.comment_auto_reply ?? Boolean(commentServer.comment_auto_reply)
  const defaultCommentReply =
    draftCommentSettings.default_comment_reply ?? (commentServer.default_comment_reply || '')

  const messengerServer = messengerSettingsQuery.data || {}
  const messengerAutoReply =
    draftMessengerSettings.messenger_auto_reply ?? Boolean(messengerServer.messenger_auto_reply)
  const defaultMessengerReply =
    draftMessengerSettings.default_messenger_reply ??
    (messengerServer.default_messenger_reply || '')

  if (
    activeTab === 'comments' &&
    commentSettingsQuery.isLoading &&
    !commentSettingsQuery.data
  ) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Reply Settings"
          subtitle="Configure independent Comment and Messenger auto-reply rules."
        />
        <TableSkeleton rows={4} columns={3} />
      </div>
    )
  }

  return (
    <div className="max-w-3xl space-y-5">
      <PageHeader
        title="Reply Settings"
        subtitle="Configure independent auto-reply rules and defaults for Comments and Messenger."
      />

      <div
        className="mj-surface-subtle rounded-xl px-4 py-3 text-xs"
        style={{ color: 'var(--text-secondary)' }}
      >
        Workspace reply modes (AI Reply / Auto Reply / Manual) are configured in{' '}
        <Link
          to="/ai-settings"
          className="font-medium underline"
          style={{ color: 'var(--text-primary)' }}
        >
          AI Settings
        </Link>
        . The legacy Auto-Reply switches on this page control <strong>auto_reply</strong> mode
        only and do not disable <strong>ai_reply</strong> mode.
      </div>

      {/* Channel Tabs */}
      <div className="flex items-center gap-2 border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { key: 'comments', label: 'Comment Auto-Reply' },
          { key: 'messenger', label: 'Messenger Auto-Reply' },
        ].map((tab) => {
          const active = activeTab === tab.key
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setActiveTab(tab.key)
                setErrorMsg('')
              }}
              className="rounded-lg border px-3.5 py-1.5 text-xs font-medium cursor-pointer transition-colors"
              style={
                active
                  ? {
                      backgroundColor: 'var(--bg-inverse)',
                      color: 'var(--text-inverse)',
                      borderColor: 'var(--bg-inverse)',
                    }
                  : {
                      backgroundColor: 'transparent',
                      color: 'var(--text-secondary)',
                      borderColor: 'var(--border-subtle)',
                    }
              }
            >
              {tab.label}
            </button>
          )
        })}
        <Link
          to="/reply-history"
          className="ml-auto text-xs font-medium hover:underline"
          style={{ color: 'var(--text-secondary)' }}
        >
          View Reply History →
        </Link>
      </div>

      {errorMsg && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
          <button
            type="button"
            onClick={() => setErrorMsg('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {activeTab === 'comments' ? (
        <>
          {/* Global Comment Auto-Reply */}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              saveCommentSettingsMutation.mutate({
                comment_auto_reply: commentAutoReply,
                default_comment_reply: defaultCommentReply,
              })
            }}
            className="mj-surface space-y-4 rounded-xl p-4"
          >
            <div className="flex items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Global Comment Auto-Reply
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                  Master switch for automatic Facebook comment replies across your workspace.
                </p>
              </div>
              <ToggleSwitch
                label="Global Comment Auto-Reply"
                checked={commentAutoReply}
                onClick={() =>
                  setDraftCommentSettings((prev) => ({
                    ...prev,
                    comment_auto_reply: !commentAutoReply,
                  }))
                }
              />
            </div>

            <div>
              <label
                htmlFor="default-comment-reply"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Default Fallback Comment Reply
              </label>
              <textarea
                id="default-comment-reply"
                rows={2}
                value={defaultCommentReply}
                onChange={(e) =>
                  setDraftCommentSettings((prev) => ({
                    ...prev,
                    default_comment_reply: e.target.value,
                  }))
                }
                placeholder="Used when no keyword rule matches. Leave empty to skip unmatched comments."
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="flex items-center gap-3">
              <motion.button
                type="submit"
                whileTap={{ scale: 0.97 }}
                disabled={saveCommentSettingsMutation.isPending}
                className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
              >
                {saveCommentSettingsMutation.isPending ? 'Saving...' : 'Save Settings'}
              </motion.button>
              <AnimatePresence>
                {savedNotice && (
                  <motion.span
                    variants={toastVariants}
                    initial="initial"
                    animate="animate"
                    exit="exit"
                    className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium"
                    style={{
                      backgroundColor: 'var(--bg-offwhite)',
                      color: 'var(--text-on-offwhite)',
                    }}
                  >
                    <Check className="h-3.5 w-3.5" />
                    {savedNotice}
                  </motion.span>
                )}
              </AnimatePresence>
            </div>
          </form>

          {/* Per-Page Comment Automation */}
          <section className="mj-surface space-y-3 rounded-xl p-4">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Per-Page Comment Automation
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                Requires a valid token, comment permissions, and an active feed webhook subscription.
              </p>
            </div>
            {pages.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No Facebook Pages connected yet.
              </p>
            ) : (
              <div className="space-y-2">
                {pages.map((p) => {
                  const blocked = !p.automation_enabled && !p.automation_ready
                  return (
                    <div
                      key={p.id}
                      className="mj-surface-subtle flex flex-col gap-2 rounded-lg p-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {p.name}
                          </span>
                          <StatusBadge
                            status={p.automation_ready ? 'connected' : 'pending'}
                            label={p.automation_ready ? 'Ready' : 'Setup Incomplete'}
                          />
                        </div>
                        {blocked && p.automation_blockers?.length > 0 && (
                          <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {p.automation_blockers.join(' ')}
                          </p>
                        )}
                      </div>
                      <ToggleSwitch
                        label={`Comment automation for ${p.name}`}
                        checked={p.automation_enabled}
                        disabled={blocked || toggleCommentPageMutation.isPending}
                        onClick={() =>
                          toggleCommentPageMutation.mutate({
                            id: p.id,
                            enabled: !p.automation_enabled,
                          })
                        }
                      />
                    </div>
                  )
                })}
              </div>
            )}
          </section>

          {/* Comment Keyword Rules */}
          <section className="mj-surface space-y-4 rounded-xl p-4">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Comment Keyword Rules
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                Case-insensitive keyword matching. Higher priority runs first.
              </p>
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (
                  !commentRuleForm.name.trim() ||
                  !commentRuleForm.keyword.trim() ||
                  !commentRuleForm.reply_text.trim()
                ) {
                  setErrorMsg('Rule name, keyword, and reply text are required.')
                  return
                }
                const payload = {
                  name: commentRuleForm.name.trim(),
                  keyword: commentRuleForm.keyword.trim(),
                  reply_text: commentRuleForm.reply_text.trim(),
                  priority: Number(commentRuleForm.priority) || 100,
                  is_enabled: Boolean(commentRuleForm.is_enabled),
                  facebook_page_id: commentRuleForm.facebook_page_id || null,
                }
                if (editingCommentRuleId) {
                  updateCommentRuleMutation.mutate({ id: editingCommentRuleId, payload })
                } else {
                  createCommentRuleMutation.mutate(payload)
                }
              }}
              className="mj-surface-subtle space-y-3 rounded-lg p-3"
            >
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  value={commentRuleForm.name}
                  onChange={(e) => setCommentRuleForm((r) => ({ ...r, name: e.target.value }))}
                  placeholder="Rule name (e.g. Price inquiry)"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                />
                <input
                  type="text"
                  value={commentRuleForm.keyword}
                  onChange={(e) => setCommentRuleForm((r) => ({ ...r, keyword: e.target.value }))}
                  placeholder="Keyword (e.g. price)"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                />
                <select
                  value={commentRuleForm.facebook_page_id}
                  onChange={(e) =>
                    setCommentRuleForm((r) => ({ ...r, facebook_page_id: e.target.value }))
                  }
                  aria-label="Comment rule scope"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                >
                  <option value="">All Connected Pages</option>
                  {pages.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={commentRuleForm.priority}
                  onChange={(e) => setCommentRuleForm((r) => ({ ...r, priority: e.target.value }))}
                  placeholder="Priority (100 = default)"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                />
              </div>
              <textarea
                rows={2}
                value={commentRuleForm.reply_text}
                onChange={(e) => setCommentRuleForm((r) => ({ ...r, reply_text: e.target.value }))}
                placeholder="Reply message to post on Facebook..."
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={
                    createCommentRuleMutation.isPending || updateCommentRuleMutation.isPending
                  }
                  className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>{editingCommentRuleId ? 'Update Rule' : 'Add Rule'}</span>
                </button>
                {editingCommentRuleId && (
                  <button
                    type="button"
                    onClick={() => {
                      setEditingCommentRuleId(null)
                      setCommentRuleForm(EMPTY_COMMENT_RULE)
                    }}
                    className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                  >
                    Cancel
                  </button>
                )}
              </div>
            </form>

            {commentRules.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No comment keyword rules created yet.
              </p>
            ) : (
              <div className="space-y-2">
                {commentRules.map((rule) => (
                  <div
                    key={rule.id}
                    className="flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-start sm:justify-between"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {rule.name}
                        </span>
                        <StatusBadge
                          status={rule.is_enabled ? 'connected' : 'disconnected'}
                          label={rule.is_enabled ? 'Enabled' : 'Disabled'}
                        />
                        <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          Keyword: <strong>{rule.keyword}</strong> · Priority {rule.priority}
                        </span>
                      </div>
                      <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                        {rule.reply_text}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          updateCommentRuleMutation.mutate({
                            id: rule.id,
                            payload: { is_enabled: !rule.is_enabled },
                          })
                        }
                        className="mj-btn-secondary rounded-md px-2 py-1 text-[11px] cursor-pointer"
                      >
                        {rule.is_enabled ? 'Disable' : 'Enable'}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingCommentRuleId(rule.id)
                          setCommentRuleForm({
                            name: rule.name,
                            keyword: rule.keyword,
                            reply_text: rule.reply_text,
                            priority: rule.priority,
                            facebook_page_id: rule.facebook_page_id || '',
                            is_enabled: rule.is_enabled,
                          })
                        }}
                        aria-label="Edit comment rule"
                        className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                      >
                        <Edit2 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteCommentRuleMutation.mutate(rule.id)}
                        aria-label="Delete comment rule"
                        className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      ) : (
        <>
          {/* Global Messenger Auto-Reply */}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              saveMessengerSettingsMutation.mutate({
                messenger_auto_reply: messengerAutoReply,
                default_messenger_reply: defaultMessengerReply,
              })
            }}
            className="mj-surface space-y-4 rounded-xl p-4"
          >
            <div className="flex items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Global Messenger Auto-Reply
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                  Master switch for automatic Facebook Messenger replies (independent from comments).
                  Respects Meta&apos;s 24-hour standard messaging window.
                </p>
              </div>
              <ToggleSwitch
                label="Global Messenger Auto-Reply"
                checked={messengerAutoReply}
                onClick={() =>
                  setDraftMessengerSettings((prev) => ({
                    ...prev,
                    messenger_auto_reply: !messengerAutoReply,
                  }))
                }
              />
            </div>

            <div>
              <label
                htmlFor="default-messenger-reply"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Default Fallback Messenger Reply
              </label>
              <textarea
                id="default-messenger-reply"
                rows={2}
                value={defaultMessengerReply}
                onChange={(e) =>
                  setDraftMessengerSettings((prev) => ({
                    ...prev,
                    default_messenger_reply: e.target.value,
                  }))
                }
                placeholder="Sent when no Messenger keyword/postback rule matches. Leave empty to wait for a human agent."
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="flex items-center gap-3">
              <motion.button
                type="submit"
                whileTap={{ scale: 0.97 }}
                disabled={saveMessengerSettingsMutation.isPending}
                className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
              >
                {saveMessengerSettingsMutation.isPending ? 'Saving...' : 'Save Messenger Settings'}
              </motion.button>
              <AnimatePresence>
                {savedNotice && (
                  <motion.span
                    variants={toastVariants}
                    initial="initial"
                    animate="animate"
                    exit="exit"
                    className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium"
                    style={{
                      backgroundColor: 'var(--bg-offwhite)',
                      color: 'var(--text-on-offwhite)',
                    }}
                  >
                    <Check className="h-3.5 w-3.5" />
                    {savedNotice}
                  </motion.span>
                )}
              </AnimatePresence>
            </div>
          </form>

          {/* Per-Page Messenger Automation */}
          <section className="mj-surface space-y-3 rounded-xl p-4">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Per-Page Messenger Automation
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                Requires a valid token, <code>pages_messaging</code> permission, and an active{' '}
                <code>messages</code> webhook subscription.
              </p>
            </div>
            {pages.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No Facebook Pages connected yet.
              </p>
            ) : (
              <div className="space-y-2">
                {pages.map((p) => {
                  const blocked = !p.messenger_automation_enabled && !p.messenger_automation_ready
                  return (
                    <div
                      key={p.id}
                      className="mj-surface-subtle flex flex-col gap-2 rounded-lg p-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {p.name}
                          </span>
                          <StatusBadge
                            status={p.messenger_automation_ready ? 'connected' : 'pending'}
                            label={p.messenger_automation_ready ? 'Ready' : 'Webhook/Perm Missing'}
                          />
                        </div>
                        {blocked && p.messenger_automation_blockers?.length > 0 && (
                          <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                            {p.messenger_automation_blockers.join(' ')}
                          </p>
                        )}
                      </div>
                      <ToggleSwitch
                        label={`Messenger automation for ${p.name}`}
                        checked={Boolean(p.messenger_automation_enabled)}
                        disabled={blocked || toggleMessengerPageMutation.isPending}
                        onClick={() =>
                          toggleMessengerPageMutation.mutate({
                            id: p.id,
                            enabled: !p.messenger_automation_enabled,
                          })
                        }
                      />
                    </div>
                  )
                })}
              </div>
            )}
          </section>

          {/* Messenger Rules */}
          <section className="mj-surface space-y-4 rounded-xl p-4">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Messenger Reply Rules
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                Match incoming Messenger text or button postback payloads. Higher priority runs first.
              </p>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (
                  !messengerRuleForm.name.trim() ||
                  !messengerRuleForm.keyword.trim() ||
                  !messengerRuleForm.reply_text.trim()
                ) {
                  setErrorMsg('Rule name, keyword/payload, and reply text are required.')
                  return
                }
                const payload = {
                  name: messengerRuleForm.name.trim(),
                  keyword: messengerRuleForm.keyword.trim(),
                  reply_text: messengerRuleForm.reply_text.trim(),
                  match_type: messengerRuleForm.match_type || 'contains',
                  priority: Number(messengerRuleForm.priority) || 100,
                  is_enabled: Boolean(messengerRuleForm.is_enabled),
                  facebook_page_id: messengerRuleForm.facebook_page_id || null,
                }
                if (editingMessengerRuleId) {
                  updateMessengerRuleMutation.mutate({ id: editingMessengerRuleId, payload })
                } else {
                  createMessengerRuleMutation.mutate(payload)
                }
              }}
              className="mj-surface-subtle space-y-3 rounded-lg p-3"
            >
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  value={messengerRuleForm.name}
                  onChange={(e) => setMessengerRuleForm((r) => ({ ...r, name: e.target.value }))}
                  placeholder="Rule name (e.g. Pricing DM)"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                />
                <input
                  type="text"
                  value={messengerRuleForm.keyword}
                  onChange={(e) => setMessengerRuleForm((r) => ({ ...r, keyword: e.target.value }))}
                  placeholder="Keyword or postback payload"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                />
                <select
                  value={messengerRuleForm.match_type}
                  onChange={(e) =>
                    setMessengerRuleForm((r) => ({ ...r, match_type: e.target.value }))
                  }
                  aria-label="Match type"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                >
                  <option value="contains">Contains Keyword</option>
                  <option value="exact">Exact Match</option>
                  <option value="postback">Postback Payload</option>
                </select>
                <select
                  value={messengerRuleForm.facebook_page_id}
                  onChange={(e) =>
                    setMessengerRuleForm((r) => ({ ...r, facebook_page_id: e.target.value }))
                  }
                  aria-label="Messenger rule scope"
                  className="mj-input rounded-lg px-3 py-1.5 text-sm"
                >
                  <option value="">All Connected Pages</option>
                  {pages.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <input
                type="number"
                min={1}
                max={1000}
                value={messengerRuleForm.priority}
                onChange={(e) => setMessengerRuleForm((r) => ({ ...r, priority: e.target.value }))}
                placeholder="Priority (100 = default)"
                className="mj-input w-full sm:w-48 rounded-lg px-3 py-1.5 text-sm"
              />
              <textarea
                rows={2}
                value={messengerRuleForm.reply_text}
                onChange={(e) =>
                  setMessengerRuleForm((r) => ({ ...r, reply_text: e.target.value }))
                }
                placeholder="Reply message to send on Messenger..."
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={
                    createMessengerRuleMutation.isPending || updateMessengerRuleMutation.isPending
                  }
                  className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>{editingMessengerRuleId ? 'Update Rule' : 'Add Rule'}</span>
                </button>
                {editingMessengerRuleId && (
                  <button
                    type="button"
                    onClick={() => {
                      setEditingMessengerRuleId(null)
                      setMessengerRuleForm(EMPTY_MESSENGER_RULE)
                    }}
                    className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                  >
                    Cancel
                  </button>
                )}
              </div>
            </form>

            {messengerRules.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No Messenger rules created yet.
              </p>
            ) : (
              <div className="space-y-2">
                {messengerRules.map((rule) => (
                  <div
                    key={rule.id}
                    className="flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-start sm:justify-between"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {rule.name}
                        </span>
                        <StatusBadge
                          status={rule.is_enabled ? 'connected' : 'disconnected'}
                          label={rule.is_enabled ? 'Enabled' : 'Disabled'}
                        />
                        <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {rule.match_type}: <strong>{rule.keyword}</strong> · Priority{' '}
                          {rule.priority}
                        </span>
                      </div>
                      <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                        {rule.reply_text}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          updateMessengerRuleMutation.mutate({
                            id: rule.id,
                            payload: { is_enabled: !rule.is_enabled },
                          })
                        }
                        className="mj-btn-secondary rounded-md px-2 py-1 text-[11px] cursor-pointer"
                      >
                        {rule.is_enabled ? 'Disable' : 'Enable'}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingMessengerRuleId(rule.id)
                          setMessengerRuleForm({
                            name: rule.name,
                            keyword: rule.keyword,
                            reply_text: rule.reply_text,
                            match_type: rule.match_type || 'contains',
                            priority: rule.priority,
                            facebook_page_id: rule.facebook_page_id || '',
                            is_enabled: rule.is_enabled,
                          })
                        }}
                        aria-label="Edit Messenger rule"
                        className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                      >
                        <Edit2 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteMessengerRuleMutation.mutate(rule.id)}
                        aria-label="Delete Messenger rule"
                        className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* AI Reply Settings Shortcut */}
      <section className="mj-surface rounded-xl p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              AI Reply Engine
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Configure Gemini, OpenRouter, OpenAI, or xKiro provider preferences and channel system
              instructions (UI preview).
            </p>
          </div>
          <Link
            to="/ai-settings"
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium"
          >
            Open AI Settings →
          </Link>
        </div>
      </section>
    </div>
  )
}
