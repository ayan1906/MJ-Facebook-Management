import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, Edit2, History, Plus, RefreshCw, Trash2, Zap } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DetailsDrawer from '../components/DetailsDrawer'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { automationApi } from '../services/automationApi'
import { messengerApi } from '../services/messengerApi'
import { pagesApi } from '../services/pagesApi'

const EMPTY_FORM = {
  channel: 'comment',
  name: '',
  facebook_page_id: '',
  keyword: '',
  match_type: 'keyword',
  action_type: 'comment_reply',
  fb_post_id: '',
  reply_text: '',
  private_reply_text: '',
  priority: 100,
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') return detail.detail
  return fallback
}

export default function AutomationRulesPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [search, setSearch] = useState('')
  const [channelFilter, setChannelFilter] = useState('all')
  const [modalOpen, setModalOpen] = useState(false)
  const [editingRule, setEditingRule] = useState(null)
  const [form, setForm] = useState(EMPTY_FORM)
  const [formError, setFormError] = useState('')
  const [historyRule, setHistoryRule] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [notice, setNotice] = useState('')
  const [actionError, setActionError] = useState('')

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: 30_000,
  })

  const commentRulesQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-rules'],
    queryFn: ({ signal }) => automationApi.listRules({ signal }),
    staleTime: 10_000,
  })

  const messengerRulesQuery = useQuery({
    queryKey: ['customer', user?.id, 'messenger-rules'],
    queryFn: ({ signal }) => messengerApi.listRules({ signal }),
    staleTime: 10_000,
  })

  const logsQuery = useQuery({
    queryKey: ['customer', user?.id, 'reply-logs', 'automation-history'],
    queryFn: ({ signal }) => automationApi.listLogs({ page_size: 100 }, { signal }),
    enabled: Boolean(historyRule),
    staleTime: 5_000,
  })

  const pages = useMemo(() => pagesQuery.data?.items || [], [pagesQuery.data])
  const pageNameById = useMemo(
    () => Object.fromEntries(pages.map((p) => [String(p.id), p.name])),
    [pages],
  )

  const combinedRules = useMemo(() => {
    const cRaw = commentRulesQuery.data?.items || commentRulesQuery.data || []
    const mRaw = messengerRulesQuery.data?.items || messengerRulesQuery.data || []
    const cList = (Array.isArray(cRaw) ? cRaw : []).map((r) => ({ ...r, channel: 'comment' }))
    const mList = (Array.isArray(mRaw) ? mRaw : []).map((r) => ({ ...r, channel: 'messenger' }))
    return [...cList, ...mList].sort((a, b) => (a.priority ?? 100) - (b.priority ?? 100))
  }, [commentRulesQuery.data, messengerRulesQuery.data])

  const conflictKeys = useMemo(() => {
    const seen = new Map()
    const dup = new Set()
    for (const r of combinedRules) {
      if (!r.is_enabled) continue
      const key = `${r.channel}|${r.facebook_page_id || 'all'}|${r.fb_post_id || 'all'}|${String(r.keyword || '').trim().toLowerCase()}`
      if (!key.endsWith('|')) {
        if (seen.has(key)) {
          dup.add(seen.get(key))
          dup.add(r.id)
        } else {
          seen.set(key, r.id)
        }
      }
    }
    return dup
  }, [combinedRules])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return combinedRules.filter((r) => {
      if (channelFilter !== 'all' && r.channel !== channelFilter) return false
      if (!q) return true
      return (
        String(r.name || '').toLowerCase().includes(q) ||
        String(r.keyword || '').toLowerCase().includes(q) ||
        String(r.reply_text || '').toLowerCase().includes(q) ||
        String(r.private_reply_text || '').toLowerCase().includes(q)
      )
    })
  }, [combinedRules, channelFilter, search])

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'reply-rules'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'messenger-rules'] })
  }

  const saveMutation = useMutation({
    mutationFn: ({ channel, id, payload }) => {
      if (channel === 'comment') {
        return id ? automationApi.updateRule(id, payload) : automationApi.createRule(payload)
      }
      return id ? messengerApi.updateRule(id, payload) : messengerApi.createRule(payload)
    },
    onSuccess: () => {
      setModalOpen(false)
      setEditingRule(null)
      setForm(EMPTY_FORM)
      setFormError('')
      setNotice(editingRule ? 'Rule updated.' : 'Automation rule created.')
      invalidateAll()
    },
    onError: (err) => setFormError(formatApiError(err, 'Unable to save automation rule.')),
  })

  const toggleMutation = useMutation({
    mutationFn: (row) =>
      row.channel === 'comment'
        ? automationApi.updateRule(row.id, { is_enabled: !row.is_enabled })
        : messengerApi.updateRule(row.id, { is_enabled: !row.is_enabled }),
    onSuccess: () => {
      setActionError('')
      invalidateAll()
    },
    onError: (err) => setActionError(formatApiError(err, 'Unable to toggle rule.')),
  })

  const deleteMutation = useMutation({
    mutationFn: (row) =>
      row.channel === 'comment'
        ? automationApi.deleteRule(row.id)
        : messengerApi.deleteRule(row.id),
    onSuccess: () => {
      setDeleteTarget(null)
      setActionError('')
      setNotice('Rule deleted.')
      invalidateAll()
    },
    onError: (err) => setActionError(formatApiError(err, 'Unable to delete rule.')),
  })

  function openCreate() {
    setEditingRule(null)
    setForm(EMPTY_FORM)
    setFormError('')
    setModalOpen(true)
  }

  function openEdit(row) {
    setEditingRule(row)
    setForm({
      channel: row.channel,
      name: row.name || '',
      facebook_page_id: row.facebook_page_id || '',
      keyword: row.keyword || '',
      match_type: row.match_type || (row.channel === 'comment' ? 'keyword' : 'contains'),
      action_type: row.action_type || 'comment_reply',
      fb_post_id: row.fb_post_id || '',
      reply_text: row.reply_text || '',
      private_reply_text: row.private_reply_text || '',
      priority: row.priority ?? 100,
    })
    setFormError('')
    setModalOpen(true)
  }

  function handleSave(e) {
    e.preventDefault()
    if (!form.name.trim()) {
      setFormError('Rule name is required.')
      return
    }
    if (form.channel === 'comment') {
      if (form.action_type === 'private_reply' && !form.private_reply_text.trim()) {
        setFormError('Inbox DM message is required for Comment-to-DM rules.')
        return
      }
      if (form.action_type !== 'private_reply' && !form.reply_text.trim()) {
        setFormError('Public reply text is required.')
        return
      }
      saveMutation.mutate({
        channel: 'comment',
        id: editingRule?.id,
        payload: {
          name: form.name.trim(),
          facebook_page_id: form.facebook_page_id || null,
          fb_post_id: form.fb_post_id.trim() || null,
          match_type: form.match_type,
          keyword: form.keyword.trim() || '*',
          action_type: form.action_type,
          reply_text: form.reply_text.trim(),
          private_reply_text: form.private_reply_text.trim() || null,
          priority: Number(form.priority) || 100,
        },
      })
    } else {
      if (!form.keyword.trim() || !form.reply_text.trim()) {
        setFormError('Keyword and reply text are required for Messenger rules.')
        return
      }
      saveMutation.mutate({
        channel: 'messenger',
        id: editingRule?.id,
        payload: {
          name: form.name.trim(),
          facebook_page_id: form.facebook_page_id || null,
          keyword: form.keyword.trim(),
          match_type: form.match_type === 'exact' ? 'exact' : 'contains',
          reply_text: form.reply_text.trim(),
          priority: Number(form.priority) || 100,
        },
      })
    }
  }

  const ruleHistoryLogs = useMemo(() => {
    if (!historyRule) return []
    const items = logsQuery.data?.items || []
    return items.filter(
      (l) =>
        String(l.rule_used || '').toLowerCase() === String(historyRule.name || '').toLowerCase() &&
        l.platform === historyRule.channel,
    )
  }, [historyRule, logsQuery.data])

  const loading = commentRulesQuery.isLoading || messengerRulesQuery.isLoading

  return (
    <div className="space-y-5">
      <PageHeader
        title="Automation Rules"
        subtitle="Unified database-backed Comment, Comment-to-DM, and Messenger keyword rules."
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={invalidateAll}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Refresh
            </button>
            <button
              type="button"
              onClick={openCreate}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Create Rule
            </button>
          </div>
        }
      />

      {conflictKeys.size > 0 && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Duplicate active keyword detected on the same Page &amp; channel — the lower priority number runs first.</span>
        </div>
      )}

      {actionError && (
        <div role="alert" className="rounded-xl px-4 py-3 text-xs font-medium" style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}>
          {actionError}
        </div>
      )}

      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium" style={{ backgroundColor: 'var(--bg-subtle)', borderColor: 'var(--border-strong)', color: 'var(--text-primary)' }}>
          <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{notice}</span>
        </div>
      )}

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search rules or keywords..." className="min-w-[200px] flex-1" />
        <FilterDropdown
          value={channelFilter}
          onChange={setChannelFilter}
          ariaLabel="Filter by channel"
          options={[
            { value: 'all', label: 'All Channels' },
            { value: 'comment', label: 'Comments / Comment-to-DM' },
            { value: 'messenger', label: 'Messenger' },
          ]}
        />
      </div>

      {loading ? (
        <TableSkeleton rows={4} columns={5} />
      ) : (
        <DataTable
          rows={filtered}
          emptyIcon={Zap}
          emptyTitle="No automation rules yet"
          emptyDescription="Create Comment, Comment-to-DM, or Messenger rules to automate customer replies."
          columns={[
            {
              key: 'name',
              label: 'Rule',
              render: (row) => (
                <div className="space-y-0.5">
                  <div className="flex items-center gap-1.5">
                    <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{row.name}</p>
                    {conflictKeys.has(row.id) && (
                      <AlertTriangle className="h-3.5 w-3.5" style={{ color: 'var(--text-secondary)' }} aria-label="Duplicate keyword conflict" />
                    )}
                  </div>
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    {row.match_type}: <strong>{row.keyword}</strong>
                    {row.channel === 'comment' && row.action_type && row.action_type !== 'comment_reply'
                      ? ` · ${row.action_type === 'private_reply' ? 'Comment→DM' : 'Reply + DM'}`
                      : ''}
                  </p>
                </div>
              ),
            },
            { key: 'channel', label: 'Channel', className: 'capitalize' },
            {
              key: 'page',
              label: 'Page',
              render: (row) => (row.facebook_page_id ? pageNameById[String(row.facebook_page_id)] || 'Page' : 'All Pages'),
            },
            { key: 'priority', label: 'Priority', className: 'tabular-nums' },
            {
              key: 'status',
              label: 'Status',
              render: (row) => (
                <button type="button" onClick={() => toggleMutation.mutate(row)} className="cursor-pointer">
                  <StatusBadge status={row.is_enabled ? 'connected' : 'disconnected'} label={row.is_enabled ? 'Active' : 'Paused'} />
                </button>
              ),
            },
            {
              key: 'actions',
              label: 'Actions',
              render: (row) => (
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setHistoryRule(row)}
                    className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                  >
                    <History className="h-3 w-3" aria-hidden="true" />
                    Logs
                  </button>
                  <button
                    type="button"
                    onClick={() => openEdit(row)}
                    aria-label="Edit rule"
                    className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                  >
                    <Edit2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(row)}
                    aria-label="Delete rule"
                    className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              ),
            },
          ]}
        />
      )}

      <Modal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false)
          setEditingRule(null)
          setFormError('')
        }}
        title={editingRule ? 'Edit Automation Rule' : 'Create Automation Rule'}
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSave} className="space-y-3 text-xs">
          {formError && (
            <div role="alert" className="rounded-lg px-3 py-2 text-[11px]" style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}>
              {formError}
            </div>
          )}
          <input
            type="text"
            required
            value={form.name}
            onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            placeholder="Rule name"
            className="mj-input w-full rounded-lg px-3 py-2 text-xs"
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FilterDropdown
              value={form.channel}
              onChange={(val) => !editingRule && setForm((f) => ({ ...f, channel: val }))}
              ariaLabel="Rule channel"
              className="w-full"
              options={[
                { value: 'comment', label: 'Comment / Comment-to-DM' },
                { value: 'messenger', label: 'Messenger' },
              ]}
            />
            <FilterDropdown
              value={form.facebook_page_id}
              onChange={(val) => setForm((f) => ({ ...f, facebook_page_id: val }))}
              ariaLabel="Target page"
              className="w-full"
              options={[
                { value: '', label: 'All Connected Pages' },
                ...pages.map((p) => ({ value: String(p.id), label: p.name })),
              ]}
            />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              type="text"
              value={form.keyword}
              onChange={(e) => setForm((f) => ({ ...f, keyword: e.target.value }))}
              placeholder={form.channel === 'comment' ? 'Keyword(s) or * for any' : 'Keyword'}
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
            <input
              type="number"
              min={1}
              max={9999}
              value={form.priority}
              onChange={(e) => setForm((f) => ({ ...f, priority: e.target.value }))}
              placeholder="Priority (lower = first)"
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>
          {form.channel === 'comment' && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FilterDropdown
                value={form.action_type}
                onChange={(val) => setForm((f) => ({ ...f, action_type: val }))}
                ariaLabel="Comment action type"
                className="w-full"
                options={[
                  { value: 'comment_reply', label: 'Public Comment Reply' },
                  { value: 'private_reply', label: 'Comment → Inbox DM' },
                  { value: 'both', label: 'Both (Reply + Inbox DM)' },
                ]}
              />
              <input
                type="text"
                value={form.fb_post_id}
                onChange={(e) => setForm((f) => ({ ...f, fb_post_id: e.target.value }))}
                placeholder="Specific Post ID (optional)"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
          )}
          {(form.channel === 'messenger' || form.action_type !== 'private_reply') && (
            <textarea
              rows={2}
              value={form.reply_text}
              onChange={(e) => setForm((f) => ({ ...f, reply_text: e.target.value }))}
              placeholder="Public comment / Messenger reply text..."
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          )}
          {form.channel === 'comment' && form.action_type !== 'comment_reply' && (
            <textarea
              rows={2}
              value={form.private_reply_text}
              onChange={(e) => setForm((f) => ({ ...f, private_reply_text: e.target.value }))}
              placeholder="Private Inbox DM message (subject to Meta 7-day private reply rule)..."
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          )}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setModalOpen(false)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button type="submit" disabled={saveMutation.isPending} className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50">
              {saveMutation.isPending ? 'Saving...' : editingRule ? 'Save Changes' : 'Create Rule'}
            </button>
          </div>
        </form>
      </Modal>

      <DetailsDrawer
        open={Boolean(historyRule)}
        onClose={() => setHistoryRule(null)}
        title={historyRule?.name || 'Execution History'}
        subtitle={historyRule ? `Channel: ${historyRule.channel} · Priority: ${historyRule.priority}` : ''}
      >
        <div className="space-y-3 text-xs">
          {logsQuery.isLoading ? (
            <p style={{ color: 'var(--text-muted)' }}>Loading execution history...</p>
          ) : ruleHistoryLogs.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>No logged executions for this rule yet.</p>
          ) : (
            ruleHistoryLogs.map((log) => (
              <div key={log.id} className="mj-surface-subtle space-y-1 rounded-lg p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                    {log.customer_name || 'Customer'}
                  </span>
                  <StatusBadge status={log.status} />
                </div>
                <p style={{ color: 'var(--text-secondary)' }}>{log.generated_reply || log.error_message || '—'}</p>
              </div>
            ))
          )}
        </div>
      </DetailsDrawer>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Automation Rule?"
        description={`Delete "${deleteTarget?.name || 'this rule'}" permanently?`}
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget)}
      />
    </div>
  )
}
