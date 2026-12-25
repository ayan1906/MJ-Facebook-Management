import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, RefreshCw, Search } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminWorkspacesPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [detail, setDetail] = useState(null)

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'workspaces', { search, statusFilter, page }],
    queryFn: ({ signal }) =>
      adminApi.listWorkspaces(
        { search: search || undefined, status: statusFilter, page, page_size: 20 },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
    placeholderData: keepPreviousData,
  })

  const statusMutation = useMutation({
    mutationFn: ({ id, status }) => adminApi.updateWorkspaceStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'workspaces'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'dashboard'] })
    },
  })

  const items = data?.items || []

  async function handleInspect(id) {
    const res = await adminApi.getWorkspaceDetail(id)
    setDetail(res)
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Workspaces"
        subtitle="Inspect and manage tenant workspaces across the platform."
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

      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row">
        <div className="relative flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4"
            style={{ color: 'var(--text-muted)' }}
          />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            placeholder="Search workspace name..."
            className="mj-input w-full rounded-lg py-1.5 pl-9 pr-3 text-sm"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value)
            setPage(1)
          }}
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Statuses</option>
          <option value="active">Active</option>
          <option value="suspended">Suspended</option>
        </select>
      </div>

      {isError && (
        <div
          className="flex items-center justify-between rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{error?.response?.data?.detail || 'Failed to load workspaces.'}</span>
          <button type="button" onClick={() => refetch()} className="rounded-md border border-current px-2.5 py-1 text-xs cursor-pointer">
            Retry
          </button>
        </div>
      )}

      {isLoading && !data ? (
        <TableSkeleton rows={5} columns={7} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Building2}
          title="No workspaces found"
          description="Workspaces appear here when users register."
        />
      ) : (
        <div className="mj-surface overflow-x-auto rounded-xl">
          <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
            <thead
              className="text-[11px] font-semibold uppercase tracking-wider"
              style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}
            >
              <tr>
                <th className="px-4 py-3">Workspace</th>
                <th className="px-4 py-3">Owner</th>
                <th className="px-4 py-3">Members</th>
                <th className="px-4 py-3">Pages</th>
                <th className="px-4 py-3">Automations</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
              {items.map((ws) => (
                <tr key={ws.id} style={{ borderColor: 'var(--border-subtle)' }}>
                  <td className="px-4 py-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                    {ws.name}
                  </td>
                  <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {ws.owner_email || '—'}
                  </td>
                  <td className="px-4 py-3 text-xs">{ws.member_count}</td>
                  <td className="px-4 py-3 text-xs">{ws.connected_pages}</td>
                  <td className="px-4 py-3 text-xs">{ws.active_automations}</td>
                  <td className="px-4 py-3">
                    <StatusBadge status={ws.status === 'active' ? 'success' : 'failed'} label={ws.status} />
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleInspect(ws.id)}
                        className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                      >
                        Details
                      </button>
                      <button
                        type="button"
                        disabled={statusMutation.isPending}
                        onClick={() =>
                          statusMutation.mutate({
                            id: ws.id,
                            status: ws.status === 'active' ? 'suspended' : 'active',
                          })
                        }
                        className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer disabled:opacity-50"
                      >
                        {ws.status === 'active' ? 'Suspend' : 'Activate'}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {detail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="mj-surface w-full max-w-lg rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">{detail.workspace.name}</h2>
              <button
                type="button"
                onClick={() => setDetail(null)}
                className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
              >
                Close
              </button>
            </div>
            <div className="mj-surface-subtle rounded-lg p-3 text-xs space-y-1">
              <p>Status: {detail.workspace.status}</p>
              <p>Members: {detail.members.length}</p>
              <p>Pages: {detail.pages.length}</p>
              <p>Replies logged: {detail.usage.total_replies_logged}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
