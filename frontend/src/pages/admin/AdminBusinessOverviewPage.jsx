import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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

function formatBdt(val) {
  return `৳${Number(val ?? 0).toLocaleString('en-US', { maximumFractionDigits: 2 })}`
}

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

function statusBadgeType(status) {
  if (status === 'active' || status === 'approved') return 'connected'
  if (status === 'pending' || status === 'free_fallback') return 'pending'
  if (status === 'rejected' || status === 'expired' || status === 'cancelled' || status === 'suspended')
    return 'failed'
  return 'neutral'
}

function MiniBarChart({ items, labelKey, valueKey, formatVal }) {
  const maxVal = Math.max(1, ...items.map((i) => Number(i[valueKey] || 0)))
  return (
    <div className="flex items-end gap-2 h-32 pt-2">
      {items.map((item) => {
        const val = Number(item[valueKey] || 0)
        const h = Math.max(val > 0 ? 8 : 2, Math.round((val / maxVal) * 100))
        return (
          <div key={item[labelKey]} className="flex-1 min-w-0 flex flex-col items-center gap-1">
            <span className="text-[10px] truncate" style={{ color: 'var(--text-muted)' }}>
              {formatVal ? formatVal(val) : val}
            </span>
            <div className="w-full flex items-end justify-center h-20">
              <div
                className="w-full max-w-[32px] rounded-t transition-all"
                style={{
                  height: `${h}%`,
                  backgroundColor: val > 0 ? 'var(--bg-inverse)' : 'var(--bg-subtle)',
                }}
              />
            </div>
            <span className="text-[10px] truncate max-w-full" style={{ color: 'var(--text-muted)' }}>
              {String(item[labelKey]).slice(-5)}
            </span>
          </div>
        )
      })}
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
  const [manageReason, setManageReason] = useState('')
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
      setNotice('Subscription updated and recorded in audit logs.')
      setManageTarget(null)
      setManageReason('')
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'business-overview'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-subs'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing-customers'] })
    },
    onError: (err) => setErrorMsg(err?.response?.data?.detail || 'Subscription action failed.'),
  })

  const data = overviewQuery.data
  const ov = data?.overview || {}
  const rev = data?.revenue || {}
  const usage = data?.usage || {}
  const ops = data?.operations || {}
  const plans = plansQuery.data?.items || []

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
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        }
      />

      {errorMsg && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {errorMsg}
          </span>
          <button type="button" onClick={() => setErrorMsg('')} className="underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}
      {notice && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-subtle)', borderColor: 'var(--border-strong)' }}
        >
          <span className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice('')} className="underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { id: 'overview', label: 'Overview & Revenue' },
          { id: 'customers', label: 'Customer Management' },
          { id: 'subscriptions', label: 'Subscription Management' },
          { id: 'usage', label: 'Platform Usage' },
          { id: 'operations', label: 'Operations' },
        ].map((t) => (
          <button
            key={t.id}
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
              <MiniBarChart
                items={rev.monthly_series || []}
                labelKey="month"
                valueKey="revenue"
                formatVal={(v) => (v > 0 ? formatBdt(v) : '0')}
              />
            </section>
            <section className="mj-surface rounded-xl p-4 space-y-3 lg:col-span-3">
              <h3 className="text-sm font-semibold">Revenue by Plan</h3>
              {(rev.by_plan || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No verified revenue yet.</p>
              ) : (
                <ul className="space-y-2 text-xs">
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
                <ul className="space-y-2 text-xs">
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
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5" style={{ color: 'var(--text-muted)' }} />
              <input
                type="text"
                value={custSearch}
                onChange={(e) => setCustSearch(e.target.value)}
                placeholder="Search customer email, name, or workspace..."
                className="mj-input w-full rounded-lg py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <select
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
            <TableSkeleton rows={4} columns={5} />
          ) : (customersQuery.data?.items || []).length === 0 ? (
            <EmptyState title="No customers found" description="Adjust your search or filter." />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    <th className="py-2 pr-3 font-medium">Customer</th>
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Sub Status</th>
                    <th className="py-2 pr-3 font-medium">Expiry</th>
                    <th className="py-2 pr-3 font-medium">Pages</th>
                    <th className="py-2 pr-3 font-medium">Registered</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {customersQuery.data.items.map((c) => (
                    <tr key={c.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3">
                        <p className="font-medium">{c.full_name || '—'}</p>
                        <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{c.email}</p>
                      </td>
                      <td className="py-2.5 pr-3">{c.workspace_name || '—'}</td>
                      <td className="py-2.5 pr-3 font-medium">{c.plan_name}</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge status={statusBadgeType(c.subscription_status)} label={c.subscription_status} />
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>{formatDate(c.subscription_expires_at)}</td>
                      <td className="py-2.5 pr-3">{c.connected_pages}</td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>{formatDate(c.created_at)}</td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setManageTarget({ workspace_id: c.workspace_id, workspace_name: c.workspace_name })
                            setManageAction('activate_complimentary')
                            setManagePlanId(plans[0]?.id || '')
                            setManageReason('')
                          }}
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
            <select value={subPlanFilter} onChange={(e) => setSubPlanFilter(e.target.value)} className="mj-input rounded-lg px-3 py-1.5 text-xs">
              <option value="all">All Plans</option>
              <option value="free">Free</option>
              <option value="pro">Pro</option>
              <option value="ultra">Ultra</option>
              <option value="business">Business</option>
            </select>
            <select value={subStatusFilter} onChange={(e) => setSubStatusFilter(e.target.value)} className="mj-input rounded-lg px-3 py-1.5 text-xs">
              <option value="all">All Statuses</option>
              <option value="active">Active</option>
              <option value="expired">Expired</option>
              <option value="cancelled">Cancelled</option>
              <option value="pending">Pending</option>
            </select>
          </div>
          {subsQuery.isLoading ? (
            <TableSkeleton rows={4} columns={5} />
          ) : (subsQuery.data?.items || []).length === 0 ? (
            <EmptyState title="No subscriptions yet" description="Workspace subscriptions will appear here." />
          ) : (
            <div className="mj-surface overflow-x-auto rounded-xl p-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    <th className="py-2 pr-3 font-medium">Workspace</th>
                    <th className="py-2 pr-3 font-medium">Plan</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Start</th>
                    <th className="py-2 pr-3 font-medium">Expiry</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {subsQuery.data.items.map((s) => (
                    <tr key={s.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                      <td className="py-2.5 pr-3 font-medium">{s.workspace_name || '—'}</td>
                      <td className="py-2.5 pr-3">{s.plan_name || '—'}</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge status={statusBadgeType(s.status)} label={s.status} />
                      </td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>{formatDate(s.starts_at)}</td>
                      <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>{formatDate(s.expires_at)}</td>
                      <td className="py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setManageTarget({ workspace_id: s.workspace_id, workspace_name: s.workspace_name })
                            setManageAction('extend')
                            setManagePlanId(s.plan_id || '')
                            setManageReason('')
                          }}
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
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatCard label="Comments Processed" value={usage.total_comments_processed ?? 0} />
            <StatCard label="Messenger Replies" value={usage.total_messenger_replies ?? 0} />
            <StatCard label="AI Replies" value={usage.total_ai_replies ?? 0} />
            <StatCard label="Automation Runs" value={usage.total_automation_executions ?? 0} />
            <StatCard label="Scheduled Posts" value={usage.total_scheduled_posts ?? 0} />
          </div>
          <section className="mj-surface rounded-xl p-4 space-y-2">
            <h3 className="text-sm font-semibold">Daily Activity (Last 14 Days)</h3>
            <MiniBarChart items={usage.daily_activity || []} labelKey="date" valueKey="count" />
          </section>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Top Workspaces by Usage</h3>
              {(usage.by_workspace || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No usage recorded yet.</p>
              ) : (
                <ul className="space-y-1.5 text-xs">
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
              <ul className="space-y-1.5 text-xs">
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
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>{a.message}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-4 space-y-2">
              <h3 className="text-sm font-semibold">Pending Payment Approvals</h3>
              {(ops.pending_approvals || []).length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No pending payments.</p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {ops.pending_approvals.map((p) => (
                    <li key={p.id} className="flex justify-between gap-2 border-b pb-1.5" style={{ borderColor: 'var(--border-subtle)' }}>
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
                    <li key={s.id} className="flex justify-between gap-2 border-b pb-1.5" style={{ borderColor: 'var(--border-subtle)' }}>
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

      {/* Audited Manual Subscription Management Modal */}
      <Modal
        open={Boolean(manageTarget)}
        title={manageTarget ? `Manage Subscription — ${manageTarget.workspace_name}` : 'Manage Subscription'}
        onClose={() => setManageTarget(null)}
      >
        {manageTarget && (
          <form
            className="space-y-3 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              manageMutation.mutate({
                workspace_id: manageTarget.workspace_id,
                action: manageAction,
                plan_id: manageAction === 'activate_complimentary' ? managePlanId || null : null,
                reason: manageReason.trim(),
              })
            }}
          >
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Action
              </label>
              <select
                value={manageAction}
                onChange={(e) => setManageAction(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-1.5 text-xs"
              >
                <option value="extend">Extend Active Subscription (+1 Month)</option>
                <option value="activate_complimentary">Activate Complimentary Override (Audited)</option>
                <option value="suspend">Suspend Active Subscription</option>
                <option value="cancel">Cancel Active Subscription</option>
              </select>
            </div>
            {manageAction === 'activate_complimentary' && (
              <div>
                <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Plan
                </label>
                <select
                  required
                  value={managePlanId}
                  onChange={(e) => setManagePlanId(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-1.5 text-xs"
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
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Audit Reason (required)
              </label>
              <textarea
                rows={2}
                required
                minLength={3}
                value={manageReason}
                onChange={(e) => setManageReason(e.target.value)}
                placeholder="Document why this manual change is being performed..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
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
