import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, Search, Trash2, Users } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminUsersPage({ initialStatus = 'all', title = 'All Users' }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState(initialStatus)
  const [planFilter, setPlanFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [selectedDetail, setSelectedDetail] = useState(null)
  const [confirmDeleteUser, setConfirmDeleteUser] = useState(null)

  const queryKey = ['admin', user?.id, 'users', { search, statusFilter, planFilter, page }]

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey,
    queryFn: ({ signal }) =>
      adminApi.listUsers(
        {
          search: search || undefined,
          status: statusFilter,
          plan: planFilter,
          page,
          page_size: 20,
        },
        { signal },
      ),
    staleTime: STALE_TIME.LIST,
    placeholderData: keepPreviousData,
  })

  const statusMutation = useMutation({
    mutationFn: ({ id, status }) => adminApi.updateUserStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'users'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'dashboard'] })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => adminApi.deleteUser(id),
    onSuccess: () => {
      setConfirmDeleteUser(null)
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'users'] })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'dashboard'] })
    },
  })

  const items = data?.items || []
  const total = data?.total || 0
  const totalPages = Math.max(1, Math.ceil(total / 20))

  async function handleInspect(userId) {
    const detail = await adminApi.getUserDetail(userId)
    setSelectedDetail(detail)
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={title}
        subtitle={`Manage platform accounts (${total} matching users).`}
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

      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center">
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
            placeholder="Search by name or email..."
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
          <option value="deleted">Deleted</option>
        </select>

        <select
          value={planFilter}
          onChange={(e) => {
            setPlanFilter(e.target.value)
            setPage(1)
          }}
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Plans</option>
          <option value="free">Free</option>
          <option value="starter">Starter</option>
          <option value="growth">Growth</option>
        </select>
      </div>

      {isError && (
        <div
          className="flex items-center justify-between rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{error?.response?.data?.detail || 'Failed to load users.'}</span>
          <button
            type="button"
            onClick={() => refetch()}
            className="rounded-md border border-current px-2.5 py-1 text-xs cursor-pointer"
          >
            Retry
          </button>
        </div>
      )}

      {isLoading && !data ? (
        <TableSkeleton rows={5} columns={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Users}
          title="No users found"
          description="Adjust your search or status filter to view registered accounts."
        />
      ) : (
        <>
          <div className="mj-surface overflow-x-auto rounded-xl">
            <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
              <thead
                className="text-[11px] font-semibold uppercase tracking-wider"
                style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}
              >
                <tr>
                  <th className="px-4 py-3">User</th>
                  <th className="px-4 py-3">Role</th>
                  <th className="px-4 py-3">Workspace</th>
                  <th className="px-4 py-3">Plan</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                {items.map((u) => (
                  <tr key={u.id} style={{ borderColor: 'var(--border-subtle)' }}>
                    <td className="px-4 py-3">
                      <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                        {u.full_name || u.email.split('@')[0]}
                      </p>
                      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                        {u.email}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {u.role}
                    </td>
                    <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {u.workspace_name || '—'}
                    </td>
                    <td className="px-4 py-3 text-xs capitalize" style={{ color: 'var(--text-secondary)' }}>
                      {u.plan_name}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={u.status === 'active' ? 'success' : 'failed'} label={u.status} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleInspect(u.id)}
                          className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs font-medium cursor-pointer"
                        >
                          Details
                        </button>
                        {u.role !== 'super_admin' && u.status !== 'deleted' && (
                          <>
                            <button
                              type="button"
                              disabled={statusMutation.isPending}
                              onClick={() =>
                                statusMutation.mutate({
                                  id: u.id,
                                  status: u.status === 'active' ? 'suspended' : 'active',
                                })
                              }
                              className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs font-medium cursor-pointer disabled:opacity-50"
                            >
                              {u.status === 'active' ? 'Suspend' : 'Reactivate'}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteUser(u)}
                              aria-label="Delete user"
                              className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div className="flex items-center justify-between text-xs" style={{ color: 'var(--text-muted)' }}>
              <span>
                Page {page} of {totalPages}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="mj-btn-secondary rounded-lg px-3 py-1 disabled:opacity-40 cursor-pointer"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                  className="mj-btn-secondary rounded-lg px-3 py-1 disabled:opacity-40 cursor-pointer"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {selectedDetail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="mj-surface w-full max-w-lg rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                User Details
              </h2>
              <button
                type="button"
                onClick={() => setSelectedDetail(null)}
                className="mj-btn-secondary rounded-lg px-2.5 py-1 text-xs cursor-pointer"
              >
                Close
              </button>
            </div>
            <div className="mj-surface-subtle rounded-lg p-3 text-xs space-y-1">
              <p>Email: {selectedDetail.user.email}</p>
              <p>Role: {selectedDetail.user.role}</p>
              <p>Workspace: {selectedDetail.workspace?.name || '—'}</p>
              <p>Pages connected: {selectedDetail.pages?.length || 0}</p>
              <p>
                Usage: {selectedDetail.usage?.comments_processed || 0} comments,{' '}
                {selectedDetail.usage?.messages_processed || 0} messages
              </p>
            </div>
          </div>
        </div>
      )}

      {confirmDeleteUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="mj-surface w-full max-w-md rounded-2xl p-5 space-y-4">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Confirm User Deactivation
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Are you sure you want to deactivate <strong>{confirmDeleteUser.email}</strong>? This
              action will be recorded in the audit log.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmDeleteUser(null)}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate(confirmDeleteUser.id)}
                className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                Confirm Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
