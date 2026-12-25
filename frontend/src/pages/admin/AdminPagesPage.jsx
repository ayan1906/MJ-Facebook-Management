import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, Search, Share2 } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminPagesPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'pages', { search }],
    queryFn: ({ signal }) => adminApi.listPages({ search: search || undefined }, { signal }),
    staleTime: STALE_TIME.LIST,
    placeholderData: keepPreviousData,
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, automation_enabled }) => adminApi.togglePageAutomation(id, automation_enabled),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'pages'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'automations'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'dashboard'] })
    },
  })

  const disconnectMutation = useMutation({
    mutationFn: (id) => adminApi.disconnectPage(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'pages'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'automations'] })
    },
  })

  const items = data?.items || []

  return (
    <div className="space-y-4">
      <PageHeader
        title="Connected Facebook Pages"
        subtitle="Global overview of connected pages and automation state."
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

      <div className="mj-surface rounded-xl p-3">
        <div className="relative">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4"
            style={{ color: 'var(--text-muted)' }}
          />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search page name or Page ID..."
            className="mj-input w-full rounded-lg py-1.5 pl-9 pr-3 text-sm"
          />
        </div>
      </div>

      {isError && (
        <div
          className="flex items-center justify-between rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{error?.response?.data?.detail || 'Failed to load pages.'}</span>
          <button type="button" onClick={() => refetch()} className="rounded-md border border-current px-2.5 py-1 text-xs cursor-pointer">
            Retry
          </button>
        </div>
      )}

      {isLoading && !data ? (
        <TableSkeleton rows={5} columns={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Share2}
          title="No connected Facebook Pages"
          description="Pages will appear here once customers connect them."
        />
      ) : (
        <div className="mj-surface overflow-x-auto rounded-xl">
          <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
            <thead
              className="text-[11px] font-semibold uppercase tracking-wider"
              style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}
            >
              <tr>
                <th className="px-4 py-3">Page Name</th>
                <th className="px-4 py-3">Page ID</th>
                <th className="px-4 py-3">Workspace</th>
                <th className="px-4 py-3">Connection</th>
                <th className="px-4 py-3">Automation</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
              {items.map((p) => (
                <tr key={p.id} style={{ borderColor: 'var(--border-subtle)' }}>
                  <td className="px-4 py-3 font-medium">{p.name}</td>
                  <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-muted)' }}>
                    {p.fb_page_id}
                  </td>
                  <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {p.workspace_name || '—'}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      status={p.is_connected ? 'connected' : 'disconnected'}
                      label={p.is_connected ? 'Connected' : 'Disconnected'}
                    />
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      status={p.automation_enabled ? 'auto' : 'pending'}
                      label={p.automation_enabled ? 'Active' : 'Paused'}
                    />
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex gap-2">
                      <button
                        type="button"
                        disabled={toggleMutation.isPending}
                        onClick={() =>
                          toggleMutation.mutate({
                            id: p.id,
                            automation_enabled: !p.automation_enabled,
                          })
                        }
                        className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                      >
                        {p.automation_enabled ? 'Pause' : 'Resume'}
                      </button>
                      {p.is_connected && (
                        <button
                          type="button"
                          disabled={disconnectMutation.isPending}
                          onClick={() => disconnectMutation.mutate(p.id)}
                          className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                        >
                          Disable
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
