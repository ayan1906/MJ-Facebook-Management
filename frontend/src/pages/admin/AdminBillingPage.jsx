import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, Pencil, RefreshCw, Search, Settings2 } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import Modal from '../../components/Modal'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

function formatBdt(amount) {
  const num = Number(amount ?? 0)
  return `৳${num.toLocaleString('en-US', { maximumFractionDigits: 2 })}`
}

function formatDate(iso) {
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

function methodLabel(code) {
  if (code === 'bkash') return 'bKash'
  if (code === 'nagad') return 'Nagad'
  if (code === 'ific_bank') return 'IFIC Bank Transfer'
  return code || '—'
}

const PLAN_LIMIT_FIELDS = [
  { key: 'pages', label: 'Connected Pages' },
  { key: 'comments_per_day', label: 'Comments / Day' },
  { key: 'messenger_per_day', label: 'Messenger / Day' },
  { key: 'team_members', label: 'Team Members' },
  { key: 'scheduled_posts_per_month', label: 'Scheduled Posts / Month' },
  { key: 'automation_rules', label: 'Automation Rules' },
  { key: 'reply_history_days', label: 'Reply History Days' },
]

const PLAN_FEATURE_FIELDS = [
  { key: 'comment_auto_reply', label: 'Comment Auto Reply' },
  { key: 'messenger_auto_reply', label: 'Messenger Auto Reply' },
  { key: 'ai_reply_byok', label: 'AI Reply (BYOK)' },
  { key: 'lead_capture', label: 'Lead Capture' },
  { key: 'priority_support', label: 'Priority Support' },
  { key: 'unlimited_scheduled_posts', label: 'Unlimited Scheduled Posts' },
]

function statusBadgeType(status) {
  if (status === 'approved' || status === 'active') return 'connected'
  if (status === 'pending') return 'pending'
  if (status === 'rejected' || status === 'expired' || status === 'cancelled') return 'failed'
  return 'neutral'
}

export default function AdminBillingPage({ initialTab = 'payments', title = 'Admin Billing' }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const normalizedInitial =
    initialTab === 'subscriptions' ? 'payments' : initialTab === 'plans' ? 'plans' : initialTab
  const [tab, setTab] = useState(normalizedInitial)
  const [statusFilter, setStatusFilter] = useState('all')
  const [methodFilter, setMethodFilter] = useState('all')
  const [searchTxn, setSearchTxn] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [notice, setNotice] = useState('')

  // Review modal state
  const [selectedPaymentId, setSelectedPaymentId] = useState(null)
  const [adminNote, setAdminNote] = useState('')
  const [rejectionReason, setRejectionReason] = useState('')
  const [invoiceSearch, setInvoiceSearch] = useState('')
  const [selectedInvoiceId, setSelectedInvoiceId] = useState(null)

  // Payment method edit state
  const [editingMethod, setEditingMethod] = useState(null)
  const [methodDraft, setMethodDraft] = useState({})

  // Plan edit state
  const [editingPlan, setEditingPlan] = useState(null)
  const [planDraft, setPlanDraft] = useState(null)
  const [planError, setPlanError] = useState('')

  const overviewQuery = useQuery({
    queryKey: ['admin', user?.id, 'business-overview'],
    queryFn: ({ signal }) => adminApi.getBusinessOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const paymentsQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-payments', statusFilter, methodFilter, searchTxn],
    queryFn: ({ signal }) =>
      adminApi.listAdminPayments(
        {
          ...(statusFilter !== 'all' ? { status: statusFilter } : {}),
          ...(methodFilter !== 'all' ? { payment_method: methodFilter } : {}),
          ...(searchTxn.trim() ? { search: searchTxn.trim() } : {}),
          page: 1,
          page_size: 50,
        },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
  })

  const detailQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-payment-detail', selectedPaymentId],
    queryFn: ({ signal }) => adminApi.getAdminPaymentDetail(selectedPaymentId, { signal }),
    enabled: Boolean(selectedPaymentId),
  })

  const methodsQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-payment-methods'],
    queryFn: ({ signal }) => adminApi.listAdminPaymentMethods({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const plansQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-plans'],
    queryFn: ({ signal }) => adminApi.listBillingPlans({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const invoicesQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-invoices', invoiceSearch],
    queryFn: ({ signal }) =>
      adminApi.listAdminInvoices(
        {
          ...(invoiceSearch.trim() ? { search: invoiceSearch.trim() } : {}),
          page: 1,
          page_size: 50,
        },
        { signal },
      ),
    enabled: tab === 'invoices',
  })

  const invoiceDetailQuery = useQuery({
    queryKey: ['admin', user?.id, 'billing-invoice-detail', selectedInvoiceId],
    queryFn: ({ signal }) => adminApi.getAdminInvoiceDetail(selectedInvoiceId, { signal }),
    enabled: Boolean(selectedInvoiceId),
  })

  function invalidateBilling() {
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-payments'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-payment-detail'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-payment-methods'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-plans'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-invoices'] })
    queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'business-overview'] })
  }

  const approveMutation = useMutation({
    mutationFn: ({ id, note }) => adminApi.approveAdminPayment(id, note),
    onSuccess: (res) => {
      setErrorMsg('')
      setNotice(res?.message || 'Payment approved and subscription activated.')
      setAdminNote('')
      invalidateBilling()
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to approve payment.'),
  })

  const rejectMutation = useMutation({
    mutationFn: ({ id, reason, note }) =>
      adminApi.rejectAdminPayment(id, { rejection_reason: reason, admin_note: note || null }),
    onSuccess: (res) => {
      setErrorMsg('')
      setNotice(res?.message || 'Payment rejected.')
      setRejectionReason('')
      setAdminNote('')
      invalidateBilling()
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Failed to reject payment.'),
  })

  const updateMethodMutation = useMutation({
    mutationFn: ({ code, payload }) => adminApi.updateAdminPaymentMethod(code, payload),
    onSuccess: () => {
      setErrorMsg('')
      setNotice('Payment method settings updated.')
      setEditingMethod(null)
      setMethodDraft({})
      invalidateBilling()
    },
    onError: (err) =>
      setErrorMsg(err?.response?.data?.detail || 'Failed to update payment method.'),
  })

  const updatePlanMutation = useMutation({
    mutationFn: ({ id, payload }) => adminApi.updateBillingPlan(id, payload),
    onSuccess: (updated) => {
      setErrorMsg('')
      setPlanError('')
      setNotice(
        `${updated?.name || 'Plan'} updated. New limits and features apply immediately to all workspaces on this plan.`,
      )
      setEditingPlan(null)
      setPlanDraft(null)
      invalidateBilling()
      queryClient.invalidateQueries({ queryKey: ['billing', 'plans'] })
      queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes('billing-usage') })
      queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes('billing-subscription') })
    },
    onError: (err) => {
      setPlanError(err?.response?.data?.detail || 'Failed to update subscription plan.')
    },
  })

  function openEditPlan(plan) {
    setPlanError('')
    setEditingPlan(plan)
    setPlanDraft({
      name: plan.name || '',
      description: plan.description || '',
      monthly_price: String(plan.monthly_price ?? 0),
      sort_order: String(plan.sort_order ?? 0),
      is_active: Boolean(plan.is_active),
      is_public: Boolean(plan.is_public),
      limits: PLAN_LIMIT_FIELDS.reduce((acc, f) => {
        acc[f.key] = String(plan.limits?.[f.key] ?? 0)
        return acc
      }, {}),
      features: PLAN_FEATURE_FIELDS.reduce((acc, f) => {
        acc[f.key] = Boolean(plan.features?.[f.key])
        return acc
      }, {}),
    })
  }

  const ov = overviewQuery.data?.overview || {}
  const rev = overviewQuery.data?.revenue || {}
  const payments = paymentsQuery.data?.items || []
  const paymentDetail = detailQuery.data || null
  const methods = methodsQuery.data?.items || []
  const plans = plansQuery.data?.items || []

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        subtitle="Review manual payments, configure bKash/Nagad/IFIC accounts, and inspect plan catalog."
        action={
          <button
            type="button"
            onClick={invalidateBilling}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        }
      />

      {/* Payment Overview KPIs (Real DB Data) */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <StatCard label="Pending" value={ov.pending_payments ?? 0} />
        <StatCard label="Approved" value={ov.approved_payments ?? 0} />
        <StatCard label="Rejected" value={ov.rejected_payments ?? 0} />
        <StatCard label="Verified Revenue" value={formatBdt(rev.total_verified_revenue ?? 0)} />
        <StatCard label="Active Subs" value={ov.active_subscriptions ?? 0} />
        <StatCard label="Expired Subs" value={ov.expired_subscriptions ?? 0} />
      </div>

      {errorMsg && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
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

      {notice && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <div className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" />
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

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { id: 'payments', label: 'Payment Queue' },
          { id: 'invoices', label: 'Invoices' },
          { id: 'methods', label: 'Payment Methods' },
          { id: 'plans', label: 'Plan Overview' },
        ].map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer ${
              tab === item.id ? 'mj-btn-primary' : 'mj-btn-secondary'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'payments' && (
        <div className="space-y-4">
          <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5"
                style={{ color: 'var(--text-muted)' }}
              />
              <input
                type="text"
                value={searchTxn}
                onChange={(e) => setSearchTxn(e.target.value)}
                placeholder="Search Transaction ID..."
                className="mj-input w-full rounded-lg py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              aria-label="Filter payment status"
              className="mj-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="all">All Statuses</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
            <select
              value={methodFilter}
              onChange={(e) => setMethodFilter(e.target.value)}
              aria-label="Filter payment method"
              className="mj-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="all">All Methods</option>
              <option value="bkash">bKash</option>
              <option value="nagad">Nagad</option>
              <option value="ific_bank">IFIC Bank Transfer</option>
            </select>
          </div>

          {paymentsQuery.isLoading && !paymentsQuery.data ? (
            <TableSkeleton rows={4} columns={6} />
          ) : payments.length === 0 ? (
            <EmptyState
              title="No manual payments found"
              description="Submitted customer payments matching your filters will appear here."
            />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    <th className="py-2 pr-3 font-medium">Workspace / Customer</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Amount</th>
                    <th className="py-2 pr-3 font-medium">Method</th>
                    <th className="py-2 pr-3 font-medium">Transaction ID</th>
                    <th className="py-2 pr-3 font-medium">Proof</th>
                    <th className="py-2 pr-3 font-medium">Submitted</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {payments.map((p) => (
                    <tr key={p.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3">
                        <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                          {p.workspace_name || '—'}
                        </p>
                        <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {p.customer?.email || '—'}
                        </p>
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-primary)' }}>
                        {p.plan?.name || '—'}
                      </td>
                      <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                        {formatBdt(p.amount)}
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-secondary)' }}>
                        {methodLabel(p.payment_method)}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[11px]" style={{ color: 'var(--text-primary)' }}>
                        {p.transaction_id}
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                        {p.has_proof ? 'Key attached' : 'None'}
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                        {formatDate(p.submitted_at)}
                      </td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge status={statusBadgeType(p.status)} label={p.status} />
                      </td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedPaymentId(p.id)
                            setAdminNote('')
                            setRejectionReason('')
                          }}
                          className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer"
                        >
                          {p.status === 'pending' ? 'Review' : 'Details'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'invoices' && (
        <div className="space-y-4">
          <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5"
                style={{ color: 'var(--text-muted)' }}
              />
              <input
                type="text"
                value={invoiceSearch}
                onChange={(e) => setInvoiceSearch(e.target.value)}
                placeholder="Search invoice #, transaction ID, or workspace..."
                className="mj-input w-full rounded-lg py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              Immutable snapshots (PDF export deferred)
            </span>
          </div>
          {invoicesQuery.isLoading ? (
            <TableSkeleton rows={4} columns={6} />
          ) : (invoicesQuery.data?.items || []).length === 0 ? (
            <EmptyState
              title="No invoices found"
              description="Approved payments automatically generate immutable invoices here."
            />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    <th className="py-2 pr-3 font-medium">Invoice #</th>
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Amount</th>
                    <th className="py-2 pr-3 font-medium">TrxID</th>
                    <th className="py-2 pr-3 font-medium">Issued</th>
                    <th className="py-2 text-right font-medium">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {invoicesQuery.data.items.map((inv) => (
                    <tr key={inv.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3 font-mono font-medium">{inv.invoice_number}</td>
                      <td className="py-2.5 pr-3">{inv.workspace_name || '—'}</td>
                      <td className="py-2.5 pr-3">{inv.plan_name || '—'}</td>
                      <td className="py-2.5 pr-3 font-medium">{formatBdt(inv.amount)}</td>
                      <td className="py-2.5 pr-3 font-mono text-[11px]">{inv.transaction_id || '—'}</td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>{formatDate(inv.issued_at)}</td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => setSelectedInvoiceId(inv.id)}
                          className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                        >
                          Details
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'methods' && (
        <div className="space-y-3">
          {methodsQuery.isLoading && !methodsQuery.data ? (
            <TableSkeleton rows={3} columns={3} />
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              {methods.map((m) => (
                <div key={m.method_code} className="mj-surface flex flex-col justify-between rounded-xl p-4 space-y-3">
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {m.display_name}
                      </h3>
                      <StatusBadge
                        status={m.is_enabled && m.is_configured ? 'connected' : 'disconnected'}
                        label={m.is_enabled ? 'Enabled' : 'Disabled'}
                      />
                    </div>
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Code: <span className="font-mono">{m.method_code}</span> · Order {m.sort_order}
                    </p>
                    <div className="mj-surface-subtle rounded-lg p-2.5 text-xs space-y-1">
                      <p style={{ color: 'var(--text-muted)' }}>Account Identifier</p>
                      <p className="font-mono font-medium" style={{ color: 'var(--text-primary)' }}>
                        {m.account_identifier || 'Not configured'}
                      </p>
                      <p className="pt-1" style={{ color: 'var(--text-muted)' }}>
                        Instructions
                      </p>
                      <p style={{ color: 'var(--text-secondary)' }}>
                        {m.instructions || 'No instructions set yet.'}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingMethod(m)
                      setMethodDraft({
                        display_name: m.display_name || '',
                        account_identifier: m.account_identifier || '',
                        instructions: m.instructions || '',
                        sort_order: m.sort_order ?? 0,
                        is_enabled: Boolean(m.is_enabled),
                      })
                    }}
                    className="mj-btn-secondary inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                  >
                    <Settings2 className="h-3.5 w-3.5" />
                    Configure
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'plans' && (
        <div className="space-y-3">
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Edit plan pricing, limits, and features. Saved changes apply immediately to customer
            subscription views and quota enforcement without modifying historical invoices.
          </p>
          {plansQuery.isLoading && !plansQuery.data ? (
            <TableSkeleton rows={4} columns={4} />
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
              {plans.map((p) => (
                <div
                  key={p.id}
                  className="mj-surface flex flex-col justify-between rounded-xl p-4 space-y-3 text-xs"
                >
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {p.name}
                      </h3>
                      <StatusBadge
                        status={p.is_active ? 'connected' : 'disconnected'}
                        label={`${p.active_subscribers} active`}
                      />
                    </div>
                    <p className="text-xl font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                      {formatBdt(p.monthly_price)}
                      <span className="text-xs font-normal" style={{ color: 'var(--text-muted)' }}>
                        /month
                      </span>
                    </p>
                    {p.description && (
                      <p className="text-[11px] leading-relaxed" style={{ color: 'var(--text-muted)' }}>
                        {p.description}
                      </p>
                    )}
                    <ul className="space-y-1 tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                      {PLAN_LIMIT_FIELDS.map((f) => (
                        <li key={f.key} className="flex items-center justify-between gap-2">
                          <span>{f.label}</span>
                          <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                            {p.limits?.[f.key] === -1
                              ? 'Unlimited'
                              : p.limits?.[f.key] === 0
                                ? 'Not included'
                                : p.limits?.[f.key]}
                          </span>
                        </li>
                      ))}
                    </ul>
                    <div
                      className="flex flex-wrap gap-1 border-t pt-2"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    >
                      {PLAN_FEATURE_FIELDS.filter((f) => Boolean(p.features?.[f.key])).map((f) => (
                        <span
                          key={f.key}
                          className="rounded border px-1.5 py-0.5 text-[10px]"
                          style={{
                            backgroundColor: 'var(--bg-subtle)',
                            borderColor: 'var(--border-subtle)',
                            color: 'var(--text-secondary)',
                          }}
                        >
                          {f.label}
                        </span>
                      ))}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => openEditPlan(p)}
                    className="mj-btn-secondary inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
                  >
                    <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Edit Plan</span>
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Payment Review Modal */}
      <Modal
        open={Boolean(selectedPaymentId)}
        title="Payment Review"
        onClose={() => setSelectedPaymentId(null)}
      >
        {detailQuery.isLoading || !paymentDetail ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Loading payment details...
          </p>
        ) : (
          <div className="space-y-4 text-xs">
            <div className="mj-surface-subtle grid grid-cols-2 gap-2.5 rounded-lg p-3">
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Workspace</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {paymentDetail.workspace_name || '—'}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Customer</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {paymentDetail.customer?.email || '—'}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Plan &amp; Amount</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {paymentDetail.plan?.name} · {formatBdt(paymentDetail.amount)}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Method</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {methodLabel(paymentDetail.payment_method)}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Transaction ID</p>
                <p className="font-mono font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {paymentDetail.transaction_id}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Sender Ref</p>
                <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  {paymentDetail.sender_reference || '—'}
                </p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Status</p>
                <StatusBadge status={statusBadgeType(paymentDetail.status)} label={paymentDetail.status} />
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Proof Key</p>
                <p className="font-mono text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                  {paymentDetail.payment_proof_storage_key || 'None'}
                </p>
              </div>
            </div>

            {paymentDetail.status === 'pending' ? (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                    Admin Review Note (required to approve)
                  </label>
                  <textarea
                    rows={2}
                    value={adminNote}
                    onChange={(e) => setAdminNote(e.target.value)}
                    placeholder="e.g. Verified in merchant statement..."
                    className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                    Rejection Reason (required to reject — visible to customer)
                  </label>
                  <textarea
                    rows={2}
                    value={rejectionReason}
                    onChange={(e) => setRejectionReason(e.target.value)}
                    placeholder="e.g. Transaction ID not found or amount mismatch..."
                    className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                  />
                </div>
                <div className="flex flex-wrap justify-end gap-2">
                  <button
                    type="button"
                    disabled={
                      rejectMutation.isPending ||
                      approveMutation.isPending ||
                      !rejectionReason.trim()
                    }
                    onClick={() =>
                      rejectMutation.mutate({
                        id: paymentDetail.id,
                        reason: rejectionReason.trim(),
                        note: adminNote.trim(),
                      })
                    }
                    className="mj-btn-secondary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
                  >
                    {rejectMutation.isPending ? 'Rejecting...' : 'Reject Payment'}
                  </button>
                  <button
                    type="button"
                    disabled={
                      approveMutation.isPending ||
                      rejectMutation.isPending ||
                      !adminNote.trim()
                    }
                    onClick={() =>
                      approveMutation.mutate({
                        id: paymentDetail.id,
                        note: adminNote.trim(),
                      })
                    }
                    className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
                  >
                    {approveMutation.isPending ? 'Approving...' : 'Approve & Activate'}
                  </button>
                </div>
              </div>
            ) : (
              <div className="mj-surface-subtle rounded-lg p-3 space-y-1">
                <p style={{ color: 'var(--text-muted)' }}>
                  Reviewed: {formatDate(paymentDetail.reviewed_at)} by {paymentDetail.reviewer_email || '—'}
                </p>
                {paymentDetail.admin_note && (
                  <p style={{ color: 'var(--text-secondary)' }}>
                    <strong>Admin Note:</strong> {paymentDetail.admin_note}
                  </p>
                )}
                {paymentDetail.rejection_reason && (
                  <p style={{ color: 'var(--text-secondary)' }}>
                    <strong>Rejection Reason:</strong> {paymentDetail.rejection_reason}
                  </p>
                )}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Admin Invoice Detail Modal */}
      <Modal
        open={Boolean(selectedInvoiceId)}
        title={invoiceDetailQuery.data ? `Invoice ${invoiceDetailQuery.data.invoice_number}` : 'Invoice Details'}
        onClose={() => setSelectedInvoiceId(null)}
      >
        {invoiceDetailQuery.isLoading || !invoiceDetailQuery.data ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>Loading invoice...</p>
        ) : (
          <div className="mj-surface-subtle grid grid-cols-2 gap-2.5 rounded-lg p-3 text-xs">
            <div><p style={{ color: 'var(--text-muted)' }}>Issued By</p><p className="font-medium">{invoiceDetailQuery.data.business_name || '—'}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Status</p><StatusBadge status="connected" label={invoiceDetailQuery.data.status} /></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Workspace</p><p className="font-medium">{invoiceDetailQuery.data.workspace_name || '—'}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Customer</p><p className="font-medium">{invoiceDetailQuery.data.customer_email || '—'}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Plan</p><p className="font-medium">{invoiceDetailQuery.data.plan_name || '—'}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Amount</p><p className="font-semibold">{formatBdt(invoiceDetailQuery.data.amount)} {invoiceDetailQuery.data.currency}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Method</p><p className="font-medium">{methodLabel(invoiceDetailQuery.data.payment_method)}</p></div>
            <div><p style={{ color: 'var(--text-muted)' }}>Transaction ID</p><p className="font-mono text-[11px]">{invoiceDetailQuery.data.transaction_id || '—'}</p></div>
            <div className="col-span-2"><p style={{ color: 'var(--text-muted)' }}>Billing Period</p><p className="font-medium">{formatDate(invoiceDetailQuery.data.billing_period_start)} – {formatDate(invoiceDetailQuery.data.billing_period_end)}</p></div>
          </div>
        )}
      </Modal>

      {/* Edit Subscription Plan Modal */}
      <Modal
        open={Boolean(editingPlan && planDraft)}
        title={editingPlan ? `Edit ${editingPlan.name} Plan` : 'Edit Plan'}
        subtitle="Use -1 for Unlimited and 0 for Not included. Changes apply in real time."
        maxWidthClass="max-w-xl"
        onClose={() => {
          setEditingPlan(null)
          setPlanDraft(null)
          setPlanError('')
        }}
      >
        {editingPlan && planDraft && (
          <form
            className="space-y-4 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              const parsedLimits = {}
              for (const f of PLAN_LIMIT_FIELDS) {
                const raw = String(planDraft.limits[f.key] ?? '').trim()
                if (raw === '' || !/^-?\d+$/.test(raw)) {
                  setPlanError(`${f.label} must be a whole integer (-1 for Unlimited, 0 for Not included).`)
                  return
                }
                const num = Number.parseInt(raw, 10)
                if (num < -1 || num > 10_000_000) {
                  setPlanError(`${f.label} must be between -1 and 10,000,000.`)
                  return
                }
                parsedLimits[f.key] = num
              }
              const parsedPrice = Number(planDraft.monthly_price)
              if (Number.isNaN(parsedPrice) || parsedPrice < 0) {
                setPlanError('Monthly price must be 0 or greater.')
                return
              }
              const isFreeSlug = (editingPlan.slug || '').toLowerCase() === 'free'
              if (isFreeSlug && parsedPrice !== 0) {
                setPlanError('The Free plan monthly price must remain ৳0.')
                return
              }
              setPlanError('')
              updatePlanMutation.mutate({
                id: editingPlan.id,
                payload: {
                  name: planDraft.name.trim(),
                  description: planDraft.description.trim() || null,
                  monthly_price: parsedPrice,
                  sort_order: Number(planDraft.sort_order) || 0,
                  is_active: isFreeSlug ? true : Boolean(planDraft.is_active),
                  is_public: Boolean(planDraft.is_public),
                  limits: parsedLimits,
                  features: planDraft.features,
                },
              })
            }}
          >
            {planError && (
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
                <span>{planError}</span>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="edit-plan-name" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Plan Name
                </label>
                <input
                  id="edit-plan-name"
                  type="text"
                  required
                  maxLength={80}
                  value={planDraft.name}
                  onChange={(e) => setPlanDraft((d) => ({ ...d, name: e.target.value }))}
                  className="mj-input w-full rounded-lg px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label htmlFor="edit-plan-price" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Monthly Price (BDT)
                </label>
                <input
                  id="edit-plan-price"
                  type="number"
                  min={0}
                  step="0.01"
                  required
                  disabled={(editingPlan.slug || '').toLowerCase() === 'free'}
                  value={planDraft.monthly_price}
                  onChange={(e) => setPlanDraft((d) => ({ ...d, monthly_price: e.target.value }))}
                  className="mj-input w-full rounded-lg px-3 py-1.5 text-xs tabular-nums disabled:opacity-60"
                />
              </div>
            </div>

            <div>
              <label htmlFor="edit-plan-desc" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Description
              </label>
              <textarea
                id="edit-plan-desc"
                rows={2}
                maxLength={1000}
                value={planDraft.description}
                onChange={(e) => setPlanDraft((d) => ({ ...d, description: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div className="space-y-2">
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Usage Limits (-1 = Unlimited, 0 = Not included)
              </p>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                {PLAN_LIMIT_FIELDS.map((f) => (
                  <div key={f.key}>
                    <label
                      htmlFor={`edit-plan-limit-${f.key}`}
                      className="mb-1 block text-[11px]"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {f.label}
                    </label>
                    <input
                      id={`edit-plan-limit-${f.key}`}
                      type="number"
                      min={-1}
                      max={10000000}
                      step={1}
                      required
                      value={planDraft.limits[f.key]}
                      onChange={(e) =>
                        setPlanDraft((d) => ({
                          ...d,
                          limits: { ...d.limits, [f.key]: e.target.value },
                        }))
                      }
                      className="mj-input w-full rounded-lg px-3 py-1.5 text-xs tabular-nums"
                    />
                  </div>
                ))}
                <div>
                  <label
                    htmlFor="edit-plan-sort"
                    className="mb-1 block text-[11px]"
                    style={{ color: 'var(--text-secondary)' }}
                  >
                    Sort Order
                  </label>
                  <input
                    id="edit-plan-sort"
                    type="number"
                    min={0}
                    max={100}
                    value={planDraft.sort_order}
                    onChange={(e) => setPlanDraft((d) => ({ ...d, sort_order: e.target.value }))}
                    className="mj-input w-full rounded-lg px-3 py-1.5 text-xs tabular-nums"
                  />
                </div>
              </div>
            </div>

            <div className="space-y-2">
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Included Features
              </p>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {PLAN_FEATURE_FIELDS.map((f) => (
                  <label
                    key={f.key}
                    className="mj-surface-subtle flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer"
                    style={{ color: 'var(--text-primary)' }}
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(planDraft.features[f.key])}
                      onChange={(e) =>
                        setPlanDraft((d) => ({
                          ...d,
                          features: { ...d.features, [f.key]: e.target.checked },
                        }))
                      }
                    />
                    <span>{f.label}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-5 pt-1">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={(editingPlan.slug || '').toLowerCase() === 'free'}
                  checked={Boolean(planDraft.is_active)}
                  onChange={(e) => setPlanDraft((d) => ({ ...d, is_active: e.target.checked }))}
                />
                <span style={{ color: 'var(--text-primary)' }}>Active</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(planDraft.is_public)}
                  onChange={(e) => setPlanDraft((d) => ({ ...d, is_public: e.target.checked }))}
                />
                <span style={{ color: 'var(--text-primary)' }}>Visible to customers (Public)</span>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => {
                  setEditingPlan(null)
                  setPlanDraft(null)
                  setPlanError('')
                }}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={updatePlanMutation.isPending}
                className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {updatePlanMutation.isPending ? 'Saving...' : 'Save Plan Changes'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* Edit Payment Method Modal */}
      <Modal
        open={Boolean(editingMethod)}
        title={editingMethod ? `Configure ${editingMethod.display_name}` : 'Configure Payment Method'}
        onClose={() => setEditingMethod(null)}
      >
        {editingMethod && (
          <form
            className="space-y-3 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              updateMethodMutation.mutate({
                code: editingMethod.method_code,
                payload: {
                  display_name: methodDraft.display_name?.trim(),
                  account_identifier: methodDraft.account_identifier?.trim() || null,
                  instructions: methodDraft.instructions?.trim() || null,
                  sort_order: Number(methodDraft.sort_order) || 0,
                  is_enabled: Boolean(methodDraft.is_enabled),
                },
              })
            }}
          >
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Display Name
              </label>
              <input
                type="text"
                required
                value={methodDraft.display_name || ''}
                onChange={(e) => setMethodDraft((d) => ({ ...d, display_name: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Account Identifier (phone / merchant / bank account)
              </label>
              <input
                type="text"
                value={methodDraft.account_identifier || ''}
                onChange={(e) =>
                  setMethodDraft((d) => ({ ...d, account_identifier: e.target.value }))
                }
                placeholder="Enter your real account number or merchant ID"
                className="mj-input w-full rounded-lg px-3 py-1.5 text-xs font-mono"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Customer Payment Instructions
              </label>
              <textarea
                rows={3}
                value={methodDraft.instructions || ''}
                onChange={(e) => setMethodDraft((d) => ({ ...d, instructions: e.target.value }))}
                placeholder="Explain how customers should send the exact monthly BDT amount..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Sort Order
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={methodDraft.sort_order ?? 0}
                  onChange={(e) => setMethodDraft((d) => ({ ...d, sort_order: e.target.value }))}
                  className="mj-input w-full rounded-lg px-3 py-1.5 text-xs"
                />
              </div>
              <label className="flex items-center gap-2 self-end pb-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(methodDraft.is_enabled)}
                  onChange={(e) => setMethodDraft((d) => ({ ...d, is_enabled: e.target.checked }))}
                />
                <span style={{ color: 'var(--text-primary)' }}>Enabled for customers</span>
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditingMethod(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={updateMethodMutation.isPending}
                className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {updateMethodMutation.isPending ? 'Saving...' : 'Save Configuration'}
              </button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  )
}
