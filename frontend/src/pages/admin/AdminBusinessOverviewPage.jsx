import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { AlertTriangle, Check, RefreshCw, Search } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import Modal from '../../components/Modal'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

const MANAGE_ACTIONS = [
  { value: 'assign_plan', label: 'Assign Plan', needsPlan: true, hasDuration: true },
  { value: 'upgrade', label: 'Upgrade Plan', needsPlan: true, hasDuration: true },
  { value: 'downgrade', label: 'Downgrade Plan', needsPlan: true, hasDuration: true },
  {
    value: 'activate_complimentary',
    label: 'Activate Complimentary Override (Audited)',
    needsPlan: true,
    hasDuration: true,
  },
  { value: 'extend', label: 'Extend Active Subscription', needsPlan: false, hasDuration: true },
  { value: 'custom_expiry', label: 'Set Custom Expiry Date', needsPlan: false, hasDuration: false },
  { value: 'suspend', label: 'Suspend Subscription', needsPlan: false, hasDuration: false },
  { value: 'reactivate', label: 'Reactivate Subscription', needsPlan: false, hasDuration: true },
  { value: 'cancel', label: 'Cancel Subscription', needsPlan: false, hasDuration: false },
]

function formatBdt(val) {
  return `৳${Number(val ?? 0).toLocaleString('en-US', { maximumFractionDigits: 2 })}`
}

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

function statusBadgeType(status) {
  if (status === 'active' || status === 'approved') return 'connected'
  if (status === 'pending' || status === 'free_fallback') return 'pending'
  if (
    status === 'rejected' ||
    status === 'expired' ||
    status === 'cancelled' ||
    status === 'suspended'
  )
    return 'failed'
  return 'neutral'
}

function MonoTooltip({ active, payload, label, formatVal }) {
  if (!active || !payload || payload.length === 0) return null
  return (
    <div
      className="rounded-lg px-3 py-2 text-xs tabular-nums"
      style={{
        backgroundColor: 'var(--bg-offwhite)',
        color: 'var(--text-on-offwhite)',
        boxShadow: 'var(--shadow-elevated)',
      }}
    >
      <p className="font-semibold">{label}</p>
      {payload.map((entry) => (
        <p key={entry.dataKey} className="mt-0.5 opacity-90">
          {entry.name}: {formatVal ? formatVal(entry.value) : Number(entry.value ?? 0).toLocaleString()}
        </p>
      ))}
    </div>
  )
}

function UsageBreakdownCell({ row }) {
  const u = row?.usage || row || {}
  const comments = Number(u.comments_used ?? row?.comments_used ?? 0)
  const messenger = Number(u.messenger_used ?? row?.messenger_used ?? 0)
  const scheduled = Number(u.scheduled_posts_used ?? row?.scheduled_posts_used ?? 0)
  const pages = Number(u.connected_pages ?? row?.connected_pages ?? 0)
  const team = Number(u.team_members ?? row?.team_members ?? 0)
  const rules = Number(u.automation_rules ?? row?.automation_rules ?? 0)
  return (
    <div className="min-w-[200px] space-y-0.5 text-[11px] tabular-nums" style={{ color: 'var(--text-secondary)' }}>
      <p>
        Cmt: <strong style={{ color: 'var(--text-primary)' }}>{comments.toLocaleString()}</strong> ·
        Msg: <strong style={{ color: 'var(--text-primary)' }}>{messenger.toLocaleString()}</strong> ·
        Posts: <strong style={{ color: 'var(--text-primary)' }}>{scheduled.toLocaleString()}</strong>
      </p>
      <p style={{ color: 'var(--text-muted)' }}>
        Pages: {pages} · Team: {team} · Rules: {rules}
      </p>
    </div>
  )
}

export default function AdminBusinessOverviewPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [tab, setTab] = useState('overview')
  const [custSearch, setCustSearch] = useState('')
  const [custPlan, setCustPlan] = useState('all')
  const [subPlanFilter, setSubPlanFilter] = useState('all')
  const [subStatusFilter, setSubStatusFilter] = useState('all')

  const [manageTarget, setManageTarget] = useState(null)
  const [manageAction, setManageAction] = useState('extend')
  const [managePlanId, setManagePlanId] = useState('')
  const [manageDuration, setManageDuration] = useState('1')
  const [manageStartsAt, setManageStartsAt] = useState('')
  const [manageCustomExpiry, setManageCustomExpiry] = useState('')
  const [manageEffectiveMode, setManageEffectiveMode] = useState('immediate')
  const [manageReason, setManageReason] = useState('')
  const [manageError, setManageError] = useState('')

  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  const overviewQuery = useQuery({
    queryKey: ['admin', user?.id, 'business-overview'],
    queryFn: ({ signal }) => adminApi.getBusinessOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const plansQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-plans'],
    queryFn: ({ signal }) => adminApi.listBillingPlans({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const customersQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-customers', custSearch, custPlan],
    queryFn: ({ signal }) =>
      adminApi.listBillingCustomers(
        {
          ...(custSearch.trim() ? { search: custSearch.trim() } : {}),
          ...(custPlan !== 'all' ? { plan: custPlan } : {}),
          page: 1,
          page_size: 50,
        },
        { signal },
      ),
    enabled: tab === 'customers',
  })

  const subsQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-subs', subPlanFilter, subStatusFilter],
    queryFn: ({ signal }) =>
      adminApi.listBillingSubscriptions(
        {
          ...(subPlanFilter !== 'all' ? { plan: subPlanFilter } : {}),
          ...(subStatusFilter !== 'all' ? { status: subStatusFilter } : {}),
          page: 1,
          page_size: 50,
        },
        { signal },
      ),
    enabled: tab === 'subscriptions',
  })

  const manageMutation = useMutation({
    mutationFn: (payload) => adminApi.manageBillingSubscription(payload),
    onSuccess: () => {
      setErrorMsg('')
      setManageError('')
      setNotice('Subscription updated and recorded in audit logs.')
      setManageTarget(null)
      setManageReason('')
      setManageStartsAt('')
      setManageCustomExpiry('')
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'business-overview'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-subs'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-customers'] })
    },
    onError: (err) => {
      // Preserve modal inputs on error
      setManageError(formatApiError(err, 'Subscription action failed.'))
    },
  })

  const data = overviewQuery.data
  const ov = data?.overview || {}
  const rev = data?.revenue || {}
  const usage = data?.usage || {}
  const ops = data?.operations || {}
  const plans = plansQuery.data?.items || []
  const approachingLimits = ops.customers_approaching_limits || []

  const activeActionMeta =
    MANAGE_ACTIONS.find((a) => a.value === manageAction) || MANAGE_ACTIONS[0]

  function openManageModal(target, defaultAction = 'extend', defaultPlanId = '') {
    setManageTarget(target)
    setManageAction(defaultAction)
    setManagePlanId(defaultPlanId || plans[0]?.id || '')
    setManageDuration('1')
    setManageStartsAt('')
    setManageCustomExpiry('')
    setManageEffectiveMode('immediate')
    setManageReason('')
    setManageError('')
  }

  function handleManageSubmit(e) {
    e.preventDefault()
    if (!manageTarget) return
    if (activeActionMeta.needsPlan && !managePlanId) {
      setManageError('Please select a target plan for this action.')
      return
    }
    if (manageAction === 'custom_expiry' && !manageCustomExpiry) {
      setManageError('Please choose a custom expiry date.')
      return
    }
    if (manageReason.trim().length < 3) {
      setManageError('Audit reason must be at least 3 characters.')
      return
    }
    setManageError('')
    const payload = {
      workspace_id: manageTarget.workspace_id,
      action: manageAction,
      effective_mode: manageEffectiveMode,
      reason: manageReason.trim(),
    }
    if (activeActionMeta.needsPlan) payload.plan_id = managePlanId
    if (activeActionMeta.hasDuration && manageDuration) {
      payload.duration_months = Number(manageDuration)
    }
    if (manageStartsAt) {
      payload.starts_at = new Date(manageStartsAt).toISOString()
    }
    if (manageAction === 'custom_expiry' && manageCustomExpiry) {
      payload.custom_expires_at = new Date(manageCustomExpiry).toISOString()
    }
    manageMutation.mutate(payload)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Business Overview"
        subtitle="Real-time global platform metrics, verified BDT revenue, customers, subscriptions, and usage."
        action={
          <button
            type="button"
            onClick={() => {
              overviewQuery.refetch()
              if (tab === 'customers') customersQuery.refetch()
              if (tab === 'subscriptions') subsQuery.refetch()
            }}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        }
      />

      {errorMsg && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {errorMsg}
          </span>
          <button type="button" onClick={() => setErrorMsg('')} className="underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}
      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-subtle)', borderColor: 'var(--border-strong)' }}
        >
          <span className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice('')} className="underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {/* Navigation Tabs */}
      <div
        role="tablist"
        aria-label="Business Overview sections"
        className="flex flex-wrap gap-2 border-b pb-3"
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        {[
          { id: 'overview', label: 'Overview & Revenue' },
          { id: 'customers', label: 'Customer Management' },
          { id: 'subscriptions', label: 'Subscription Management' },
          { id: 'usage', label: 'Platform Usage' },
          { id: 'operations', label: 'Operations' },
        ].map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer ${
              tab === t.id ? 'mj-btn-primary' : 'mj-btn-secondary'
            }`}
          >
            {t.label}
          </button>
        ))}
        <Link
          to="/admin/payments"
          className="ml-auto self-center text-xs font-medium hover:underline"
          style={{ color: 'var(--text-secondary)' }}
        >
          Payment Queue &amp; Settings →
        </Link>
      </div>

      {overviewQuery.isLoading && !data ? (
        <TableSkeleton rows={5} columns={4} />
      ) : tab === 'overview' ? (
        <div className="space-y-5">
          {/* Core Business KPIs */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Registered Users" value={ov.total_users ?? 0} />
            <StatCard label="Workspaces" value={ov.total_workspaces ?? 0} />
            <StatCard label="Connected Pages" value={ov.total_connected_pages ?? 0} />
            <StatCard label="Active Subscriptions" value={ov.active_subscriptions ?? 0} />
            <StatCard label="Free Plan Users" value={ov.free_plan_users ?? 0} />
            <StatCard label="Pro Subscribers" value={ov.pro_subscribers ?? 0} />
            <StatCard label="Ultra Subscribers" value={ov.ultra_subscribers ?? 0} />
            <StatCard label="Business Subscribers" value={ov.business_subscribers ?? 0} />
            <StatCard label="Expired Subscriptions" value={ov.expired_subscriptions ?? 0} />
            <StatCard label="Suspended Subscriptions" value={ov.suspended_subscriptions ?? 0} />
            <StatCard label="Pending Payments" value={ov.pending_payments ?? 0} />
            <StatCard label="Approved Payments" value={ov.approved_payments ?? 0} />
            <StatCard label="Rejected Payments" value={ov.rejected_payments ?? 0} />
          </div>

          {/* Revenue Analytics (Approved only) */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Total Verified Revenue" value={formatBdt(rev.total_verified_revenue)} />
            <StatCard label="Current Month Revenue" value={formatBdt(rev.current_month_revenue)} />
            <StatCard label="Previous Month Revenue" value={formatBdt(rev.previous_month_revenue)} />
            <StatCard label="MRR (Active Paid)" value={formatBdt(rev.mrr)} />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <section className="mj-surface rounded-xl p-4 space-y-2 lg:col-span-6">
              <h3 className="text-sm font-semibold">Monthly Verified Revenue (Last 6 Months)</h3>
              {(rev.monthly_series || []).length === 0 ? (
                <p className="py-10 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                  No verified revenue series yet.
                </p>
              ) : (
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={rev.monthly_series}
                      margin={{ top: 8, right: 8, left: -12, bottom: 0 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                      <XAxis
                        dataKey="month"
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        tickFormatter={(v) => String(v).slice(-5)}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <RechartsTooltip content={<MonoTooltip formatVal={formatBdt} />} />
                      <Bar
                        dataKey="revenue"
                        name="Revenue"
                        fill="var(--chart-series-1)"
                        radius={[6, 6, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-3 lg:col-span-3">
              <h3 className="text-sm font-semibold">Revenue by Plan</h3>
              {(rev.by_plan || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No verified revenue yet.</p>
              ) : (
                <ul className="space-y-2 text-xs tabular-nums">
                  {rev.by_plan.map((r) => (
                    <li key={r.plan} className="flex justify-between">
                      <span style={{ color: 'var(--text-secondary)' }}>{r.plan}</span>
                      <span className="font-semibold">{formatBdt(r.revenue)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-3 lg:col-span-3">
              <h3 className="text-sm font-semibold">Revenue by Method</h3>
              {(rev.by_payment_method || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No verified payments yet.</p>
              ) : (
                <ul className="space-y-2 text-xs tabular-nums">
                  {rev.by_payment_method.map((r) => (
                    <li key={r.method} className="flex justify-between">
                      <span style={{ color: 'var(--text-secondary)' }}>{r.method}</span>
                      <span className="font-semibold">{formatBdt(r.revenue)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      ) : tab === 'customers' ? (
        <div className="space-y-4">
          <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5"
                style={{ color: 'var(--text-muted)' }}
                aria-hidden="true"
              />
              <input
                type="text"
                aria-label="Search customers"
                value={custSearch}
                onChange={(e) => setCustSearch(e.target.value)}
                placeholder="Search customer email, name, or workspace..."
                className="mj-input w-full rounded-lg py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <select
              aria-label="Filter customers by plan"
              value={custPlan}
              onChange={(e) => setCustPlan(e.target.value)}
              className="mj-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="all">All Plans</option>
              <option value="free">Free</option>
              <option value="pro">Pro</option>
              <option value="ultra">Ultra</option>
              <option value="business">Business</option>
            </select>
          </div>
          {customersQuery.isLoading ? (
            <TableSkeleton rows={4} columns={6} />
          ) : (customersQuery.data?.items || []).length === 0 ? (
            <EmptyState title="No customers found" description="Adjust your search or filter." />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr
                    className="border-b text-[11px] uppercase"
                    style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  >
                    <th className="py-2 pr-3 font-medium">Customer</th>
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Sub Status</th>
                    <th className="py-2 pr-3 font-medium">Expiry</th>
                    <th className="py-2 pr-3 font-medium">Usage Breakdown</th>
                    <th className="py-2 pr-3 font-medium">Registered</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {customersQuery.data.items.map((c) => (
                    <tr key={c.id} className="border-b align-top" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3">
                        <p className="font-medium">{c.full_name || '—'}</p>
                        <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{c.email}</p>
                      </td>
                      <td className="py-2.5 pr-3">{c.workspace_name || '—'}</td>
                      <td className="py-2.5 pr-3 font-medium">{c.plan_name}</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge
                          status={statusBadgeType(c.subscription_status)}
                          label={c.subscription_status}
                        />
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap" style={{ color: 'var(--text-muted)' }}>
                        {formatDate(c.subscription_expires_at)}
                      </td>
                      <td className="py-2.5 pr-3">
                        <UsageBreakdownCell row={c} />
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap" style={{ color: 'var(--text-muted)' }}>
                        {formatDate(c.created_at)}
                      </td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() =>
                            openManageModal(
                              { workspace_id: c.workspace_id, workspace_name: c.workspace_name },
                              'assign_plan',
                              c.plan_id ||
                                plans.find((p) => p.slug === c.plan_slug)?.id ||
                                plans[0]?.id ||
                                '',
                            )
                          }
                          className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                        >
                          Manage
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : tab === 'subscriptions' ? (
        <div className="space-y-4">
          <div className="mj-surface flex flex-wrap gap-3 rounded-xl p-3">
            <select
              aria-label="Filter subscriptions by plan"
              value={subPlanFilter}
              onChange={(e) => setSubPlanFilter(e.target.value)}
              className="mj-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="all">All Plans</option>
              <option value="free">Free</option>
              <option value="pro">Pro</option>
              <option value="ultra">Ultra</option>
              <option value="business">Business</option>
            </select>
            <select
              aria-label="Filter subscriptions by status"
              value={subStatusFilter}
              onChange={(e) => setSubStatusFilter(e.target.value)}
              className="mj-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="all">All Statuses</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
              <option value="expired">Expired</option>
              <option value="cancelled">Cancelled</option>
              <option value="pending">Pending</option>
            </select>
          </div>
          {subsQuery.isLoading ? (
            <TableSkeleton rows={4} columns={6} />
          ) : (subsQuery.data?.items || []).length === 0 ? (
            <EmptyState
              title="No subscriptions yet"
              description="Workspace subscriptions will appear here."
            />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr
                    className="border-b text-[11px] uppercase"
                    style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  >
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Start</th>
                    <th className="py-2 pr-3 font-medium">Expiry</th>
                    <th className="py-2 pr-3 font-medium">Usage Breakdown</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {subsQuery.data.items.map((s) => (
                    <tr key={s.id} className="border-b align-top" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3 font-medium">{s.workspace_name || '—'}</td>
                      <td className="py-2.5 pr-3">{s.plan_name || '—'}</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge
                          status={statusBadgeType(s.is_suspended ? 'suspended' : s.status)}
                          label={s.is_suspended ? 'suspended' : s.status}
                        />
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap" style={{ color: 'var(--text-muted)' }}>
                        {formatDate(s.starts_at)}
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap" style={{ color: 'var(--text-muted)' }}>
                        {formatDate(s.expires_at)}
                      </td>
                      <td className="py-2.5 pr-3">
                        <UsageBreakdownCell row={s} />
                      </td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() =>
                            openManageModal(
                              { workspace_id: s.workspace_id, workspace_name: s.workspace_name },
                              'extend',
                              s.plan_id || '',
                            )
                          }
                          className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                        >
                          Manage
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : tab === 'usage' ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
            <StatCard label="Comments Processed" value={usage.total_comments_processed ?? 0} />
            <StatCard label="Messenger Replies" value={usage.total_messenger_replies ?? 0} />
            <StatCard label="AI Replies" value={usage.total_ai_replies ?? 0} />
            <StatCard label="Automation Runs" value={usage.total_automation_executions ?? 0} />
            <StatCard label="Scheduled Posts" value={usage.total_scheduled_posts ?? 0} />
            <StatCard label="Team Members Total" value={usage.team_members_total ?? 0} />
          </div>
          <section className="mj-surface rounded-xl p-4 space-y-2">
            <h3 className="text-sm font-semibold">Daily Activity (Last 14 Days)</h3>
            {(usage.daily_activity || []).length === 0 ? (
              <p className="py-10 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                No daily activity recorded yet.
              </p>
            ) : (
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={usage.daily_activity}
                    margin={{ top: 8, right: 8, left: -18, bottom: 0 }}
                  >
                    <defs>
                      <linearGradient id="mjAdminActivityFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--chart-series-1)" stopOpacity={0.14} />
                        <stop offset="95%" stopColor="var(--chart-series-1)" stopOpacity={0.01} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                    <XAxis
                      dataKey="date"
                      tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                      tickFormatter={(v) => String(v).slice(-5)}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <RechartsTooltip content={<MonoTooltip />} />
                    <Area
                      type="monotone"
                      dataKey="count"
                      name="Actions"
                      stroke="var(--chart-series-1)"
                      strokeWidth={2}
                      fill="url(#mjAdminActivityFill)"
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Top Workspaces by Usage</h3>
              {(usage.by_workspace || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No usage recorded yet.</p>
              ) : (
                <ul className="space-y-1.5 text-xs tabular-nums">
                  {usage.by_workspace.map((w) => (
                    <li key={w.workspace_id} className="flex justify-between">
                      <span style={{ color: 'var(--text-secondary)' }}>{w.workspace}</span>
                      <span className="font-semibold">{w.total_actions}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Workspaces by Plan</h3>
              <ul className="space-y-1.5 text-xs tabular-nums">
                {(usage.by_plan || []).map((p) => (
                  <li key={p.plan} className="flex justify-between">
                    <span style={{ color: 'var(--text-secondary)' }}>{p.plan}</span>
                    <span className="font-semibold">{p.subscribers}</span>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {(ops.system_alerts || []).length > 0 && (
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">System Alerts</h3>
              <ul className="space-y-1.5 text-xs">
                {ops.system_alerts.map((a, idx) => (
                  <li key={idx} className="flex items-center gap-2" style={{ color: 'var(--text-secondary)' }}>
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{a.message}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="mj-surface rounded-xl p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Customers Approaching Limits (≥ 80%)</h3>
              <span className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                {approachingLimits.length} workspace(s)
              </span>
            </div>
            {approachingLimits.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No customers are currently at or above 80% of their plan limits.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr
                      className="border-b text-[11px] uppercase"
                      style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                    >
                      <th className="py-2 pr-3 font-medium">Workspace</th>
                      <th className="py-2 pr-3 font-medium">Plan</th>
                      <th className="py-2 pr-3 font-medium">Metric</th>
                      <th className="py-2 pr-3 font-medium">Usage</th>
                      <th className="py-2 font-medium text-right">Percent</th>
                    </tr>
                  </thead>
                  <tbody>
                    {approachingLimits.map((item, idx) => (
                      <tr
                        key={`${item.workspace_id || idx}-${item.metric || idx}`}
                        className="border-b tabular-nums"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        <td className="py-2 pr-3 font-medium">{item.workspace_name || item.workspace || '—'}</td>
                        <td className="py-2 pr-3" style={{ color: 'var(--text-secondary)' }}>
                          {item.plan_name || item.plan || '—'}
                        </td>
                        <td className="py-2 pr-3" style={{ color: 'var(--text-secondary)' }}>
                          {item.label || item.metric_label || item.metric || '—'}
                        </td>
                        <td className="py-2 pr-3">
                          {Number(item.used ?? 0).toLocaleString()} / {Number(item.limit ?? 0).toLocaleString()}
                        </td>
                        <td className="py-2 text-right font-semibold">
                          {Number(item.percent ?? Math.round((Number(item.used ?? 0) / Math.max(1, Number(item.limit ?? 1))) * 100))}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Pending Payment Approvals</h3>
              {(ops.pending_approvals || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No pending payments.</p>
              ) : (
                <ul className="space-y-2 text-xs tabular-nums">
                  {ops.pending_approvals.map((p) => (
                    <li
                      key={p.id}
                      className="flex justify-between gap-2 border-b pb-1.5"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    >
                      <span>{p.workspace_name} · {p.plan_name}</span>
                      <span className="font-mono">{formatBdt(p.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Expiring Subscriptions (7 Days)</h3>
              {(ops.expiring_subscriptions || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No subscriptions expiring soon.</p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {ops.expiring_subscriptions.map((s) => (
                    <li
                      key={s.id}
                      className="flex justify-between gap-2 border-b pb-1.5"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    >
                      <span>{s.workspace_name} · {s.plan_name}</span>
                      <span style={{ color: 'var(--text-muted)' }}>{formatDate(s.expires_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Recent Customer Registrations</h3>
              {(ops.recent_registrations || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No users yet.</p>
              ) : (
                <ul className="space-y-1.5 text-xs">
                  {ops.recent_registrations.map((u) => (
                    <li key={u.id} className="flex justify-between gap-2">
                      <span className="truncate">{u.email}</span>
                      <span style={{ color: 'var(--text-muted)' }}>{formatDate(u.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Recent Subscription Events</h3>
              {(ops.recent_subscription_changes || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No events yet.</p>
              ) : (
                <ul className="space-y-1.5 text-xs">
                  {ops.recent_subscription_changes.map((ev) => (
                    <li key={ev.id} className="flex justify-between gap-2">
                      <span className="truncate">{ev.workspace_name || '—'} · {ev.event_type}</span>
                      <span style={{ color: 'var(--text-muted)' }}>{formatDate(ev.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      )}

      {/* Expanded Admin Plan Control Modal */}
      <Modal
        open={Boolean(manageTarget)}
        title={manageTarget ? `Admin Plan Control — ${manageTarget.workspace_name}` : 'Admin Plan Control'}
        subtitle="All manual subscription changes are recorded in AdminAuditLog and SubscriptionEvent."
        onClose={() => {
          setManageError('')
          setManageTarget(null)
        }}
        maxWidthClass="max-w-lg"
      >
        {manageTarget && (
          <form className="space-y-3 text-xs" onSubmit={handleManageSubmit}>
            {manageError && (
              <div
                id="admin-manage-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{manageError}</span>
              </div>
            )}

            <div>
              <label
                htmlFor="admin-manage-action"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Action
              </label>
              <select
                id="admin-manage-action"
                value={manageAction}
                onChange={(e) => setManageAction(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              >
                {MANAGE_ACTIONS.map((a) => (
                  <option key={a.value} value={a.value}>
                    {a.label}
                  </option>
                ))}
              </select>
            </div>

            {activeActionMeta.needsPlan && (
              <div>
                <label
                  htmlFor="admin-manage-plan"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Target Plan
                </label>
                <select
                  id="admin-manage-plan"
                  required
                  value={managePlanId}
                  onChange={(e) => setManagePlanId(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                >
                  <option value="">Select plan...</option>
                  {plans.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({formatBdt(p.monthly_price)}/month)
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {activeActionMeta.hasDuration && (
                <div>
                  <label
                    htmlFor="admin-manage-duration"
                    className="mb-1 block font-medium"
                    style={{ color: 'var(--text-secondary)' }}
                  >
                    Duration (Months)
                  </label>
                  <input
                    id="admin-manage-duration"
                    type="number"
                    min={1}
                    max={36}
                    value={manageDuration}
                    onChange={(e) => setManageDuration(e.target.value)}
                    className="mj-input w-full rounded-lg px-3 py-2 text-xs tabular-nums"
                  />
                </div>
              )}

              <div>
                <label
                  htmlFor="admin-manage-effective"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Effective Mode
                </label>
                <select
                  id="admin-manage-effective"
                  value={manageEffectiveMode}
                  onChange={(e) => setManageEffectiveMode(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                >
                  <option value="immediate">Immediate</option>
                  <option value="next_cycle">Next Billing Cycle</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="admin-manage-starts-at"
                  className="mb-1 block font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  Starts At (optional)
                </label>
                <input
                  id="admin-manage-starts-at"
                  type="datetime-local"
                  value={manageStartsAt}
                  onChange={(e) => setManageStartsAt(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>

              {manageAction === 'custom_expiry' && (
                <div>
                  <label
                    htmlFor="admin-manage-expiry"
                    className="mb-1 block font-medium"
                    style={{ color: 'var(--text-secondary)' }}
                  >
                    Custom Expiry Date (required)
                  </label>
                  <input
                    id="admin-manage-expiry"
                    type="datetime-local"
                    required
                    value={manageCustomExpiry}
                    onChange={(e) => setManageCustomExpiry(e.target.value)}
                    className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                  />
                </div>
              )}
            </div>

            <div>
              <label
                htmlFor="admin-manage-reason"
                className="mb-1 block font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Audit Reason (required)
              </label>
              <textarea
                id="admin-manage-reason"
                rows={3}
                required
                minLength={3}
                aria-describedby={manageError ? 'admin-manage-error' : undefined}
                value={manageReason}
                onChange={(e) => setManageReason(e.target.value)}
                placeholder="Document why this manual change is being performed..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setManageTarget(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={manageMutation.isPending || manageReason.trim().length < 3}
                className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {manageMutation.isPending ? 'Applying...' : 'Apply Audited Action'}
              </button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  )
}
