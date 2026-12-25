import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { AlertTriangle, Check, Edit2, Plus, Trash2 } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { automationApi } from '../services/automationApi'
import { pagesApi } from '../services/pagesApi'
import { toastVariants } from '../utils/motion'

const EMPTY_RULE = {
  name: '',
  keyword: '',
  reply_text: '',
  priority: 100,
  facebook_page_id: '',
  is_enabled: true,
}

export default function ReplySettingsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [draftSettings, setDraftSettings] = useState({})
  const [savedNotice, setSavedNotice] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')
  const [editingRuleId, setEditingRuleId] = useState(null)
  const [ruleForm, setRuleForm] = useState(EMPTY_RULE)

  const settingsQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-settings'],
    queryFn: ({ signal }) => automationApi.getReplySettings({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const rulesQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-rules'],
    queryFn: ({ signal }) => automationApi.listRules({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const serverSettings = settingsQuery.data || {}
  const commentAutoReply =
    draftSettings.comment_auto_reply ?? Boolean(serverSettings.comment_auto_reply)
  const defaultCommentReply =
    draftSettings.default_comment_reply ?? (serverSettings.default_comment_reply || '')

  const saveSettingsMutation = useMutation({
    mutationFn: (payload) => automationApi.updateReplySettings(payload),
    onSuccess: () => {
      setDraftSettings({})
      setErrorMsg('')
      setSavedNotice(true)
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-settings'] })
      setTimeout(() => setSavedNotice(false), 2500)
    },
    onError: (err) => {
      setErrorMsg(err?.response?.data?.detail || 'Failed to save reply settings.')
    },
  })

  const togglePageMutation = useMutation({
    mutationFn: ({ id, enabled }) => pagesApi.toggleAutomation(id, enabled),
    onSuccess: () => {
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'pages'] })
    },
    onError: (err) => {
      setErrorMsg(
        err?.response?.data?.detail ||
          'Cannot enable automation until Page connection, permissions, and feed webhook are active.',
      )
    },
  })

  const createRuleMutation = useMutation({
    mutationFn: (payload) => automationApi.createRule(payload),
    onSuccess: () => {
      setRuleForm(EMPTY_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => {
      setErrorMsg(err?.response?.data?.detail || 'Failed to create rule.')
    },
  })

  const updateRuleMutation = useMutation({
    mutationFn: ({ id, payload }) => automationApi.updateRule(id, payload),
    onSuccess: () => {
      setEditingRuleId(null)
      setRuleForm(EMPTY_RULE)
      setErrorMsg('')
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => {
      setErrorMsg(err?.response?.data?.detail || 'Failed to update rule.')
    },
  })

  const deleteRuleMutation = useMutation({
    mutationFn: (id) => automationApi.deleteRule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    },
    onError: (err) => {
      setErrorMsg(err?.response?.data?.detail || 'Failed to delete rule.')
    },
  })

  const rules = rulesQuery.data?.items || []
  const pages = pagesQuery.data?.items || []

  function handleSaveSettings(e) {
    e.preventDefault()
    saveSettingsMutation.mutate({
      comment_auto_reply: commentAutoReply,
      default_comment_reply: defaultCommentReply,
    })
  }

  function handleRuleSubmit(e) {
    e.preventDefault()
    if (!ruleForm.name.trim() || !ruleForm.keyword.trim() || !ruleForm.reply_text.trim()) {
      setErrorMsg('Rule name, keyword, and reply text are required.')
      return
    }
    const payload = {
      name: ruleForm.name.trim(),
      keyword: ruleForm.keyword.trim(),
      reply_text: ruleForm.reply_text.trim(),
      priority: Number(ruleForm.priority) || 100,
      is_enabled: Boolean(ruleForm.is_enabled),
      facebook_page_id: ruleForm.facebook_page_id || null,
    }
    if (editingRuleId) {
      updateRuleMutation.mutate({ id: editingRuleId, payload })
    } else {
      createRuleMutation.mutate(payload)
    }
  }

  function startEditRule(rule) {
    setEditingRuleId(rule.id)
    setRuleForm({
      name: rule.name,
      keyword: rule.keyword,
      reply_text: rule.reply_text,
      priority: rule.priority,
      facebook_page_id: rule.facebook_page_id || '',
      is_enabled: rule.is_enabled,
    })
  }

  if (settingsQuery.isLoading && !settingsQuery.data) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Reply Settings"
          subtitle="Configure real Facebook comment auto-reply rules and defaults."
        />
        <TableSkeleton rows={4} columns={3} />
      </div>
    )
  }

  return (
    <div className="max-w-3xl space-y-5">
      <PageHeader
        title="Reply Settings"
        subtitle="Configure Facebook comment auto-reply rules, defaults, and per-Page switches."
      />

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

      {/* Global Comment Auto-Reply & Default Reply */}
      <form onSubmit={handleSaveSettings} className="mj-surface space-y-4 rounded-xl p-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Global Comment Auto-Reply
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Master switch for automatic Facebook comment replies across your workspace.
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={commentAutoReply}
            onClick={() =>
              setDraftSettings((prev) => ({
                ...prev,
                comment_auto_reply: !commentAutoReply,
              }))
            }
            className="relative inline-flex h-5 w-9 shrink-0 rounded-full border transition-colors cursor-pointer"
            style={{
              backgroundColor: commentAutoReply ? 'var(--bg-inverse)' : 'var(--bg-subtle)',
              borderColor: 'var(--border-strong)',
            }}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
                commentAutoReply ? 'translate-x-4' : 'translate-x-0.5'
              }`}
              style={{
                marginTop: '1px',
                backgroundColor: commentAutoReply
                  ? 'var(--text-inverse)'
                  : 'var(--text-secondary)',
              }}
            />
          </button>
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
              setDraftSettings((prev) => ({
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
            disabled={saveSettingsMutation.isPending}
            className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
          >
            {saveSettingsMutation.isPending ? 'Saving...' : 'Save Settings'}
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
                Saved
              </motion.span>
            )}
          </AnimatePresence>
        </div>
      </form>

      {/* Per-Page Automation Switches */}
      <section className="mj-surface space-y-3 rounded-xl p-4">
        <div>
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Per-Page Automation
          </h2>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            Automation can only be enabled when a Page has a valid token, required permissions, and
            an active feed webhook subscription.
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
                        status={p.webhook_subscribed ? 'connected' : 'pending'}
                        label={p.webhook_subscribed ? 'Webhook Active' : 'Webhook Missing'}
                      />
                    </div>
                    {blocked && p.automation_blockers?.length > 0 && (
                      <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {p.automation_blockers.join(' ')}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={p.automation_enabled}
                    disabled={blocked || togglePageMutation.isPending}
                    onClick={() =>
                      togglePageMutation.mutate({ id: p.id, enabled: !p.automation_enabled })
                    }
                    className={`relative inline-flex h-5 w-9 shrink-0 rounded-full border transition-colors ${
                      blocked ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer'
                    }`}
                    style={{
                      backgroundColor: p.automation_enabled
                        ? 'var(--bg-inverse)'
                        : 'var(--bg-subtle)',
                      borderColor: 'var(--border-strong)',
                    }}
                  >
                    <span
                      className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
                        p.automation_enabled ? 'translate-x-4' : 'translate-x-0.5'
                      }`}
                      style={{
                        marginTop: '1px',
                        backgroundColor: p.automation_enabled
                          ? 'var(--text-inverse)'
                          : 'var(--text-secondary)',
                      }}
                    />
                  </button>
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* Keyword Reply Rules */}
      <section className="mj-surface space-y-4 rounded-xl p-4">
        <div>
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Keyword Reply Rules
          </h2>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            Case-insensitive keyword matching. Higher priority runs first.
          </p>
        </div>

        <form onSubmit={handleRuleSubmit} className="mj-surface-subtle space-y-3 rounded-lg p-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              type="text"
              value={ruleForm.name}
              onChange={(e) => setRuleForm((r) => ({ ...r, name: e.target.value }))}
              placeholder="Rule name (e.g. Price inquiry)"
              className="mj-input rounded-lg px-3 py-1.5 text-sm"
            />
            <input
              type="text"
              value={ruleForm.keyword}
              onChange={(e) => setRuleForm((r) => ({ ...r, keyword: e.target.value }))}
              placeholder="Keyword (e.g. price)"
              className="mj-input rounded-lg px-3 py-1.5 text-sm"
            />
            <select
              value={ruleForm.facebook_page_id}
              onChange={(e) =>
                setRuleForm((r) => ({ ...r, facebook_page_id: e.target.value }))
              }
              aria-label="Rule scope"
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
              value={ruleForm.priority}
              onChange={(e) => setRuleForm((r) => ({ ...r, priority: e.target.value }))}
              placeholder="Priority (100 = default)"
              className="mj-input rounded-lg px-3 py-1.5 text-sm"
            />
          </div>
          <textarea
            rows={2}
            value={ruleForm.reply_text}
            onChange={(e) => setRuleForm((r) => ({ ...r, reply_text: e.target.value }))}
            placeholder="Reply message to post on Facebook..."
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={createRuleMutation.isPending || updateRuleMutation.isPending}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>{editingRuleId ? 'Update Rule' : 'Add Rule'}</span>
            </button>
            {editingRuleId && (
              <button
                type="button"
                onClick={() => {
                  setEditingRuleId(null)
                  setRuleForm(EMPTY_RULE)
                }}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                Cancel
              </button>
            )}
          </div>
        </form>

        {rules.length === 0 ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            No keyword rules created yet. Add one above to automate replies.
          </p>
        ) : (
          <div className="space-y-2">
            {rules.map((rule) => (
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
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      updateRuleMutation.mutate({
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
                    onClick={() => startEditRule(rule)}
                    aria-label="Edit rule"
                    className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                  >
                    <Edit2 className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteRuleMutation.mutate(rule.id)}
                    aria-label="Delete rule"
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

      {/* AI Reply placeholder (disabled - no AI provider configured yet) */}
      <section className="mj-surface rounded-xl p-4 opacity-75">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              AI Reply Engine
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              AI Knowledge Base powered replies are not configured yet and will be added in a future
              phase.
            </p>
          </div>
          <StatusBadge status="pending" label="Coming Soon" />
        </div>
      </section>
    </div>
  )
}
