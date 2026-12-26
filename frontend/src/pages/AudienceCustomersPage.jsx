import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  Mail,
  MapPin,
  Phone,
  RefreshCw,
  Trash2,
  Users,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DetailsDrawer from '../components/DetailsDrawer'
import FilterDropdown from '../components/FilterDropdown'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { customersApi } from '../services/customersApi'
import { pagesApi } from '../services/pagesApi'

const PAGE_SIZE = 25

function formatDateTime(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function AudienceCustomersPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [selectedPage, setSelectedPage] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [channelFilter, setChannelFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [pageNum, setPageNum] = useState(1)
  const [selectedId, setSelectedId] = useState(null)
  const [editDraft, setEditDraft] = useState(null)
  const [copiedKey, setCopiedKey] = useState('')
  const [feedback, setFeedback] = useState(null)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const [exporting, setExporting] = useState(false)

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
    ...(channelFilter !== 'all' ? { channel: channelFilter } : {}),
    ...(search.trim() ? { search: search.trim() } : {}),
  }

  const customersQuery = useQuery({
    queryKey: ['customer', user?.id, 'customers', queryParams],
    queryFn: ({ signal }) => customersApi.listCustomers(queryParams, { signal }),
    enabled: Boolean(user?.id),
    staleTime: 5_000,
    refetchInterval: 5_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => customersApi.updateCustomer(id, payload),
    onSuccess: () => {
      setEditDraft(null)
      setFeedback({ type: 'success', text: 'Customer contact updated.' })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'customers'] })
    },
    onError: (err) => {
      setFeedback({
        type: 'error',
        text: err?.response?.data?.detail || 'Failed to update customer contact.',
      })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => customersApi.deleteCustomer(id),
    onSuccess: () => {
      setSelectedId(null)
      setEditDraft(null)
      setFeedback({ type: 'success', text: 'Customer contact deleted.' })
      queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'customers'] })
    },
    onError: (err) => {
      setFeedback({
        type: 'error',
        text: err?.response?.data?.detail || 'Failed to delete customer contact.',
      })
    },
  })

  const pages = pagesQuery.data?.items || []
  const items = customersQuery.data?.items || []
  const total = customersQuery.data?.total || 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const selected = items.find((c) => c.id === selectedId) || null

  function openContact(row) {
    setSelectedId(row.id)
    setEditDraft({
      customer_name: row.customer_name || '',
      phone: row.phone || '',
      email: row.email || '',
      address: row.address || '',
      lead_status: row.lead_status || 'new',
      notes: row.notes || '',
    })
    setFeedback(null)
  }

  async function handleCopy(value, key) {
    if (!value) return
    try {
      await navigator.clipboard.writeText(value)
      setCopiedKey(key)
      setTimeout(() => setCopiedKey(''), 1500)
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  }

  async function handleExportCsv() {
    if (exporting) return
    setExporting(true)
    try {
      const blob = await customersApi.exportCsv({
        ...(selectedPage !== 'all' ? { page_id: selectedPage } : {}),
        ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
        ...(channelFilter !== 'all' ? { channel: channelFilter } : {}),
      })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'mj-customers.csv'
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch {
      setFeedback({ type: 'error', text: 'Failed to export CSV.' })
    } finally {
      setExporting(false)
    }
  }

  const columns = [
    {
      key: 'customer_name',
      label: 'Customer',
      render: (row) => (
        <div className="min-w-0">
          <p className="font-medium truncate" style={{ color: 'var(--text-primary)' }}>
            {row.customer_name}
          </p>
          <p className="text-[11px] truncate" style={{ color: 'var(--text-muted)' }}>
            {row.page_name || 'Facebook Page'} · {row.source_channel === 'comment' ? 'Comment' : 'Messenger'}
          </p>
        </div>
      ),
    },
    {
      key: 'phone',
      label: 'Phone',
      render: (row) =>
        row.phone ? (
          <div className="flex items-center gap-1.5">
            <span className="font-mono text-xs" style={{ color: 'var(--text-primary)' }}>
              {row.phone}
            </span>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                handleCopy(row.phone, `phone-${row.id}`)
              }}
              aria-label="Copy phone number"
              className="rounded p-1 cursor-pointer hover:opacity-80"
              style={{ color: 'var(--text-muted)' }}
            >
              {copiedKey === `phone-${row.id}` ? (
                <Check className="h-3 w-3" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
            </button>
          </div>
        ) : (
          <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
            —
          </span>
        ),
    },
    {
      key: 'email',
      label: 'Email',
      render: (row) =>
        row.email ? (
          <div className="flex items-center gap-1.5">
            <span className="max-w-[180px] truncate text-xs" style={{ color: 'var(--text-secondary)' }}>
              {row.email}
            </span>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                handleCopy(row.email, `email-${row.id}`)
              }}
              aria-label="Copy email"
              className="rounded p-1 cursor-pointer hover:opacity-80"
              style={{ color: 'var(--text-muted)' }}
            >
              {copiedKey === `email-${row.id}` ? (
                <Check className="h-3 w-3" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
            </button>
          </div>
        ) : (
          <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
            —
          </span>
        ),
    },
    {
      key: 'lead_status',
      label: 'Status',
      render: (row) => (
        <StatusBadge
          status={row.lead_status === 'converted' ? 'connected' : row.lead_status === 'qualified' ? 'auto' : 'pending'}
          label={row.lead_status ? row.lead_status.charAt(0).toUpperCase() + row.lead_status.slice(1) : 'New'}
        />
      ),
    },
    {
      key: 'last_contacted_at',
      label: 'Last Contacted',
      render: (row) => (
        <span className="whitespace-nowrap text-xs" style={{ color: 'var(--text-muted)' }}>
          {formatDateTime(row.last_contacted_at || row.updated_at)}
        </span>
      ),
    },
  ]

  return (
    <div className="space-y-5">
      <PageHeader
        title="Audience & Customers"
        subtitle="Automatically captured phone numbers, emails, and delivery addresses from Messenger and Comments."
        action={
          <div className="flex items-center gap-2">
            <StatusBadge
              status={customersQuery.isError ? 'failed' : 'connected'}
              label={customersQuery.isError ? 'Reconnecting' : 'Live · 5s'}
            />
            <button
              type="button"
              disabled={exporting || total === 0}
              onClick={handleExportCsv}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" />
              <span>{exporting ? 'Exporting...' : 'Export CSV'}</span>
            </button>
            <button
              type="button"
              disabled={customersQuery.isFetching}
              onClick={() => customersQuery.refetch()}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${customersQuery.isFetching ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
          </div>
        }
      />

      {feedback && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs font-medium"
          style={
            feedback.type === 'error'
              ? {
                  backgroundColor: 'var(--bg-offwhite)',
                  color: 'var(--text-on-offwhite)',
                  borderColor: 'var(--border-strong)',
                }
              : {
                  backgroundColor: 'var(--bg-subtle)',
                  color: 'var(--text-primary)',
                  borderColor: 'var(--border-strong)',
                }
          }
        >
          <div className="flex items-center gap-2">
            {feedback.type === 'error' ? (
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            ) : (
              <Check className="h-3.5 w-3.5 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="rounded border border-current px-2 py-0.5 text-[10px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput
          value={search}
          onChange={(val) => {
            setSearch(val)
            setPageNum(1)
          }}
          placeholder="Search name, phone, email, address, or notes..."
          className="min-w-[220px] flex-1"
        />
        <FilterDropdown
          value={selectedPage}
          onChange={(val) => {
            setSelectedPage(val)
            setPageNum(1)
          }}
          ariaLabel="Filter by Facebook page"
          options={[
            { value: 'all', label: 'All Facebook Pages' },
            ...pages.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
        <FilterDropdown
          value={channelFilter}
          onChange={(val) => {
            setChannelFilter(val)
            setPageNum(1)
          }}
          ariaLabel="Filter by channel"
          options={[
            { value: 'all', label: 'All Channels' },
            { value: 'messenger', label: 'Messenger' },
            { value: 'comment', label: 'Comments' },
          ]}
        />
        <FilterDropdown
          value={statusFilter}
          onChange={(val) => {
            setStatusFilter(val)
            setPageNum(1)
          }}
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

      {customersQuery.isLoading && !customersQuery.data ? (
        <TableSkeleton rows={5} columns={5} />
      ) : customersQuery.isError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load customer contacts right now.
          </p>
          <button
            type="button"
            onClick={() => customersQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : (
        <>
          <DataTable
            columns={columns}
            rows={items}
            onRowClick={openContact}
            emptyIcon={Users}
            emptyTitle="No customer contacts captured yet"
            emptyDescription="When customers share a phone number, email, or labeled address in Messenger or Facebook comments, it saves here automatically."
          />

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
        </>
      )}

      <DetailsDrawer
        open={Boolean(selected && editDraft)}
        onClose={() => {
          setSelectedId(null)
          setEditDraft(null)
        }}
        title={selected?.customer_name || 'Customer'}
        subtitle={
          selected
            ? `${selected.page_name || 'Facebook Page'} · Captured from ${selected.source_channel}`
            : ''
        }
      >
        {selected && editDraft && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (updateMutation.isPending) return
              updateMutation.mutate({ id: selected.id, payload: editDraft })
            }}
            className="space-y-4 text-xs"
          >
            <div>
              <label className="mb-1 flex items-center gap-1.5 font-medium" style={{ color: 'var(--text-secondary)' }}>
                <Phone className="h-3.5 w-3.5" />
                <span>Phone Number</span>
              </label>
              <input
                type="text"
                value={editDraft.phone}
                onChange={(e) => setEditDraft((d) => ({ ...d, phone: e.target.value }))}
                placeholder="01XXXXXXXXX"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs font-mono"
              />
            </div>

            <div>
              <label className="mb-1 flex items-center gap-1.5 font-medium" style={{ color: 'var(--text-secondary)' }}>
                <Mail className="h-3.5 w-3.5" />
                <span>Email</span>
              </label>
              <input
                type="email"
                value={editDraft.email}
                onChange={(e) => setEditDraft((d) => ({ ...d, email: e.target.value }))}
                placeholder="customer@example.com"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label className="mb-1 flex items-center gap-1.5 font-medium" style={{ color: 'var(--text-secondary)' }}>
                <MapPin className="h-3.5 w-3.5" />
                <span>Address / Delivery Info</span>
              </label>
              <textarea
                rows={2}
                value={editDraft.address}
                onChange={(e) => setEditDraft((d) => ({ ...d, address: e.target.value }))}
                placeholder="Customer address..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Lead Status
              </label>
              <select
                value={editDraft.lead_status}
                onChange={(e) => setEditDraft((d) => ({ ...d, lead_status: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                <option value="new">New</option>
                <option value="qualified">Qualified</option>
                <option value="pending">Pending</option>
                <option value="converted">Converted</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Internal Notes
              </label>
              <textarea
                rows={3}
                value={editDraft.notes}
                onChange={(e) => setEditDraft((d) => ({ ...d, notes: e.target.value }))}
                placeholder="Order notes, follow-up reminders..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div className="flex items-center justify-between gap-2 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
              <button
                type="button"
                disabled={deleteMutation.isPending}
                onClick={() => setConfirmDeleteOpen(true)}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Delete</span>
              </button>
              <button
                type="submit"
                disabled={updateMutation.isPending}
                className="mj-btn-primary rounded-lg px-4 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                {updateMutation.isPending ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        )}
      </DetailsDrawer>

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => setConfirmDeleteOpen(false)}
        onConfirm={() => selected && deleteMutation.mutate(selected.id)}
        title="Delete customer contact?"
        description="This permanently removes this captured contact from your workspace. Existing Messenger messages and comments remain intact."
        confirmLabel="Delete"
        cancelLabel="Cancel"
      />
    </div>
  )
}
