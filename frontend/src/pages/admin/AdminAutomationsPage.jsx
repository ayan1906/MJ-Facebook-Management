import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Bot, MessageSquare, MessagesSquare, RefreshCw } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import StatusBadge from '../../components/StatusBadge'
import { CardGridSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminAutomationsPage({ mode = 'all', title = 'All Automations' }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'automations'],
    queryFn: ({ signal }) => adminApi.getAutomations({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const actionMutation = useMutation({
    mutationFn: ({ pageId, action }) => adminApi.controlAutomation(pageId, action),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'automations'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'dashboard'] })
    },
  })

  const summary = data?.summary || {}
  const items = data?.items || []
  const errors = data?.recent_errors || []

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        subtitle="Control page-level automations and inspect recent failures."
        action={
          <button
            type="button"
            onClick={() => refetch()}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        }
      />

      {isError && (
        <div
          className="flex items-center justify-between rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{error?.response?.data?.detail || 'Failed to load automations.'}</span>
          <button type="button" onClick={() => refetch()} className="rounded-md border border-current px-2.5 py-1 text-xs cursor-pointer">
            Retry
          </button>
        </div>
      )}

      {isLoading && !data ? (
        <CardGridSkeleton count={6} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
            <StatCard label="Total" value={summary.total_automations ?? 0} icon={Bot} />
            <StatCard label="Active" value={summary.active_automations ?? 0} icon={Bot} />
            <StatCard label="Paused" value={summary.paused_automations ?? 0} icon={Bot} />
            <StatCard label="Failed Logs" value={summary.failed_automations ?? 0} icon={AlertTriangle} />
            <StatCard label="Messages" value={summary.messages_processed ?? 0} icon={MessagesSquare} />
            <StatCard label="Comments" value={summary.comments_processed ?? 0} icon={MessageSquare} />
          </div>

          {mode !== 'failed' && (
            items.length === 0 ? (
              <EmptyState
                icon={Bot}
                title="No automations configured"
                description="Page automations will appear when Facebook Pages are connected."
              />
            ) : (
              <div className="mj-surface overflow-x-auto rounded-xl">
                <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
                  <thead
                    className="text-[11px] font-semibold uppercase tracking-wider"
                    style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}
                  >
                    <tr>
                      <th className="px-4 py-3">Page</th>
                      <th className="px-4 py-3">Workspace</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Control</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                    {items.map((item) => (
                      <tr key={item.id} style={{ borderColor: 'var(--border-subtle)' }}>
                        <td className="px-4 py-3 font-medium">{item.page_name}</td>
                        <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                          {item.workspace_name || '—'}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge
                            status={item.status === 'active' ? 'success' : item.status === 'disabled' ? 'failed' : 'pending'}
                            label={item.status}
                          />
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex gap-2">
                            {item.status === 'active' ? (
                              <button
                                type="button"
                                disabled={actionMutation.isPending}
                                onClick={() => actionMutation.mutate({ pageId: item.id, action: 'pause' })}
                                className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                              >
                                Pause
                              </button>
                            ) : (
                              <button
                                type="button"
                                disabled={actionMutation.isPending}
                                onClick={() => actionMutation.mutate({ pageId: item.id, action: 'resume' })}
                                className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                              >
                                Resume
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={actionMutation.isPending}
                              onClick={() => actionMutation.mutate({ pageId: item.id, action: 'disable' })}
                              className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                            >
                              Disable
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}

          <section className="mj-surface rounded-xl p-4">
            <h2 className="mb-3 text-sm font-semibold">Recent Failed Automations</h2>
            {errors.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No failed automation logs recorded.
              </p>
            ) : (
              <ul className="divide-y text-xs" style={{ borderColor: 'var(--border-subtle)' }}>
                {errors.map((err) => (
                  <li key={err.id} className="flex items-center justify-between py-2.5">
                    <div>
                      <span className="font-medium">{err.platform}</span>
                      <span className="mx-2 opacity-40">·</span>
                      <span style={{ color: 'var(--text-secondary)' }}>{err.error_message}</span>
                    </div>
                    <span style={{ color: 'var(--text-muted)' }}>
                      {new Date(err.created_at).toLocaleString()}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  )
}
