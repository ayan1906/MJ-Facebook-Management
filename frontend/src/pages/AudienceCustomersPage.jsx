import { useMemo, useState } from 'react'
import { Users } from 'lucide-react'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import DetailsDrawer from '../components/DetailsDrawer'
import FilterDropdown from '../components/FilterDropdown'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { DEMO_CUSTOMERS } from '../data/saasDemoData'

export default function AudienceCustomersPage() {
  const [customers, setCustomers] = useState(DEMO_CUSTOMERS)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(null)

  const selected = customers.find((c) => c.id === selectedId) || null

  const filtered = useMemo(
    () =>
      customers.filter((c) => {
        if (statusFilter !== 'all' && c.leadStatus !== statusFilter) return false
        const q = search.trim().toLowerCase()
        if (!q) return true
        return (
          c.name.toLowerCase().includes(q) ||
          c.pageName.toLowerCase().includes(q) ||
          c.tags.some((t) => t.toLowerCase().includes(q))
        )
      }),
    [customers, search, statusFilter],
  )

  function updateNotes(id, notes) {
    setCustomers((prev) => prev.map((c) => (c.id === id ? { ...c, notes } : c)))
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Audience & Customers"
        subtitle="Manage Facebook leads, tags, notes, and conversation context."
        action={<DemoDataBadge />}
      />

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search customers, pages, or tags..." className="min-w-[220px] flex-1" />
        <FilterDropdown
          value={statusFilter}
          onChange={setStatusFilter}
          ariaLabel="Filter by lead status"
          options={[
            { value: 'all', label: 'All Lead Statuses' },
            { value: 'new', label: 'New' },
            { value: 'qualified', label: 'Qualified' },
            { value: 'pending', label: 'Pending' },
            { value: 'converted', label: 'Converted' },
          ]}
        />
      </div>

      <DataTable
        rows={filtered}
        onRowClick={(row) => setSelectedId(row.id)}
        emptyIcon={Users}
        emptyTitle="No customers matched"
        emptyDescription="Adjust your search or status filter."
        columns={[
          {
            key: 'name',
            label: 'Customer',
            render: (row) => (
              <div className="flex items-center gap-2.5">
                <div
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[11px] font-bold"
                  style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-primary)', border: '1px solid var(--border-subtle)' }}
                >
                  {row.name.split(' ').map((w) => w[0]).join('').slice(0, 2)}
                </div>
                <div>
                  <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{row.name}</p>
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{row.pageName}</p>
                </div>
              </div>
            ),
          },
          { key: 'email', label: 'Contact', render: (row) => <div><p>{row.email}</p><p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{row.phone}</p></div> },
          {
            key: 'tags',
            label: 'Tags',
            render: (row) => (
              <div className="flex flex-wrap gap-1">
                {row.tags.map((t) => (
                  <span key={t} className="rounded border px-1.5 py-0.5 text-[10px]" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)', color: 'var(--text-secondary)' }}>
                    {t}
                  </span>
                ))}
              </div>
            ),
          },
          {
            key: 'leadStatus',
            label: 'Status',
            render: (row) => (
              <StatusBadge
                status={row.leadStatus === 'converted' || row.leadStatus === 'qualified' ? 'connected' : 'pending'}
                label={row.leadStatus}
              />
            ),
          },
          { key: 'assignedTo', label: 'Assigned To' },
          { key: 'lastInteraction', label: 'Last Seen', className: 'whitespace-nowrap' },
        ]}
      />

      <DetailsDrawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        title={selected?.name || 'Customer Details'}
        subtitle={selected ? `${selected.handle} · ${selected.pageName}` : ''}
      >
        {selected && (
          <div className="space-y-5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <DemoDataBadge />
              <StatusBadge
                status={selected.leadStatus === 'converted' ? 'connected' : 'pending'}
                label={selected.leadStatus}
              />
            </div>

            <div className="mj-surface-subtle space-y-1.5 rounded-xl p-3">
              <p><strong>Email:</strong> {selected.email}</p>
              <p><strong>Phone:</strong> {selected.phone}</p>
              <p><strong>Assigned:</strong> {selected.assignedTo}</p>
              <p><strong>Last interaction:</strong> {selected.lastInteraction}</p>
            </div>

            <div className="space-y-1.5">
              <label className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Internal Notes (local demo)
              </label>
              <textarea
                rows={3}
                value={selected.notes}
                onChange={(e) => updateNotes(selected.id, e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div className="space-y-2">
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Recent Interaction Preview
              </p>
              {selected.history.map((h) => (
                <div key={h.id} className="mj-surface-subtle rounded-lg p-3 space-y-1">
                  <div className="flex justify-between text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    <span>{h.channel}</span>
                    <span>{h.time}</span>
                  </div>
                  <p style={{ color: 'var(--text-primary)' }}>{h.text}</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </DetailsDrawer>
    </div>
  )
}
