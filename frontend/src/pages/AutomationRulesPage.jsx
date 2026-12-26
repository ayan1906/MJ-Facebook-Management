import { useMemo, useState } from 'react'
import { History, Plus, Trash2, Zap } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import DetailsDrawer from '../components/DetailsDrawer'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { DEMO_AUTOMATION_RULES, DEMO_PAGES } from '../data/saasDemoData'

const EMPTY_FORM = {
  name: '',
  trigger: 'keyword',
  keyword: '',
  channel: 'Both',
  pageName: 'All Demo Pages',
  action: '',
  priority: 100,
}

export default function AutomationRulesPage() {
  const [rules, setRules] = useState(DEMO_AUTOMATION_RULES)
  const [search, setSearch] = useState('')
  const [channelFilter, setChannelFilter] = useState('all')
  const [createOpen, setCreateOpen] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [historyRule, setHistoryRule] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)

  const filtered = useMemo(
    () =>
      rules.filter((r) => {
        if (channelFilter !== 'all' && r.channel !== channelFilter) return false
        const q = search.trim().toLowerCase()
        if (!q) return true
        return (
          r.name.toLowerCase().includes(q) ||
          r.keyword.toLowerCase().includes(q) ||
          r.action.toLowerCase().includes(q)
        )
      }),
    [rules, search, channelFilter],
  )

  function handleCreate() {
    if (!form.name.trim() || !form.keyword.trim() || !form.action.trim()) return
    setRules((prev) => [
      {
        id: `ar-${Date.now()}`,
        ...form,
        priority: Number(form.priority) || 100,
        enabled: true,
        runs: 0,
        lastRun: 'Never',
      },
      ...prev,
    ])
    setForm(EMPTY_FORM)
    setCreateOpen(false)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Automation Rules"
        subtitle="Manage multi-channel trigger and reply workflows (demo preview)."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge />
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Create Rule</span>
            </button>
          </div>
        }
      />

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search rules or keywords..." className="min-w-[200px] flex-1" />
        <FilterDropdown
          value={channelFilter}
          onChange={setChannelFilter}
          ariaLabel="Filter by channel"
          options={[
            { value: 'all', label: 'All Channels' },
            { value: 'Both', label: 'Both' },
            { value: 'Comments', label: 'Comments' },
            { value: 'Messenger', label: 'Messenger' },
          ]}
        />
      </div>

      <DataTable
        rows={filtered}
        emptyIcon={Zap}
        emptyTitle="No automation rules found"
        emptyDescription="Create a rule to automate demo workflows."
        columns={[
          {
            key: 'name',
            label: 'Rule',
            render: (row) => (
              <div className="space-y-0.5">
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{row.name}</p>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {row.trigger}: <strong>{row.keyword}</strong>
                </p>
              </div>
            ),
          },
          { key: 'channel', label: 'Channel' },
          { key: 'pageName', label: 'Page' },
          { key: 'priority', label: 'Priority' },
          {
            key: 'status',
            label: 'Status',
            render: (row) => (
              <button
                type="button"
                onClick={() =>
                  setRules((prev) =>
                    prev.map((r) => (r.id === row.id ? { ...r, enabled: !r.enabled } : r)),
                  )
                }
                className="cursor-pointer"
              >
                <StatusBadge status={row.enabled ? 'connected' : 'disconnected'} label={row.enabled ? 'Active' : 'Paused'} />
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
                  <History className="h-3 w-3" />
                  Runs ({row.runs})
                </button>
                <button
                  type="button"
                  onClick={() => setDeleteTarget(row)}
                  className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ),
          },
        ]}
      />

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Automation Rule (Demo)"
        footer={
          <>
            <button type="button" onClick={() => setCreateOpen(false)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button type="button" onClick={handleCreate} className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Create Rule
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <input type="text" value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="Rule name" className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
          <div className="grid grid-cols-2 gap-3">
            <select value={form.trigger} onChange={(e) => setForm((f) => ({ ...f, trigger: e.target.value }))} className="mj-input rounded-lg px-3 py-2 text-sm">
              <option value="keyword">Keyword</option>
              <option value="postback">Postback</option>
              <option value="comment">Comment</option>
            </select>
            <select value={form.channel} onChange={(e) => setForm((f) => ({ ...f, channel: e.target.value }))} className="mj-input rounded-lg px-3 py-2 text-sm">
              <option value="Both">Both</option>
              <option value="Comments">Comments</option>
              <option value="Messenger">Messenger</option>
            </select>
          </div>
          <input type="text" value={form.keyword} onChange={(e) => setForm((f) => ({ ...f, keyword: e.target.value }))} placeholder="Keywords or payload" className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
          <select value={form.pageName} onChange={(e) => setForm((f) => ({ ...f, pageName: e.target.value }))} className="mj-input w-full rounded-lg px-3 py-2 text-sm">
            <option value="All Demo Pages">All Demo Pages</option>
            {DEMO_PAGES.map((p) => (
              <option key={p.id} value={p.name}>{p.name}</option>
            ))}
          </select>
          <textarea rows={2} value={form.action} onChange={(e) => setForm((f) => ({ ...f, action: e.target.value }))} placeholder="Reply action description..." className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
        </div>
      </Modal>

      <DetailsDrawer
        open={Boolean(historyRule)}
        onClose={() => setHistoryRule(null)}
        title={historyRule?.name || 'Execution History'}
        subtitle={`Last run: ${historyRule?.lastRun || '—'} · ${historyRule?.runs || 0} demo runs`}
      >
        <div className="space-y-3 text-xs">
          <DemoDataBadge label="DEMO HISTORY" />
          <div className="mj-surface-subtle rounded-lg p-3">
            <p className="font-medium" style={{ color: 'var(--text-primary)' }}>Action</p>
            <p className="mt-1" style={{ color: 'var(--text-secondary)' }}>{historyRule?.action}</p>
          </div>
          <p style={{ color: 'var(--text-muted)' }}>
            Real automation execution history is recorded in Reply History.
          </p>
        </div>
      </DetailsDrawer>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Rule?"
        description={`Remove "${deleteTarget?.name}" from this local demo preview?`}
        confirmLabel="Delete"
        onConfirm={() => setRules((prev) => prev.filter((r) => r.id !== deleteTarget.id))}
      />
    </div>
  )
}
