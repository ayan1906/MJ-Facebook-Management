import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Receipt } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminBillingPage({ initialTab = 'plans', title = 'Billing & Plans' }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState(initialTab)
  const [newPlan, setNewPlan] = useState({ code: '', name: '', daily_reply_limit: 500 })

  const { data, isLoading } = useQuery({
    queryKey: ['admin', user?.id, 'billing'],
    queryFn: async ({ signal }) => {
      const [p, s] = await Promise.all([
        adminApi.listPlans({ signal }),
        adminApi.listSubscriptions(undefined, { signal }),
      ])
      return { plans: p.items || [], subscriptions: s.items || [] }
    },
    staleTime: STALE_TIME.SETTINGS,
  })

  const createPlanMutation = useMutation({
    mutationFn: (payload) => adminApi.createPlan(payload),
    onSuccess: () => {
      setNewPlan({ code: '', name: '', daily_reply_limit: 500 })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing'] })
    },
  })

  const toggleSubMutation = useMutation({
    mutationFn: ({ id, status }) => adminApi.updateSubscription(id, { status }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'billing'] })
    },
  })

  const plans = data?.plans || []
  const subscriptions = data?.subscriptions || []

  function handleCreatePlan(e) {
    e.preventDefault()
    if (!newPlan.code.trim() || !newPlan.name.trim()) return
    createPlanMutation.mutate(newPlan)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        subtitle="Manage subscription plans, limits, and customer subscription statuses."
      />

      <div className="flex flex-wrap gap-2 border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { id: 'plans', label: 'Subscription Plans' },
          { id: 'subscriptions', label: 'Customer Subscriptions' },
          { id: 'payments', label: 'Payment History' },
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

      {isLoading && !data ? (
        <TableSkeleton rows={4} columns={4} />
      ) : tab === 'plans' ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <form onSubmit={handleCreatePlan} className="mj-surface space-y-3 rounded-xl p-4 lg:col-span-4 self-start">
            <h2 className="text-sm font-semibold">Create Plan</h2>
            <input
              type="text"
              value={newPlan.code}
              onChange={(e) => setNewPlan((s) => ({ ...s, code: e.target.value }))}
              placeholder="Plan code (e.g. growth)"
              required
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
            <input
              type="text"
              value={newPlan.name}
              onChange={(e) => setNewPlan((s) => ({ ...s, name: e.target.value }))}
              placeholder="Plan name"
              required
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
            <input
              type="number"
              value={newPlan.daily_reply_limit}
              onChange={(e) => setNewPlan((s) => ({ ...s, daily_reply_limit: Number(e.target.value) }))}
              min={1}
              required
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={createPlanMutation.isPending}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Plan
            </button>
          </form>

          <div className="space-y-3 lg:col-span-8">
            {plans.length === 0 ? (
              <EmptyState icon={Receipt} title="No plans configured" description="Create your first subscription plan on the left." />
            ) : (
              plans.map((p) => (
                <div key={p.id} className="mj-surface flex items-center justify-between rounded-xl p-4">
                  <div>
                    <p className="text-sm font-semibold">{p.name}</p>
                    <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                      Code: {p.code} · Limit: {p.daily_reply_limit} replies/day
                    </p>
                  </div>
                  <StatusBadge status={p.is_active ? 'success' : 'disconnected'} label={p.is_active ? 'Active' : 'Inactive'} />
                </div>
              ))
            )}
          </div>
        </div>
      ) : tab === 'subscriptions' ? (
        subscriptions.length === 0 ? (
          <EmptyState icon={Receipt} title="No customer subscriptions" description="Workspace subscriptions will appear here." />
        ) : (
          <div className="mj-surface overflow-x-auto rounded-xl">
            <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
              <thead className="text-[11px] uppercase" style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}>
                <tr>
                  <th className="px-4 py-3">Workspace</th>
                  <th className="px-4 py-3">Plan</th>
                  <th className="px-4 py-3">Daily Limit</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                {subscriptions.map((sub) => (
                  <tr key={sub.id} style={{ borderColor: 'var(--border-subtle)' }}>
                    <td className="px-4 py-3 font-medium">{sub.workspace_name || sub.workspace_id}</td>
                    <td className="px-4 py-3 text-xs capitalize">{sub.plan_name}</td>
                    <td className="px-4 py-3 text-xs">{sub.daily_reply_limit}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={sub.status === 'active' ? 'success' : 'failed'} label={sub.status} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        disabled={toggleSubMutation.isPending}
                        onClick={() =>
                          toggleSubMutation.mutate({
                            id: sub.id,
                            status: sub.status === 'active' ? 'suspended' : 'active',
                          })
                        }
                        className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                      >
                        {sub.status === 'active' ? 'Suspend' : 'Activate'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : (
        <EmptyState
          icon={Receipt}
          title="Payment gateway not yet connected"
          description="Payment history will appear here once payment gateway integration is enabled in a future phase."
        />
      )}
    </div>
  )
}
