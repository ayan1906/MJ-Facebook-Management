import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CalendarClock,
  Check,
  Clock,
  Eye,
  Gift,
  RefreshCw,
  Repeat,
  Search,
  ShieldAlert,
  Users,
  XCircle,
} from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import Modal from '../../components/Modal'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

const DURATION_OPTIONS = [
  { key: '1m', label: '1 Month', months: 1 },
  { key: '3m', label: '3 Months', months: 3 },
  { key: '6m', label: '6 Months', months: 6 },
  { key: '12m', label: '12 Months', months: 12 },
  { key: 'custom', label: 'Custom Expiry Date', months: null },
  { key: 'no_expiry', label: 'No Expiry', months: null },
]

const EXTEND_MONTHS = [
  { label: '1 Month', value: 1 },
  { label: '3 Months', value: 3 },
  { label: '6 Months', value: 6 },
  { label: '12 Months', value: 12 },
]

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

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

function formatLimit(val) {
  if (val === -1) return 'Unlimited'
  if (val === 0) return 'Not included'
  if (val === undefined || val === null) return '—'
  return Number(val).toLocaleString()
}

function statusBadgeType(status) {
  if (status === 'active') return 'connected'
  if (status === 'pending') return 'pending'
  if (status === 'revoked' || status === 'expired' || status === 'cancelled') return 'failed'
  return 'neutral'
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return fallback
}

function addMonthsPreview(months) {
  const d = new Date()
  const target = new Date(d.getTime())
  const day = target.getDate()
  target.setMonth(target.getMonth() + months)
  if (target.getDate() !== day) {
    target.setDate(0)
  }
  return target.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

function formatDateOnly(dateStr) {
  if (!dateStr) return '—'
  const parts = String(dateStr).split('-').map(Number)
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return formatDate(dateStr)
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], 12, 0, 0))
  return dt.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

function addMonthsFromDatePreview(isoOrDate, months) {
  const base = isoOrDate ? new Date(isoOrDate) : new Date()
  if (Number.isNaN(base.getTime())) return '—'
  const ref = base > new Date() ? base : new Date()
  const target = new Date(ref.getTime())
  const day = target.getDate()
  target.setMonth(target.getMonth() + months)
  if (target.getDate() !== day) {
    target.setDate(0)
  }
  return target.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

function describeDuration(durationKey, customDate) {
  if (durationKey === 'no_expiry') return 'No expiry (remains active until changed or revoked)'
  if (durationKey === 'custom') {
    return customDate ? `Custom expiry: ${formatDateOnly(customDate)} (UTC end of day)` : 'Custom expiry date'
  }
  const opt = DURATION_OPTIONS.find((d) => d.key === durationKey)
  if (!opt || !opt.months) return '1 Month'
  return `${opt.label} (est. expires ${addMonthsPreview(opt.months)})`
}

function formatEventLabel(eventType) {
  const map = {
    admin_complimentary_activation: 'Complimentary plan granted',
    admin_complimentary_revoked: 'Complimentary access revoked',
    admin_subscription_extended: 'Subscription extended',
    admin_subscription_custom_expiry: 'Expiry updated',
    subscription_expired: 'Subscription expired',
  }
  return map[eventType] || String(eventType || '').replaceAll('_', ' ')
}

export default function AdminComplimentaryPlansPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  // Notices
  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  // History filters & pagination
  const [historySearch, setHistorySearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [planFilter, setPlanFilter] = useState('all')
  const [page, setPage] = useState(1)
  const pageSize = 20

  // Grant / Change Plan modal state
  const [grantOpen, setGrantOpen] = useState(false)
  const [grantMode, setGrantMode] = useState('grant') // 'grant' | 'change'
  const [grantStep, setGrantStep] = useState('form') // 'form' | 'confirm'
  const [customerSearch, setCustomerSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [selectedCustomer, setSelectedCustomer] = useState(null)
  const [selectedPlanId, setSelectedPlanId] = useState('')
  const [durationKey, setDurationKey] = useState('1m')
  const [customExpiryDate, setCustomExpiryDate] = useState('')
  const [grantReason, setGrantReason] = useState('')
  const [grantNote, setGrantNote] = useState('')
  const [grantError, setGrantError] = useState('')

  // Details modal
  const [detailId, setDetailId] = useState(null)

  // Extend modal
  const [extendTarget, setExtendTarget] = useState(null)
  const [extendMonths, setExtendMonths] = useState(1)
  const [extendReason, setExtendReason] = useState('')
  const [extendNote, setExtendNote] = useState('')
  const [extendError, setExtendError] = useState('')

  // Revoke modal
  const [revokeTarget, setRevokeTarget] = useState(null)
  const [revokeReason, setRevokeReason] = useState('')
  const [revokeNote, setRevokeNote] = useState('')
  const [revokeConfirmed, setRevokeConfirmed] = useState(false)
  const [revokeError, setRevokeError] = useState('')

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(customerSearch.trim())
    }, 250)
    return () => window.clearTimeout(timer)
  }, [customerSearch])

  const summaryQuery = useQuery({
    queryKey: ['admin', user?.id, 'complimentary-summary'],
    queryFn: ({ signal }) => adminApi.getComplimentarySummary({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const plansQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-plans'],
    queryFn: ({ signal }) => adminApi.listBillingPlans({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const grantsQuery = useQuery({
    queryKey: [
      'admin',
      user?.id,
      'complimentary-grants',
      statusFilter,
      planFilter,
      historySearch,
      page,
    ],
    queryFn: ({ signal }) =>
      adminApi.listComplimentaryGrants(
        {
          ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
          ...(planFilter !== 'all' ? { plan: planFilter } : {}),
          ...(historySearch.trim() ? { search: historySearch.trim() } : {}),
          page,
          page_size: pageSize,
        },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
  })

  const customersQuery = useQuery({
    queryKey: ['admin', user?.id, 'complimentary-customer-search', debouncedSearch],
    queryFn: ({ signal }) =>
      adminApi.listBillingCustomers(
        {
          ...(debouncedSearch ? { search: debouncedSearch } : {}),
          page: 1,
          page_size: 12,
        },
        { signal },
      ),
    enabled: grantOpen && grantMode === 'grant',
    staleTime: STALE_TIME.LIST,
  })

  const detailQuery = useQuery({
    queryKey: ['admin', user?.id, 'complimentary-detail', detailId],
    queryFn: ({ signal }) => adminApi.getComplimentaryDetail(detailId, { signal }),
    enabled: Boolean(detailId),
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'complimentary-summary'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'complimentary-grants'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'complimentary-detail'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'complimentary-customer-search'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-plans'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-subscriptions'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'business-overview'] })
  }

  const eligiblePlans = (plansQuery.data?.items || []).filter(
    (p) => p.is_active && ['pro', 'ultra', 'business'].includes((p.slug || '').toLowerCase()),
  )
  const activeSelectedPlanId = selectedPlanId || (grantMode === 'grant' ? eligiblePlans[0]?.id || '' : '')
  const selectedPlan = eligiblePlans.find((p) => p.id === activeSelectedPlanId) || null

  function openGrantModal() {
    setGrantMode('grant')
    setGrantStep('form')
    setCustomerSearch('')
    setDebouncedSearch('')
    setSelectedCustomer(null)
    setSelectedPlanId(eligiblePlans[0]?.id || '')
    setDurationKey('1m')
    setCustomExpiryDate('')
    setGrantReason('')
    setGrantNote('')
    setGrantError('')
    setGrantOpen(true)
  }

  function openChangePlanModal(row) {
    setGrantMode('change')
    setGrantStep('form')
    setSelectedCustomer({
      id: row.customer_id,
      email: row.customer_email,
      full_name: row.customer_name,
      workspace_id: row.workspace_id,
      workspace_name: row.workspace_name,
      plan_slug: row.plan_slug,
      plan_name: row.plan_name,
      is_complimentary: true,
      grant_type: 'complimentary',
    })
    const altPlan = eligiblePlans.find((p) => p.id !== row.plan_id) || eligiblePlans[0]
    setSelectedPlanId(altPlan?.id || row.plan_id || '')
    setDurationKey(row.no_expiry ? 'no_expiry' : '1m')
    setCustomExpiryDate('')
    setGrantReason('')
    setGrantNote('')
    setGrantError('')
    setGrantOpen(true)
  }

  function closeGrantModal() {
    setGrantOpen(false)
    setGrantError('')
    setGrantStep('form')
  }

  function handleContinueToConfirm(e) {
    e.preventDefault()
    if (!selectedCustomer?.workspace_id) {
      setGrantError('Select a customer / workspace before continuing.')
      return
    }
    if (!selectedPlan) {
      setGrantError('Select a complimentary plan (Pro, Ultra, or Business).')
      return
    }
    if (durationKey === 'custom') {
      if (!customExpiryDate) {
        setGrantError('Choose a custom expiry date.')
        return
      }
      const chosen = new Date(`${customExpiryDate}T23:59:59Z`)
      if (Number.isNaN(chosen.getTime()) || chosen <= new Date()) {
        setGrantError('Custom expiry date must be in the future.')
        return
      }
    }
    if (grantReason.trim().length < 3) {
      setGrantError('Admin reason is required (minimum 3 characters).')
      return
    }
    setGrantError('')
    setGrantStep('confirm')
  }

  const grantMutation = useMutation({
    mutationFn: () => {
      const payload = {
        workspace_id: selectedCustomer.workspace_id,
        action: 'activate_complimentary',
        plan_id: selectedPlan.id,
        effective_mode: 'immediate',
        reason: grantReason.trim(),
        ...(grantNote.trim() ? { internal_note: grantNote.trim() } : {}),
      }
      if (durationKey === 'no_expiry') {
        payload.no_expiry = true
      } else if (durationKey === 'custom') {
        payload.custom_expires_at = `${customExpiryDate}T23:59:59Z`
      } else {
        const opt = DURATION_OPTIONS.find((d) => d.key === durationKey)
        payload.duration_months = opt?.months || 1
      }
      return adminApi.manageBillingSubscription(payload)
    },
    onSuccess: (res) => {
      setErrorMsg('')
      const planLabel = res?.subscription?.plan_name || selectedPlan?.name || 'Plan'
      setNotice(
        grantMode === 'change'
          ? `Complimentary plan changed to ${planLabel} for ${selectedCustomer?.workspace_name || 'workspace'} (৳0 — no payment created).`
          : `Complimentary ${planLabel} plan granted to ${selectedCustomer?.workspace_name || 'workspace'} (৳0 — no payment or revenue recorded).`,
      )
      closeGrantModal()
      invalidateAll()
    },
    onError: (err) => {
      setGrantError(formatApiError(err, 'Unable to grant complimentary plan.'))
    },
  })

  const extendMutation = useMutation({
    mutationFn: () =>
      adminApi.manageBillingSubscription({
        workspace_id: extendTarget.workspace_id,
        action: 'extend',
        duration_months: Number(extendMonths),
        reason: extendReason.trim(),
        ...(extendNote.trim() ? { internal_note: extendNote.trim() } : {}),
      }),
    onSuccess: () => {
      setErrorMsg('')
      setNotice(
        `Extended complimentary ${extendTarget?.plan_name || ''} plan by ${extendMonths} month(s) for ${extendTarget?.workspace_name || 'workspace'}.`,
      )
      setExtendTarget(null)
      setExtendReason('')
      setExtendNote('')
      setExtendError('')
      invalidateAll()
    },
    onError: (err) => {
      setExtendError(formatApiError(err, 'Unable to extend complimentary plan.'))
    },
  })

  const revokeMutation = useMutation({
    mutationFn: () =>
      adminApi.manageBillingSubscription({
        workspace_id: revokeTarget.workspace_id,
        action: 'revoke_complimentary',
        reason: revokeReason.trim(),
        ...(revokeNote.trim() ? { internal_note: revokeNote.trim() } : {}),
      }),
    onSuccess: () => {
      setErrorMsg('')
      setNotice(
        `Revoked complimentary ${revokeTarget?.plan_name || ''} access for ${revokeTarget?.workspace_name || 'workspace'}.`,
      )
      setRevokeTarget(null)
      setRevokeReason('')
      setRevokeNote('')
      setRevokeConfirmed(false)
      setRevokeError('')
      invalidateAll()
    },
    onError: (err) => {
      setRevokeError(formatApiError(err, 'Unable to revoke complimentary access.'))
    },
  })

  const summary = summaryQuery.data || {}
  const grants = grantsQuery.data?.items || []
  const totalGrants = grantsQuery.data?.total || 0
  const totalPages = Math.max(1, Math.ceil(totalGrants / pageSize))
  const customerMatches = customersQuery.data?.items || []
  const detail = detailQuery.data || null

  const [minCustomDate] = useState(() => new Date(Date.now() + 86400000).toISOString().slice(0, 10))

  return (
    <div className="space-y-6">
      <PageHeader
        title="Complimentary Plans"
        subtitle="Grant Pro, Ultra, or Business plans directly to any customer at ৳0 without creating payments or MRR."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={invalidateAll}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              onClick={openGrantModal}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <Gift className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Grant Complimentary Plan</span>
            </button>
          </div>
        }
      />

      {errorMsg && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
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

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <div className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{notice}</span>
          </div>
          <button
            type="button"
            onClick={() => setNotice('')}
            className="text-[11px] underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Summary KPIs (Clearly separated from paid subscriptions) */}
      {summaryQuery.isError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>Unable to load complimentary summary metrics.</span>
          <button
            type="button"
            onClick={() => summaryQuery.refetch()}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Retry
          </button>
        </div>
      )}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Total Complimentary"
          value={summaryQuery.isError ? '—' : Number(summary.total_complimentary ?? 0).toLocaleString()}
          helper={
            summaryQuery.isError
              ? 'Summary unavailable'
              : `${Number(summary.revoked_complimentary ?? 0)} revoked · ${Number(summary.expired_complimentary ?? 0)} expired`
          }
          icon={Gift}
        />
        <StatCard
          label="Active Complimentary"
          value={summaryQuery.isError ? '—' : Number(summary.active_complimentary ?? 0).toLocaleString()}
          helper={
            summaryQuery.isError
              ? 'Summary unavailable'
              : `Paid active: ${Number(summary.active_paid_subscriptions ?? 0)} (tracked separately)`
          }
          icon={Check}
        />
        <StatCard
          label="Expiring Soon"
          value={summaryQuery.isError ? '—' : Number(summary.expiring_soon ?? 0).toLocaleString()}
          helper="Within next 7 days"
          icon={CalendarClock}
        />
        <StatCard
          label="Customers Receiving"
          value={summaryQuery.isError ? '—' : Number(summary.total_customers ?? 0).toLocaleString()}
          helper={
            summaryQuery.isError
              ? 'Summary unavailable'
              : summary.no_expiry_active > 0
                ? `${summary.no_expiry_active} active with no expiry`
                : 'Distinct workspaces granted'
          }
          icon={Users}
        />
      </div>

      {/* Zero-revenue guarantee note */}
      <div className="mj-surface-subtle flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-3 text-xs">
        <div className="flex items-center gap-2" style={{ color: 'var(--text-secondary)' }}>
          <ShieldAlert className="h-4 w-4 shrink-0" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
          <span>
            Complimentary grants charge <strong className="tabular-nums" style={{ color: 'var(--text-primary)' }}>৳0</strong>,
            create <strong>no payment or invoice</strong>, and are <strong>excluded from revenue and MRR</strong>.
            Paid subscriptions cannot be revoked from this section.
          </span>
        </div>
      </div>

      {/* Grant History Table */}
      <section className="mj-surface rounded-xl">
        <div
          className="flex flex-col gap-3 border-b p-4 md:flex-row md:items-center md:justify-between"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Complimentary Grant History
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              Audited log of all complimentary plan grants, extensions, plan changes, and revocations.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full sm:w-auto">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2"
                style={{ color: 'var(--text-muted)' }}
                aria-hidden="true"
              />
              <input
                type="text"
                value={historySearch}
                onChange={(e) => {
                  setHistorySearch(e.target.value)
                  setPage(1)
                }}
                placeholder="Search email, workspace, reason..."
                aria-label="Search complimentary grants"
                className="mj-input w-full sm:w-56 rounded-lg py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value)
                setPage(1)
              }}
              aria-label="Filter by status"
              className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
            >
              <option value="all">All statuses</option>
              <option value="active">Active</option>
              <option value="expired">Expired</option>
              <option value="revoked">Revoked</option>
              <option value="cancelled">Superseded / Cancelled</option>
              <option value="pending">Scheduled</option>
            </select>
            <select
              value={planFilter}
              onChange={(e) => {
                setPlanFilter(e.target.value)
                setPage(1)
              }}
              aria-label="Filter by plan"
              className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
            >
              <option value="all">All plans</option>
              <option value="pro">Pro</option>
              <option value="ultra">Ultra</option>
              <option value="business">Business</option>
            </select>
          </div>
        </div>

        <div className="p-4">
          {grantsQuery.isLoading ? (
            <TableSkeleton rows={5} columns={8} />
          ) : grantsQuery.isError ? (
            <EmptyState
              title="Unable to load complimentary grants"
              description={formatApiError(grantsQuery.error, 'Please try refreshing the page.')}
            />
          ) : grants.length === 0 ? (
            <EmptyState
              icon={Gift}
              title="No complimentary grants yet"
              description="Grant Pro, Ultra, or Business plans to customers directly using the button above."
            />
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr
                      className="border-b text-[11px] uppercase"
                      style={{
                        borderColor: 'var(--border-subtle)',
                        color: 'var(--text-muted)',
                      }}
                    >
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Customer</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Workspace</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Granted Plan</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Granted By</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Start Date</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Expiry Date</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Status</th>
                      <th className="whitespace-nowrap py-2.5 pr-3 font-semibold">Reason</th>
                      <th className="whitespace-nowrap py-2.5 text-right font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                    {grants.map((row) => {
                      const isActive = row.status === 'active'
                      return (
                        <tr key={row.id} className="align-top">
                          <td className="py-3 pr-3">
                            <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                              {row.customer_email || '—'}
                            </p>
                            {row.customer_name && (
                              <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                                {row.customer_name}
                              </p>
                            )}
                          </td>
                          <td className="py-3 pr-3">
                            <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                              {row.workspace_name || '—'}
                            </p>
                            <p className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                              {String(row.workspace_id).slice(0, 8)}
                            </p>
                          </td>
                          <td className="whitespace-nowrap py-3 pr-3">
                            <span
                              className="inline-flex items-center gap-1 font-medium"
                              style={{ color: 'var(--text-primary)' }}
                            >
                              <Gift className="h-3 w-3" aria-hidden="true" />
                              {row.plan_name || '—'}
                            </span>
                            <p className="text-[10px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                              ৳0 · Complimentary
                            </p>
                          </td>
                          <td className="whitespace-nowrap py-3 pr-3" style={{ color: 'var(--text-secondary)' }}>
                            {row.granted_by_email || '—'}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-3 tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                            {formatDate(row.starts_at)}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-3 tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                            {row.no_expiry ? 'No expiry' : formatDate(row.expires_at)}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-3">
                            <StatusBadge status={statusBadgeType(row.status)} label={row.status} />
                          </td>
                          <td className="max-w-[200px] py-3 pr-3">
                            <p
                              className="line-clamp-2 text-[11px]"
                              title={row.reason || ''}
                              style={{ color: 'var(--text-secondary)' }}
                            >
                              {row.reason || '—'}
                            </p>
                          </td>
                          <td className="whitespace-nowrap py-3 text-right">
                            <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => setDetailId(row.id)}
                                title="View details"
                                className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                              >
                                <Eye className="h-3 w-3" aria-hidden="true" />
                                <span>Details</span>
                              </button>
                              {isActive && !row.no_expiry && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setExtendTarget(row)
                                    setExtendMonths(1)
                                    setExtendReason('')
                                    setExtendNote('')
                                    setExtendError('')
                                  }}
                                  title="Extend complimentary plan"
                                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                                >
                                  <Clock className="h-3 w-3" aria-hidden="true" />
                                  <span>Extend</span>
                                </button>
                              )}
                              {isActive && (
                                <button
                                  type="button"
                                  onClick={() => openChangePlanModal(row)}
                                  title="Change complimentary plan"
                                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                                >
                                  <Repeat className="h-3 w-3" aria-hidden="true" />
                                  <span>Change</span>
                                </button>
                              )}
                              {isActive && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setRevokeTarget(row)
                                    setRevokeReason('')
                                    setRevokeNote('')
                                    setRevokeConfirmed(false)
                                    setRevokeError('')
                                  }}
                                  title="Revoke complimentary access"
                                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                                >
                                  <XCircle className="h-3 w-3" aria-hidden="true" />
                                  <span>Revoke</span>
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {totalPages > 1 && (
                <div
                  className="mt-4 flex items-center justify-between border-t pt-3 text-xs"
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                >
                  <span className="tabular-nums">
                    Showing page {page} of {totalPages} ({totalGrants} total)
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      className="mj-btn-secondary rounded-md px-2.5 py-1 text-xs cursor-pointer disabled:opacity-40"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                      className="mj-btn-secondary rounded-md px-2.5 py-1 text-xs cursor-pointer disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </section>

      {/* Grant / Change Complimentary Plan Modal */}
      <Modal
        open={grantOpen}
        onClose={closeGrantModal}
        title={
          grantStep === 'confirm'
            ? 'Confirm Complimentary Plan Grant'
            : grantMode === 'change'
              ? 'Change Complimentary Plan'
              : 'Grant Complimentary Plan'
        }
        subtitle={
          grantStep === 'confirm'
            ? 'Review all details carefully before activating. No payment or revenue will be recorded.'
            : 'Assign Pro, Ultra, or Business directly at ৳0 with mandatory audit reason.'
        }
        maxWidthClass="max-w-xl"
      >
        {grantStep === 'form' ? (
          <form onSubmit={handleContinueToConfirm} className="space-y-4 text-xs">
            {grantError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{grantError}</span>
              </div>
            )}

            {/* Step 1: Customer & Workspace Lookup */}
            {grantMode === 'grant' ? (
              <div className="space-y-2">
                <label
                  htmlFor="comp-customer-search"
                  className="block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Search Customer (email, user ID, workspace name, or workspace ID)
                </label>
                <div className="relative">
                  <Search
                    className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2"
                    style={{ color: 'var(--text-muted)' }}
                    aria-hidden="true"
                  />
                  <input
                    id="comp-customer-search"
                    type="text"
                    value={customerSearch}
                    onChange={(e) => setCustomerSearch(e.target.value)}
                    placeholder="e.g. user@example.com, workspace name, or UUID..."
                    className="mj-input w-full rounded-lg py-2 pl-8 pr-3 text-xs"
                  />
                </div>
                <div
                  className="max-h-44 overflow-y-auto rounded-lg border divide-y"
                  style={{ borderColor: 'var(--border-subtle)' }}
                >
                  {customersQuery.isLoading ? (
                    <p className="p-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Searching customers...
                    </p>
                  ) : customersQuery.isError ? (
                    <div className="flex items-center justify-between gap-2 p-3 text-[11px]" style={{ color: 'var(--text-primary)' }}>
                      <span>{formatApiError(customersQuery.error, 'Unable to load customers.')}</span>
                      <button
                        type="button"
                        onClick={() => customersQuery.refetch()}
                        className="mj-btn-secondary rounded px-2 py-0.5 text-[11px] cursor-pointer"
                      >
                        Retry
                      </button>
                    </div>
                  ) : customerMatches.length === 0 ? (
                    <p className="p-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      No matching customers found.
                    </p>
                  ) : (
                    customerMatches.map((c) => {
                      const isSel = selectedCustomer?.workspace_id === c.workspace_id
                      const typeLabel = c.is_complimentary
                        ? 'Complimentary'
                        : c.grant_type === 'paid'
                          ? 'Paid'
                          : 'Free'
                      return (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => setSelectedCustomer(c)}
                          aria-pressed={isSel}
                          className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors cursor-pointer"
                          style={{
                            backgroundColor: isSel ? 'var(--bg-subtle)' : 'transparent',
                            boxShadow: isSel ? 'inset 0 0 0 1px var(--border-strong)' : 'none',
                          }}
                        >
                          <div className="min-w-0">
                            <p className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                              {c.email}
                              {c.full_name ? ` · ${c.full_name}` : ''}
                            </p>
                            <p className="truncate text-[11px]" style={{ color: 'var(--text-muted)' }}>
                              {c.workspace_name || 'Workspace'} ·{' '}
                              <span className="font-mono">{String(c.workspace_id).slice(0, 8)}</span>
                            </p>
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <StatusBadge
                              status={c.grant_type === 'paid' ? 'connected' : 'neutral'}
                              label={`${c.plan_name || 'Free'} (${typeLabel})`}
                            />
                            {isSel && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
                          </div>
                        </button>
                      )
                    })
                  )}
                </div>
              </div>
            ) : (
              <div className="mj-surface-subtle rounded-lg p-3 space-y-0.5">
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Target Customer / Workspace
                </p>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {selectedCustomer?.email || '—'} · {selectedCustomer?.workspace_name || '—'}
                </p>
                <p className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                  Workspace ID: {selectedCustomer?.workspace_id}
                </p>
              </div>
            )}

            {selectedCustomer?.grant_type === 'paid' && grantMode === 'grant' && (
              <div
                className="flex items-start gap-2 rounded-lg border px-3 py-2 text-[11px]"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  This workspace currently has an active <strong>paid {selectedCustomer.plan_name}</strong>{' '}
                  subscription. Granting a complimentary plan will replace it as the single active subscription.
                </span>
              </div>
            )}

            {/* Step 2: Plan Selection */}
            <div className="space-y-1.5">
              <span className="block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Select Plan
              </span>
              {plansQuery.isLoading ? (
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Loading available plans...
                </p>
              ) : plansQuery.isError ? (
                <div className="flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-[11px]" style={{ borderColor: 'var(--border-strong)' }}>
                  <span>{formatApiError(plansQuery.error, 'Unable to load plans.')}</span>
                  <button
                    type="button"
                    onClick={() => plansQuery.refetch()}
                    className="mj-btn-secondary rounded px-2 py-0.5 cursor-pointer"
                  >
                    Retry
                  </button>
                </div>
              ) : eligiblePlans.length === 0 ? (
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  No eligible complimentary plans (Pro, Ultra, Business) found.
                </p>
              ) : (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {eligiblePlans.map((p) => {
                    const active = p.id === activeSelectedPlanId
                    return (
                      <button
                        key={p.id}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setSelectedPlanId(p.id)}
                        className={`rounded-lg border px-3 py-2.5 text-left transition-colors cursor-pointer ${
                          active ? 'mj-btn-primary' : 'mj-btn-secondary'
                        }`}
                      >
                        <p className="text-xs font-semibold">{p.name}</p>
                        <p className="mt-0.5 text-[10px] opacity-80 tabular-nums">
                          {formatLimit(p.limits?.pages)} pages · {formatLimit(p.limits?.comments_per_day)} cmt/d
                        </p>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Step 3: Duration */}
            <div className="space-y-2">
              <label
                htmlFor="comp-duration-select"
                className="block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Duration
              </label>
              <select
                id="comp-duration-select"
                value={durationKey}
                onChange={(e) => setDurationKey(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                {DURATION_OPTIONS.map((d) => (
                  <option key={d.key} value={d.key}>
                    {d.label}
                  </option>
                ))}
              </select>
              {durationKey === 'custom' && (
                <div>
                  <label
                    htmlFor="comp-custom-expiry"
                    className="mb-1 block text-[11px]"
                    style={{ color: 'var(--text-muted)' }}
                  >
                    Custom Expiry Date (UTC end of day)
                  </label>
                  <input
                    id="comp-custom-expiry"
                    type="date"
                    min={minCustomDate}
                    value={customExpiryDate}
                    onChange={(e) => setCustomExpiryDate(e.target.value)}
                    className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                  />
                </div>
              )}
              <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                {describeDuration(durationKey, customExpiryDate)}
              </p>
            </div>

            {/* Step 4: Reason & Internal Note */}
            <div className="space-y-2.5">
              <div>
                <label
                  htmlFor="comp-reason"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Admin Reason (required)
                </label>
                <textarea
                  id="comp-reason"
                  rows={2}
                  required
                  minLength={3}
                  maxLength={1000}
                  value={grantReason}
                  onChange={(e) => setGrantReason(e.target.value)}
                  placeholder="e.g. Early partner access, launch promotion, support goodwill..."
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label
                  htmlFor="comp-note"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Internal Note (optional — never shown to customer)
                </label>
                <textarea
                  id="comp-note"
                  rows={2}
                  maxLength={1000}
                  value={grantNote}
                  onChange={(e) => setGrantNote(e.target.value)}
                  placeholder="Optional reference for internal team..."
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={closeGrantModal}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer"
              >
                Review &amp; Confirm
              </button>
            </div>
          </form>
        ) : (
          <div className="space-y-4 text-xs">
            {grantError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{grantError}</span>
              </div>
            )}

            {selectedCustomer?.grant_type === 'paid' && grantMode === 'grant' && (
              <div
                className="flex items-start gap-2 rounded-lg border px-3 py-2 text-[11px]"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  This replaces the workspace&apos;s active <strong>paid {selectedCustomer.plan_name}</strong>{' '}
                  subscription as the single active subscription.
                </span>
              </div>
            )}

            <div className="mj-surface-subtle grid grid-cols-1 gap-3 rounded-xl p-4 sm:grid-cols-2">
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Customer
                </p>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {selectedCustomer?.full_name || selectedCustomer?.email || '—'}
                </p>
                <p className="text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                  {selectedCustomer?.email || '—'}
                </p>
              </div>
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Workspace
                </p>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {selectedCustomer?.workspace_name || '—'}
                </p>
                <p className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                  {selectedCustomer?.workspace_id}
                </p>
              </div>
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Selected Plan
                </p>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {selectedPlan?.name || '—'}
                </p>
              </div>
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Duration / Expiry
                </p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {describeDuration(durationKey, customExpiryDate)}
                </p>
              </div>
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Payment Amount
                </p>
                <p className="text-base font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                  ৳0
                </p>
              </div>
              <div>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Grant Type
                </p>
                <span
                  className="mt-0.5 inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium"
                  style={{
                    backgroundColor: 'var(--bg-surface)',
                    borderColor: 'var(--border-strong)',
                    color: 'var(--text-primary)',
                  }}
                >
                  <Gift className="h-3 w-3" aria-hidden="true" />
                  Complimentary
                </span>
              </div>
              <div className="sm:col-span-2">
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Admin Reason
                </p>
                <p style={{ color: 'var(--text-primary)' }}>{grantReason}</p>
              </div>
              {grantNote.trim() && (
                <div className="sm:col-span-2">
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Internal Note (admin only)
                  </p>
                  <p style={{ color: 'var(--text-secondary)' }}>{grantNote}</p>
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={grantMutation.isPending}
                onClick={() => setGrantStep('form')}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Back to Edit
              </button>
              <button
                type="button"
                disabled={grantMutation.isPending}
                onClick={() => grantMutation.mutate()}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                <Gift className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{grantMutation.isPending ? 'Granting...' : 'Confirm & Grant Plan'}</span>
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Detail Modal */}
      <Modal
        open={Boolean(detailId)}
        onClose={() => setDetailId(null)}
        title="Complimentary Grant Details"
        subtitle={detail ? `${detail.workspace_name || ''} · ${detail.plan_name || ''}` : undefined}
        maxWidthClass="max-w-xl"
      >
        {detailQuery.isLoading ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Loading grant details...
          </p>
        ) : detailQuery.isError ? (
          <div className="space-y-3 text-xs">
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border px-3 py-2"
              style={{
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }}
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{formatApiError(detailQuery.error, 'Unable to load complimentary grant details.')}</span>
            </div>
            <button
              type="button"
              onClick={() => detailQuery.refetch()}
              className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
            >
              Retry
            </button>
          </div>
        ) : !detail ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Complimentary grant not found.
          </p>
        ) : (
          <div className="space-y-4 text-xs">
            <div className="mj-surface-subtle grid grid-cols-1 gap-3 rounded-xl p-4 sm:grid-cols-2">
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Customer Email</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {detail.customer_email || '—'}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Status</p>
                <StatusBadge status={statusBadgeType(detail.status)} label={detail.status} />
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Workspace</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {detail.workspace_name || '—'}
                </p>
                <p className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                  {detail.workspace_id}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Plan &amp; Amount</p>
                <p className="font-medium tabular-nums" style={{ color: 'var(--text-primary)' }}>
                  {detail.plan_name} · ৳0 (Complimentary)
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Start Date</p>
                <p style={{ color: 'var(--text-primary)' }}>{formatDateTime(detail.starts_at)}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Expiry Date</p>
                <p style={{ color: 'var(--text-primary)' }}>
                  {detail.no_expiry ? 'No expiry' : formatDateTime(detail.expires_at)}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Granted By</p>
                <p style={{ color: 'var(--text-primary)' }}>{detail.granted_by_email || '—'}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Payment Record</p>
                <p style={{ color: 'var(--text-primary)' }}>None (no invoice or revenue)</p>
              </div>
              <div className="sm:col-span-2">
                <p style={{ color: 'var(--text-muted)' }}>Grant Reason</p>
                <p style={{ color: 'var(--text-primary)' }}>{detail.reason || '—'}</p>
              </div>
              {detail.internal_note && (
                <div className="sm:col-span-2">
                  <p style={{ color: 'var(--text-muted)' }}>Internal Note</p>
                  <p style={{ color: 'var(--text-secondary)' }}>{detail.internal_note}</p>
                </div>
              )}
              {detail.revoke_reason && (
                <div className="sm:col-span-2">
                  <p style={{ color: 'var(--text-muted)' }}>Revocation Reason</p>
                  <p style={{ color: 'var(--text-primary)' }}>
                    {detail.revoke_reason}{' '}
                    {detail.revoked_by_email ? `(${detail.revoked_by_email})` : ''}
                  </p>
                </div>
              )}
            </div>

            {detail.plan_limits && (
              <div className="space-y-1.5">
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Included Plan Limits
                </p>
                <div
                  className="grid grid-cols-1 gap-1.5 rounded-lg border p-3 text-[11px] sm:grid-cols-2"
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                >
                  <span>Pages: {formatLimit(detail.plan_limits.pages)}</span>
                  <span>Comments / day: {formatLimit(detail.plan_limits.comments_per_day)}</span>
                  <span>Messenger / day: {formatLimit(detail.plan_limits.messenger_per_day)}</span>
                  <span>Team members: {formatLimit(detail.plan_limits.team_members)}</span>
                  <span>
                    Scheduled posts / mo: {formatLimit(detail.plan_limits.scheduled_posts_per_month)}
                  </span>
                  <span>Automation rules: {formatLimit(detail.plan_limits.automation_rules)}</span>
                </div>
              </div>
            )}

            {detail.events?.length > 0 && (
              <div className="space-y-1.5">
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Audit Timeline
                </p>
                <ul
                  className="divide-y rounded-lg border"
                  style={{ borderColor: 'var(--border-subtle)' }}
                >
                  {detail.events.map((ev) => (
                    <li key={ev.id} className="px-3 py-2 space-y-0.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                          {formatEventLabel(ev.event_type)}
                        </span>
                        <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                          {formatDateTime(ev.created_at)}
                        </span>
                      </div>
                      <p className="text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                        {ev.actor_email ? `By ${ev.actor_email}` : 'System'}
                        {ev.metadata?.reason ? ` — ${ev.metadata.reason}` : ''}
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Extend Modal */}
      <Modal
        open={Boolean(extendTarget)}
        onClose={() => {
          setExtendTarget(null)
          setExtendError('')
        }}
        title="Extend Complimentary Plan"
        subtitle={
          extendTarget
            ? `${extendTarget.workspace_name || ''} · ${extendTarget.plan_name || ''}`
            : undefined
        }
        maxWidthClass="max-w-md"
      >
        {extendTarget && (
          <form
            className="space-y-4 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              if (extendReason.trim().length < 3) {
                setExtendError('Admin reason is required (minimum 3 characters).')
                return
              }
              setExtendError('')
              extendMutation.mutate()
            }}
          >
            {extendError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{extendError}</span>
              </div>
            )}
            <p style={{ color: 'var(--text-secondary)' }}>
              Current expiry:{' '}
              <strong style={{ color: 'var(--text-primary)' }}>
                {formatDate(extendTarget.expires_at)}
              </strong>
              <br />
              Est. new expiry:{' '}
              <strong style={{ color: 'var(--text-primary)' }}>
                {addMonthsFromDatePreview(extendTarget.expires_at, Number(extendMonths))}
              </strong>
            </p>
            <div>
              <label
                htmlFor="comp-extend-months"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Extend By
              </label>
              <select
                id="comp-extend-months"
                value={extendMonths}
                onChange={(e) => setExtendMonths(Number(e.target.value))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                {EXTEND_MONTHS.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="comp-extend-reason"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Admin Reason (required)
              </label>
              <textarea
                id="comp-extend-reason"
                rows={2}
                required
                minLength={3}
                maxLength={1000}
                value={extendReason}
                onChange={(e) => setExtendReason(e.target.value)}
                placeholder="Reason for extending complimentary access..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label
                htmlFor="comp-extend-note"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Internal Note (optional)
              </label>
              <textarea
                id="comp-extend-note"
                rows={2}
                maxLength={1000}
                value={extendNote}
                onChange={(e) => setExtendNote(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setExtendTarget(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={extendMutation.isPending}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {extendMutation.isPending ? 'Extending...' : 'Confirm Extension'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* Revoke Modal */}
      <Modal
        open={Boolean(revokeTarget)}
        onClose={() => {
          setRevokeTarget(null)
          setRevokeError('')
          setRevokeConfirmed(false)
        }}
        title="Revoke Complimentary Access"
        subtitle={
          revokeTarget
            ? `${revokeTarget.workspace_name || ''} · ${revokeTarget.plan_name || ''}`
            : undefined
        }
        maxWidthClass="max-w-md"
      >
        {revokeTarget && (
          <form
            className="space-y-4 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              if (!revokeConfirmed) {
                setRevokeError('Please confirm that you want to revoke complimentary access.')
                return
              }
              if (revokeReason.trim().length < 3) {
                setRevokeError('Revocation reason is required (minimum 3 characters).')
                return
              }
              setRevokeError('')
              revokeMutation.mutate()
            }}
          >
            {revokeError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{revokeError}</span>
              </div>
            )}
            <div className="mj-surface-subtle rounded-lg p-3 space-y-1">
              <p style={{ color: 'var(--text-primary)' }}>
                Revoking <strong>{revokeTarget.plan_name}</strong> for{' '}
                <strong>{revokeTarget.customer_email || revokeTarget.workspace_name}</strong>{' '}
                immediately removes complimentary limits. The workspace reverts to Free tier limits.
              </p>
              <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                Paid subscriptions are protected on the server and cannot be revoked by this action.
              </p>
            </div>
            <div>
              <label
                htmlFor="comp-revoke-reason"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Revocation Reason (required)
              </label>
              <textarea
                id="comp-revoke-reason"
                rows={2}
                required
                minLength={3}
                maxLength={1000}
                value={revokeReason}
                onChange={(e) => setRevokeReason(e.target.value)}
                placeholder="Reason for revoking complimentary access..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label
                htmlFor="comp-revoke-note"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Internal Note (optional)
              </label>
              <textarea
                id="comp-revoke-note"
                rows={2}
                maxLength={1000}
                value={revokeNote}
                onChange={(e) => setRevokeNote(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <label className="flex items-start gap-2 cursor-pointer" style={{ color: 'var(--text-primary)' }}>
              <input
                type="checkbox"
                checked={revokeConfirmed}
                onChange={(e) => setRevokeConfirmed(e.target.checked)}
                className="mt-0.5"
              />
              <span>I confirm I want to revoke this complimentary subscription immediately.</span>
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRevokeTarget(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={revokeMutation.isPending}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {revokeMutation.isPending ? 'Revoking...' : 'Confirm Revocation'}
              </button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  )
}
